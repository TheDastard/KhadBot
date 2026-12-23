"""
encounter/annotate/pipeline.py

``annotate``: tag a pull's normalized events with what the encounter file says they mean (the columns
are listed in frame.py).

Clusters are consecutive hits of one mechanic (or window) whose gap is at most its ``cluster_window_ms``; a
mechanic with ``cluster_per_source`` clusters each source NPC (actor and instance) apart. A burn window's
occurrences cluster its markers the same way: hits on players and casts by enemies, in its ``phases`` when it has
them. A burn window with ``aura_ids`` also counts its aura spans, and its markers and the rows of its spans are
tagged with the occurrence they fall in (``burns.span_occurrences``).
``per_cluster`` failures also get their blame context from the pull's position table, and the hits of a rule with a
``range`` their placement (``range_state``, ``range_dist_yd``); both keep the sample of the player they placed
(``blame_x`` and ``range_x`` and their kin), so a reader shows where the rule saw them without measuring again.
The wipe cutoff is the time cumulative player deaths reach ``ceil(cutoff_fraction * raid_size)``; kills have no
cutoff.
"""

from __future__ import annotations

import math

import polars as pl

from khadbot.encounter.analysis.positions import Sample
from khadbot.encounter.annotate.burns import is_burn_marker, span_occurrences
from khadbot.encounter.annotate.failures import BlameContext, blame_context, mechanic_carriers, mechanic_failures
from khadbot.encounter.annotate.frame import ANNOTATION_COLUMNS, Annotated, aggro_events, is_hit, type_is
from khadbot.encounter.annotate.phases import boss_ids_of, detect_phases, unmatched_phase
from khadbot.encounter.annotate.placement import Placement, hit_ranges
from khadbot.encounter.config_files import BurnWindow, EncounterFile, encfile_hash
from khadbot.encounter.models import Actor, PhaseSpan, Pull
from khadbot.encounter.store import empty_positions

# ---------------------------------------------------------------------------
# Column builders
# ---------------------------------------------------------------------------


def _phase_expr(phases: list[PhaseSpan]) -> pl.Expr:
    expr: pl.Expr = pl.lit(None, dtype=pl.Utf8)
    for span in phases:  # later phases override earlier ones
        expr = pl.when(pl.col("t_ms") >= span.start_ms).then(pl.lit(span.phase_id)).otherwise(expr)
    return expr.alias("phase_id")


def _ability_map(groups: list[tuple[str, list[int]]], column: str) -> pl.Expr:
    mapping = {ability_id: gid for gid, ids in groups for ability_id in ids}
    if not mapping:
        return pl.lit(None, dtype=pl.Utf8).alias(column)
    return pl.col("ability_id").replace_strict(mapping, default=None, return_dtype=pl.Utf8).alias(column)


def _clusters(
    frame: pl.DataFrame,
    group_col: str,
    windows: dict[str, int],
    out_col: str,
    per_source: frozenset[str] = frozenset(),
    rows: pl.Expr | None = None,
) -> pl.DataFrame:
    """
    ``seq`` -> 1-based gap cluster per group, over the rows that have ``group_col`` set and match ``rows`` (hits by
    default). Groups in ``per_source`` are split by source actor and instance first; their clusters are then numbered
    by first hit across sources.
    """
    hits = frame.filter((is_hit() if rows is None else rows) & pl.col(group_col).is_not_null()).select(
        "seq", "t_ms", group_col, "source_id", "source_instance"
    )
    if hits.is_empty():
        return pl.DataFrame(schema={"seq": pl.UInt32(), out_col: pl.Int32()})
    split = pl.col(group_col).is_in(list(per_source))
    keys: list[str | pl.Expr] = [
        group_col,
        pl.when(split).then(pl.col("source_id")).alias("_src"),
        pl.when(split).then(pl.col("source_instance")).alias("_inst"),
    ]
    gap = pl.col(group_col).replace_strict(windows, return_dtype=pl.Int32)
    new_cluster = (pl.col("t_ms").diff().over(keys) > gap).fill_null(True)
    local = hits.sort("seq").with_columns(new_cluster.cast(pl.Int32).cum_sum().over(keys).alias("_local"), *keys[1:])
    if not per_source:
        return local.select("seq", pl.col("_local").cast(pl.Int32).alias(out_col))
    # Number each group's clusters in order of their first hit.
    firsts = (
        local.group_by(group_col, "_src", "_inst", "_local")
        .agg(pl.col("seq").min().alias("_first"))
        .with_columns(pl.col("_first").rank("ordinal").over(group_col).cast(pl.Int32).alias(out_col))
    )
    return local.join(firsts, on=[group_col, "_src", "_inst", "_local"], how="left", nulls_equal=True).select(
        "seq", out_col
    )


def _burn_markers(burns: list[BurnWindow]) -> pl.Expr:
    """Rows that mark a burn window: hits on players and casts by enemies, inside the window's phases if it has any."""
    marker = is_burn_marker()
    limited = [b for b in burns if b.phases is not None]
    if not limited:
        return marker
    in_phase = pl.lit(True)
    for b in limited:
        in_phase = pl.when(pl.col("burn_id") == b.id).then(pl.col("phase_id").is_in(b.phases or [])).otherwise(in_phase)
    return marker & in_phase.fill_null(False)


def _span_tags(
    frame: pl.DataFrame, burns: list[BurnWindow], phases: list[PhaseSpan], end_ms: int, game_ids: dict[int, int | None]
) -> pl.DataFrame:
    """``seq`` -> ``burn_id`` and ``burn_occurrence`` for the rows of the occurrences of windows with ``aura_ids``."""
    tags = [
        (seq, b.id, n)
        for b in burns
        for n, occ in enumerate(span_occurrences(frame, b, phases, end_ms, game_ids), start=1)
        for seq in occ.seqs
    ]
    return pl.DataFrame(
        {"seq": [t[0] for t in tags], "_span_id": [t[1] for t in tags], "_span_occ": [t[2] for t in tags]},
        schema={"seq": frame.schema["seq"], "_span_id": pl.Utf8(), "_span_occ": pl.Int32()},
    )


def wipe_cutoff(pull: Pull, frame: pl.DataFrame, cutoff_fraction: float) -> int | None:
    if pull.kill or not pull.friendly_player_ids:
        return None
    needed = math.ceil(cutoff_fraction * len(pull.friendly_player_ids))
    deaths = (
        frame.filter(type_is("death") & pl.col("target_id").is_in(pull.friendly_player_ids))
        .sort("seq")["t_ms"]
        .to_list()
    )
    return int(deaths[needed - 1]) if needed >= 1 and len(deaths) >= needed else None


def _sample_schema(prefix: str, *, age: bool) -> dict[str, pl.DataType]:
    """The ``<prefix>_x``, ``_y`` and ``_map_id`` columns that keep a placement's sample (with ``_pos_age_ms``)."""
    names = [*(["pos_age_ms"] if age else []), "x", "y", "map_id"]
    return {f"{prefix}_{n}": pl.Int32() for n in names}


def _sample_columns(prefix: str, samples: list[Sample | None], *, age: bool) -> dict[str, list[int | None]]:
    """Values for ``_sample_schema``'s columns, one per sample; all null where there is none."""
    cols: dict[str, list[int | None]] = {name: [] for name in _sample_schema(prefix, age=age)}
    for s in samples:
        if age:
            cols[f"{prefix}_pos_age_ms"].append(s.age_ms if s else None)
        cols[f"{prefix}_x"].append(s.x if s else None)
        cols[f"{prefix}_y"].append(s.y if s else None)
        cols[f"{prefix}_map_id"].append(s.map_id if s else None)
    return cols


# ---------------------------------------------------------------------------
# annotate
# ---------------------------------------------------------------------------


def annotate(
    pull: Pull,
    events: pl.DataFrame,
    enc: EncounterFile | None,
    actors: list[Actor],
    *,
    positions: pl.DataFrame | None = None,
    cutoff_fraction: float = 0.5,
) -> Annotated:
    """
    Tag ``events`` with phases, mechanics, clusters, failures, damage windows and burn windows. ``positions`` is the
    pull's position table (``store.POSITION_SCHEMA``); without one, every living blamed player is ``no_position``.
    """
    frame = events.sort("seq")
    game_ids = {a.actor_id: a.game_id for a in actors}
    phases = detect_phases(pull, frame, enc, boss_ids_of(actors), game_ids) if enc else []
    mechanics = enc.mechanics if enc else []
    windows = enc.damage_windows if enc else []
    burns = [b for b in enc.burn_windows if not b.aura_ids] if enc else []
    span_burns = [b for b in enc.burn_windows if b.aura_ids] if enc else []

    frame = frame.with_columns(
        _phase_expr(phases),
        _ability_map([(m.id, m.ability_ids) for m in mechanics], "mechanic_id"),
        _ability_map([(w.id, w.ability_ids) for w in windows], "window_id"),
        _ability_map([(b.id, b.ability_ids) for b in burns], "burn_id"),
    )
    mech_clusters = _clusters(
        frame,
        "mechanic_id",
        {m.id: m.cluster_window_ms for m in mechanics},
        "cluster_id",
        frozenset(m.id for m in mechanics if m.cluster_per_source),
    )
    win_clusters = _clusters(frame, "window_id", {w.id: w.cluster_window_ms for w in windows}, "window_occurrence")
    burn_clusters = _clusters(
        frame, "burn_id", {b.id: b.cluster_window_ms for b in burns}, "burn_occurrence", rows=_burn_markers(burns)
    )
    frame = (
        frame.join(mech_clusters, on="seq", how="left")
        .join(win_clusters, on="seq", how="left")
        .join(burn_clusters, on="seq", how="left")
        .join(_span_tags(frame, span_burns, phases, pull.duration_ms, game_ids), on="seq", how="left")
        .sort("seq")
        .with_columns(
            # window_id stays only on window hits; casts of the ability are not occurrences.
            pl.when(pl.col("window_occurrence").is_not_null()).then(pl.col("window_id")).alias("window_id"),
            # burn_id stays only on burn markers and the rows of aura spans.
            pl.when(pl.col("burn_occurrence").is_not_null())
            .then(pl.col("burn_id"))
            .otherwise(pl.col("_span_id"))
            .alias("burn_id"),
            pl.coalesce("burn_occurrence", "_span_occ").alias("burn_occurrence"),
        )
        .drop("_span_id", "_span_occ")
    )

    failures: dict[int, int | None] = {}
    contexts: dict[int, BlameContext] = {}
    placements: dict[int, Placement] = {}
    aggro = aggro_events(frame)
    table = empty_positions() if positions is None else positions
    for mech in mechanics:
        found = mechanic_failures(frame, mech, pull.duration_ms, game_ids, aggro, table)
        failures |= found
        # Only failures the rule kept (its phases) carry blame context.
        contexts |= {
            seq: c
            for seq, c in blame_context(frame, mech, game_ids, aggro, table, pull.duration_ms).items()
            if seq in found
        }
        if mech.failure is not None and mech.failure.range is not None:
            carriers = mechanic_carriers(frame, mech, pull.duration_ms)
            placements |= hit_ranges(frame, mech, game_ids, table, carriers)
    blamed = pl.DataFrame(
        {"seq": list(failures), "blamed_id": list(failures.values())},
        schema={"seq": frame.schema["seq"], "blamed_id": pl.Int32()},
    )
    context = pl.DataFrame(
        {
            "seq": list(contexts),
            "blame_state": [c.state for c in contexts.values()],
            "blame_dist_yd": [c.dist_yd for c in contexts.values()],
            "blame_pos_age_ms": [c.pos_age_ms for c in contexts.values()],
            **_sample_columns("blame", [c.sample for c in contexts.values()], age=False),
        },
        schema={
            "seq": frame.schema["seq"],
            "blame_state": pl.Utf8(),
            "blame_dist_yd": pl.Float32(),
            "blame_pos_age_ms": pl.Int32(),
            **_sample_schema("blame", age=False),
        },
    )
    placed = pl.DataFrame(
        {
            "seq": list(placements),
            "range_state": [p.state for p in placements.values()],
            "range_dist_yd": [p.dist_yd for p in placements.values()],
            **_sample_columns("range", [p.sample for p in placements.values()], age=True),
        },
        schema={
            "seq": frame.schema["seq"],
            "range_state": pl.Utf8(),
            "range_dist_yd": pl.Float32(),
            **_sample_schema("range", age=True),
        },
    )
    frame = (
        frame.join(blamed, on="seq", how="left")
        .join(context, on="seq", how="left")
        .join(placed, on="seq", how="left")
        .sort("seq")
        .with_columns(pl.col("seq").is_in(list(failures)).alias("is_failure"))
    )
    frame = frame.select(*events.columns, *[pl.col(c).cast(t) for c, t in ANNOTATION_COLUMNS.items()])

    return Annotated(
        pull=pull,
        frame=frame,
        phases=phases,
        cutoff_ms=wipe_cutoff(pull, frame, cutoff_fraction),
        encfile_hash=encfile_hash(enc),
        unmatched_phase=unmatched_phase(phases, enc) if enc else None,
    )
