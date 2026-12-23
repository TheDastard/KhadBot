"""
encounter/annotate/failures.py

Failure rules: which rows of a mechanic are failures, and who is charged with each.

Most rules charge the player hit. ``not_interrupted``, ``cast_completed``, ``soak_count_lt``, ``debuff_stacks_gt``
and ``enemy_aura_applied`` charge no one; ``debuff_duration_lt`` charges the carrier and ``aura_applied_within``
the later player. ``per_cluster`` charges the player its ``blame`` spec points at (no one with ``by: nobody``),
``hits_on_non_tank`` judges each player against the aggro holder of the NPC instance that hit them, and
``hits_on_non_target`` against the target of the enemy cast that started the occurrence. ``aura_removed_by`` charges the player who lost the
aura, such as the carrier of an egg that a hit broke. Who an NPC is attacking comes from the Threat data
(``frame.aggro_events``): its melee swings name its target, and a taunt debuff landing on it hands it to the
taunting player. ``per_cluster`` blame and ``hits_on_non_tank`` read the NPC's latest such event.

``blame_context`` adds where a ``per_cluster`` failure's blamed player was at the occurrence's first hit
(``blame_state``, see frame.py): dead, or alive and in or beyond the NPC's reach, from the position table.

Positions also decide two things (placement.py): a hit rule's ``range`` limits it to the hits within or beyond a
distance, and ``per_cluster`` blame ``by: nearest_carrier`` charges the aura carrier nearest the victim.
"""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl

from khadbot.encounter.analysis.positions import Sample, distance_yd, latest_per_unit, position_at
from khadbot.encounter.annotate.frame import is_hit, type_is
from khadbot.encounter.annotate.placement import (
    CARRIER_GRACE_MS,
    CarrierBlame,
    Carriers,
    counted,
    hit_ranges,
    nearest_carriers,
)
from khadbot.encounter.config_files import Blame, Mechanic
from khadbot.encounter.models import BlameState
from khadbot.encounter.store import empty_positions

# Interrupt matching tolerance for not_interrupted: an interrupt 0-100 ms before the cast counts.
INTERRUPT_TOLERANCE_MS = 100

# aura_removed_by matching window, either side of the removal. On the 47 Heroic Ula'tek pulls a Caustic Waves hit
# lands 0-53 ms after the egg's shell comes off, the Deadly Venom debuff 0-98 ms before it, and the hatched
# Viper's Putrid Membrane on the raid 0-82 ms after it.
AURA_REMOVED_BY_MS = 200

# Oldest player sample blame_context accepts. A raid-wide hit carries the hit player's own position (age 0);
# a living aggro holder's latest sample was at most 475 ms old on the 47 Heroic Ula'tek pulls.
BLAME_POSITION_MAX_AGE_MS = 1_500

# What shows a player who died is alive again: a cast of their own, or a resurrect landing on them.
_ALIVE_AGAIN_SOURCE = ("cast", "begincast")
_ALIVE_AGAIN_TARGET = ("resurrect",)

_AURA_OPEN = ("applybuff", "applydebuff", "applybuffstack", "applydebuffstack", "refreshbuff", "refreshdebuff")
_AURA_CLOSE = ("removebuff", "removedebuff")
# Rows that put an aura on a player anew: an apply or one more stack (a refresh adds nothing).
_AURA_APPLY = ("applybuff", "applydebuff", "applybuffstack", "applydebuffstack")


def _victims(rows: pl.DataFrame) -> dict[int, int | None]:
    """Failure rows charged to the friendly player they hit (None for a non-friendly target)."""
    return {
        seq: (target if friendly else None)
        for seq, target, friendly in rows.select("seq", "target_id", "target_friendly").rows()
    }


def _is_death() -> pl.Expr:
    """A player's death, from the Deaths data."""
    return (pl.col("data_type").cast(pl.Utf8) == "Deaths") & type_is("death")


def _times_by_target(rows: pl.DataFrame) -> dict[int, list[int]]:
    """Target -> the ``t_ms`` of each of its rows."""
    out: dict[int, list[int]] = {}
    for target, t in rows.select("target_id", "t_ms").rows():
        out.setdefault(target, []).append(t)
    return out


def _aggro_holder(events: pl.DataFrame, npc_ids: set[int], t_ms: int, ms: int) -> int | None:
    """The player behind the latest swing or taunt on any of ``npc_ids`` in the ``ms`` up to ``t_ms``."""
    recent = events.filter(pl.col("npc_id").is_in(npc_ids) & pl.col("t_ms").is_between(t_ms - ms, t_ms))
    return recent["player_id"][-1] if recent.height else None  # null after the NPC's death


def carried_spans(frame: pl.DataFrame, aura_ids: list[int], duration_ms: int) -> dict[int, list[tuple[int, int]]]:
    """
    Friendly target -> ``(start_ms, end_ms)`` spans during which it carried any of ``aura_ids``, both ends
    inclusive. A span opens on an apply (or a refresh or stack row with no open span) and closes on the
    matching remove; one never removed lasts to the pull end. A remove with nothing open starts at the pull
    start when it is the first row of that aura on that target (the aura was up before the pull). Later, it is
    a repeated row (the log carries some removes twice) or an apply the log left out, and adds nothing, as
    ``annotate/burns.aura_spans`` does.
    """
    auras = frame.filter(
        type_is(*_AURA_OPEN, *_AURA_CLOSE) & pl.col("target_friendly") & pl.col("ability_id").is_in(aura_ids)
    ).sort("seq")
    open_since: dict[tuple[int, int], int] = {}
    seen: set[tuple[int, int]] = set()
    spans: dict[int, list[tuple[int, int]]] = {}
    for t, typ, target, ability in auras.select("t_ms", pl.col("type").cast(pl.Utf8), "target_id", "ability_id").rows():
        key = (target, ability)
        if typ in _AURA_OPEN:
            open_since.setdefault(key, t)
        elif key in open_since:
            spans.setdefault(target, []).append((open_since.pop(key), t))
        elif key not in seen:
            spans.setdefault(target, []).append((0, t))
        seen.add(key)
    for (target, _), t in open_since.items():
        spans.setdefault(target, []).append((t, duration_ms))
    return spans


def _blamed(
    frame: pl.DataFrame, events: pl.DataFrame, blame: Blame, t0: int, npc_ids: set[int]
) -> tuple[int | None, set[int]]:
    """
    The player ``blame`` points at for an occurrence whose first hit is at ``t0`` (None if nobody), and the
    NPC actor IDs whose reach applies: ``npc_ids`` for ``aggro_holder``, the cast's caster for ``cast_target``.
    """
    if blame.by == "nobody":
        return None, set()
    if blame.by == "aggro_holder":
        return _aggro_holder(events, npc_ids, t0, blame.ms), npc_ids
    cand = frame.filter(
        pl.col("t_ms").is_between(t0 - blame.ms, t0)
        & pl.col("target_friendly")
        & type_is("cast")
        & ~pl.col("source_friendly")
        & (pl.col("ability_id") == blame.ability_id)
    )
    if not cand.height:
        return None, set()
    target, caster = cand.sort("seq").select("target_id", "source_id").row(-1)
    return target, {caster}


def _first_hits(hits: pl.DataFrame) -> pl.DataFrame:
    """Each player's first hit in each cluster: rules that judge a player once per occurrence look at it."""
    return hits.sort("seq").filter(pl.int_range(1, pl.len() + 1).over("cluster_id", "target_id") == 1)


def _occurrences(frame: pl.DataFrame, mech: Mechanic) -> list[tuple[int, int]]:
    """``(seq, t_ms)`` of the first hit of each of the mechanic's clusters."""
    hits = frame.filter((pl.col("mechanic_id") == mech.id) & is_hit())
    firsts = hits.group_by("cluster_id").agg(pl.col("seq").min(), pl.col("t_ms").min()).sort("seq")
    return list(firsts.select("seq", "t_ms").rows())


def mechanic_carriers(frame: pl.DataFrame, mech: Mechanic, duration_ms: int) -> Carriers | None:
    """The carriers of the auras a mechanic's ``range`` or ``nearest_carrier`` blame names; None if it names none."""
    rule = mech.failure
    aura_ids = None
    if rule is not None and rule.range is not None:
        aura_ids = rule.range.aura_ids
    elif rule is not None and rule.blame is not None and rule.blame.by == "nearest_carrier":
        aura_ids = rule.blame.aura_ids
    if not aura_ids:
        return None
    # An aura rule's own tolerances say who carries an aura for that rule; otherwise the carrier defaults apply.
    grace = CARRIER_GRACE_MS if rule is None or rule.grace_ms is None else rule.grace_ms
    min_age = 0 if rule is None or rule.min_age_ms is None else rule.min_age_ms
    return Carriers(carried_spans(frame, aura_ids, duration_ms), grace_ms=grace, min_age_ms=min_age)


def _carrier_blame(
    frame: pl.DataFrame, mech: Mechanic, positions: pl.DataFrame, duration_ms: int
) -> dict[int, CarrierBlame]:
    blame = mech.failure.blame if mech.failure else None
    carriers = mechanic_carriers(frame, mech, duration_ms)
    assert blame is not None and blame.max_yd is not None and carriers is not None  # enforced by Blame
    return nearest_carriers(
        frame, mech, positions, carriers, blame.max_yd, lambda player, t: _dead_at(frame, player, t)
    )


def _blame_npcs(blame: Blame, game_ids: dict[int, int | None]) -> set[int]:
    """Actor IDs of the NPC an ``aggro_holder`` spec names (by game ID); empty for ``cast_target``."""
    return {a for a, g in game_ids.items() if g == blame.npc_game_id} if blame.by == "aggro_holder" else set()


def _enemy_aura_failures(rows: pl.DataFrame, ms: int | None, duration_ms: int) -> dict[int, int | None]:
    """
    ``enemy_aura_applied``: each time an enemy gains the mechanic's buff (an enrage, a shield, an empowered add) the
    raid failed to prevent it; no player is charged. Stack and refresh rows are the same application going on, and
    so is an apply while the aura is already on that NPC instance (WCL logs a shield that starts with two stacks as
    two applybuff rows). With ``ms``, an application counts only once it has lasted longer than ``ms`` on that
    instance (a shield not broken in time), or is still on at the pull end past ``ms``.
    """
    auras = rows.filter(type_is("applybuff", "removebuff") & ~pl.col("target_friendly")).sort("seq")
    opened: dict[tuple[int, int | None, int], tuple[int, int]] = {}
    applied: list[int] = []
    failures: dict[int, int | None] = {}
    for seq, t, typ, target, inst, ability in auras.select(
        "seq", "t_ms", pl.col("type").cast(pl.Utf8), "target_id", "target_instance", "ability_id"
    ).rows():
        span = (target, inst, ability)
        if typ == "applybuff":
            if span not in opened:
                opened[span] = (seq, t)
                applied.append(seq)
        elif span in opened:
            apply_seq, apply_t = opened.pop(span)
            if ms is not None and t - apply_t > ms:
                failures[apply_seq] = None
    if ms is None:
        return dict.fromkeys(applied)
    failures |= {seq: None for seq, t in opened.values() if duration_ms - t > ms}
    return failures


def mechanic_failures(
    frame: pl.DataFrame,
    mech: Mechanic,
    duration_ms: int,
    game_ids: dict[int, int | None],
    aggro: pl.DataFrame,
    positions: pl.DataFrame | None = None,
) -> dict[int, int | None]:
    """
    Failure rows under ``mech.failure``: row ``seq`` -> the player charged with it (None if no one). With the
    rule's ``phases``, only failure rows whose ``phase_id`` is one of them are kept. ``positions`` (the pull's
    position table) is read by a ``range`` and by ``nearest_carrier`` blame; without it nothing can be placed.
    """
    if mech.failure is None:
        return {}
    table = empty_positions() if positions is None else positions
    failures = _rule_failures(frame, mech, duration_ms, game_ids, aggro, table)
    if mech.failure.phases is None or not failures:
        return failures
    inside = frame.filter(pl.col("seq").is_in(list(failures)) & pl.col("phase_id").is_in(mech.failure.phases))
    return {seq: failures[seq] for seq in inside["seq"].to_list()}


def _rule_failures(
    frame: pl.DataFrame,
    mech: Mechanic,
    duration_ms: int,
    game_ids: dict[int, int | None],
    aggro: pl.DataFrame,
    table: pl.DataFrame,
) -> dict[int, int | None]:
    rule = mech.failure
    assert rule is not None
    rows = frame.filter(pl.col("mechanic_id") == mech.id)
    hits = rows.filter(is_hit())
    if rule.range is not None:
        # Only the hits placed on the range's side count; the rest are not judged at all.
        placed = hit_ranges(frame, mech, game_ids, table, mechanic_carriers(frame, mech, duration_ms))
        hits = hits.filter(pl.col("seq").is_in(list(counted(rule.range, placed))))

    if rule.rule == "any_hit":
        return _victims(hits)

    if rule.rule == "hits_per_cluster_gt":
        # One failure per (player, cluster): the hit that takes the player past `value`.
        nth = hits.sort("seq").with_columns(pl.int_range(1, pl.len() + 1).over("cluster_id", "target_id").alias("_n"))
        return _victims(nth.filter(pl.col("_n") == (rule.value or 0) + 1))

    if rule.rule == "soak_count_lt":
        per_cluster = hits.group_by("cluster_id").agg(
            pl.col("target_id").n_unique().alias("_players"), pl.col("seq").min().alias("_first")
        )
        return dict.fromkeys(per_cluster.filter(pl.col("_players") < (rule.value or 0))["_first"].to_list())

    if rule.rule == "not_interrupted":
        # An interrupt row names the NPC it stopped (target actor and instance), so it excuses only that caster's
        # cast: with several adds casting one ability, a kick on one must not excuse another's completed cast.
        ids = mech.ability_ids
        cast_rows = rows.filter(type_is("cast") & ~pl.col("source_friendly")).select(
            "seq", "t_ms", "source_id", "source_instance"
        )
        kicks: dict[tuple[int, int | None], list[int]] = {}
        for t, npc, inst in (
            frame.filter(type_is("interrupt") & pl.col("extra_ability_id").is_in(ids))
            .select("t_ms", "target_id", "target_instance")
            .rows()
        ):
            kicks.setdefault((npc, inst), []).append(t)
        return {
            seq: None
            for seq, t, npc, inst in cast_rows.rows()
            if not any(t - INTERRUPT_TOLERANCE_MS <= k <= t for k in kicks.get((npc, inst), ()))
        }

    if rule.rule == "cast_completed":
        # Casts nothing can stop, where finishing is the failure (an add or totem left alive too long).
        return dict.fromkeys(rows.filter(type_is("cast") & ~pl.col("source_friendly"))["seq"].to_list())

    if rule.rule == "debuff_duration_lt":
        # The remove row of a debuff that ended less than `ms` after its apply, charged to the carrier; a removal
        # within AURA_REMOVED_BY_MS of the carrier's death is charged to no one. One still open at the pull end is
        # not judged.
        auras = rows.filter(type_is("applydebuff", "removedebuff") & pl.col("target_friendly")).sort("seq")
        died_at = _times_by_target(frame.filter(_is_death() & pl.col("target_friendly")))
        opened: dict[tuple[int, int], int] = {}
        early: dict[int, int | None] = {}
        for seq, t, typ, target, ability in auras.select(
            "seq", "t_ms", pl.col("type").cast(pl.Utf8), "target_id", "ability_id"
        ).rows():
            key = (target, ability)
            if typ == "applydebuff":
                opened.setdefault(key, t)
            elif key in opened and t - opened.pop(key) < (rule.ms or 0):
                at_death = any(abs(t - d) <= AURA_REMOVED_BY_MS for d in died_at.get(target, ()))
                early[seq] = None if at_death else target
        return early

    if rule.rule == "aura_applied_within":
        # An application (apply or stack row) on a player less than `ms` after the latest application on a
        # different player, charged to the later player. Same-millisecond applications are ordered by seq.
        applied = rows.filter(type_is(*_AURA_APPLY) & pl.col("target_friendly")).sort("seq")
        latest: tuple[int, int] | None = None  # (t_ms, target) of the latest application
        other: int | None = None  # t_ms of the latest application on a player other than latest's
        close: dict[int, int | None] = {}
        for seq, t, target in applied.select("seq", "t_ms", "target_id").rows():
            if latest is not None:
                ref = latest[0] if latest[1] != target else other
                if ref is not None and t - ref < (rule.ms or 0):
                    close[seq] = target
                if latest[1] != target:
                    other = latest[0]
            latest = (t, target)
        return close

    if rule.rule == "debuff_duration_gt":
        auras = rows.filter(type_is("applydebuff", "removedebuff") & pl.col("target_friendly")).sort("seq")
        open_since: dict[tuple[int, int], tuple[int, int]] = {}
        failures: dict[int, int | None] = {}
        limit = rule.ms or 0
        for seq, t, typ, target, ability in auras.select(
            "seq", "t_ms", pl.col("type").cast(pl.Utf8), "target_id", "ability_id"
        ).rows():
            key = (target, ability)
            if typ == "applydebuff":
                open_since.setdefault(key, (seq, t))
            elif key in open_since:
                apply_seq, apply_t = open_since.pop(key)
                if t - apply_t > limit:
                    failures[apply_seq] = target
        failures |= {seq: target for (target, _), (seq, t) in open_since.items() if duration_ms - t > limit}
        return failures

    if rule.rule == "hit_amount_gt":
        size = pl.coalesce("unmitigated", pl.col("amount").fill_null(0) + pl.col("absorbed").fill_null(0))
        return _victims(hits.filter(size > (rule.value or 0)))

    if rule.rule == "aura_applied":
        return _victims(rows.filter(type_is("applydebuff", "applybuff") & pl.col("target_friendly")))

    if rule.rule == "enemy_aura_applied":
        return _enemy_aura_failures(rows, rule.ms, duration_ms)

    if rule.rule == "debuff_stacks_gt":
        # One failure per occurrence, on its first row, charged to no one. Occurrences group the stack rows
        # past `value` with the mechanic's cluster gap; they are not hits, so they belong to no cluster.
        stacks = rows.filter(
            type_is("applydebuff", "applydebuffstack")
            & pl.col("target_friendly")
            & (pl.col("stack") > (rule.value or 0))
        ).sort("seq")
        new_occurrence = (pl.col("t_ms").diff() > mech.cluster_window_ms).fill_null(True)
        return dict.fromkeys(stacks.filter(new_occurrence)["seq"].to_list())

    if rule.rule in ("hit_while_aura", "hit_without_aura"):
        # Each player is judged once per cluster, at their first hit, against the listed auras' activity: a
        # failure with one active (hit_while_aura) or with none active (hit_without_aura).
        # An aura counts from `min_age_ms` after it opened to `grace_ms` after it closed.
        assert rule.aura_ids is not None  # enforced by FailureRule
        spans = carried_spans(frame, rule.aura_ids, duration_ms)
        want = rule.rule == "hit_while_aura"
        age, grace = rule.min_age_ms or 0, rule.grace_ms or 0
        return {
            seq: target
            for seq, t, target in _first_hits(hits).select("seq", "t_ms", "target_id").rows()
            if any(start + age <= t <= end + grace for start, end in spans.get(target, ())) == want
        }

    if rule.rule == "hits_on_non_target":
        # Each player is judged once per cluster, at their first hit, against the friendly target of the latest
        # enemy cast of one of the mechanic's abilities in the `ms` up to the cluster's first hit. The cast row
        # (logged as the cast completes; its begincast has no target) names the player the cast was aimed at,
        # who stays its target when the other tank taunts during the cast. A cluster with no such cast is not
        # judged.
        casts = (
            frame.filter(
                type_is("cast")
                & ~pl.col("source_friendly")
                & pl.col("target_friendly")
                & pl.col("ability_id").is_in(mech.ability_ids)
            )
            .sort("seq")
            .select("t_ms", "target_id")
            .rows()
        )
        window = rule.ms or 0
        target_of: dict[int, int | None] = {}
        for _, t0, cluster in (
            rows.filter(is_hit())  # the occurrence starts at its first hit, judged or not
            .group_by("cluster_id")
            .agg(pl.col("seq").min(), pl.col("t_ms").min())
            .select("seq", "t_ms", "cluster_id")
            .rows()
        ):
            target_of[cluster] = next((tgt for t, tgt in reversed(casts) if t0 - window <= t <= t0), None)
        return {
            seq: target
            for seq, cluster, target in _first_hits(hits).select("seq", "cluster_id", "target_id").rows()
            if target_of.get(cluster) is not None and target != target_of[cluster]
        }

    if rule.rule == "aura_removed_by":
        # A removal of the mechanic's aura from a player counts when one of `ability_ids` hit or landed on that
        # player within AURA_REMOVED_BY_MS of it (charged to them), or, with `on_death`, the player died within
        # AURA_REMOVED_BY_MS of it (charged to no one; a break by `ability_ids` wins). With `followed_by_ids`,
        # one of those auras must also open on any player within AURA_REMOVED_BY_MS after the removal. The
        # remove row is the failure; it is in no cluster.
        assert rule.ability_ids is not None  # enforced by FailureRule
        w = AURA_REMOVED_BY_MS
        # The log carries some removes twice; a repeat at the same time is the same removal.
        removals = (
            rows.filter(type_is(*_AURA_CLOSE) & pl.col("target_friendly"))
            .sort("seq")
            .unique(["t_ms", "target_id", "target_instance", "ability_id"], keep="first", maintain_order=True)
        )
        broken_at = _times_by_target(
            frame.filter(
                type_is("damage", *_AURA_OPEN)
                & pl.col("target_friendly")
                & pl.col("ability_id").is_in(rule.ability_ids)
            )
        )
        died_at = _times_by_target(frame.filter(_is_death() & pl.col("target_friendly"))) if rule.on_death else {}
        confirms: list[int] | None = None
        if rule.followed_by_ids is not None:
            opens = type_is(*_AURA_OPEN) & pl.col("target_friendly") & pl.col("ability_id").is_in(rule.followed_by_ids)
            confirms = frame.filter(opens)["t_ms"].to_list()
        failures = {}
        for seq, t, target in removals.select("seq", "t_ms", "target_id").rows():
            if confirms is not None and not any(t <= c <= t + w for c in confirms):
                continue
            if any(t - w <= b <= t + w for b in broken_at.get(target, ())):
                failures[seq] = target
            elif any(t - w <= d <= t + w for d in died_at.get(target, ())):
                failures[seq] = None
        return failures

    if rule.rule == "hits_on_non_tank":
        # Each player is judged once per cluster, at their first hit, against the aggro holder of the NPC
        # instance that hit them: the latest swing or taunt on it within `ms` before. Later ticks don't
        # count. A player hit while the NPC had no holder is a failure too.
        holders = (
            aggro.filter(pl.col("kind") != "death")
            .select(
                pl.col("npc_id").alias("source_id"),
                pl.col("npc_instance").fill_null(-1).alias("_inst"),
                pl.col("t_ms").alias("_at"),
                pl.col("player_id").alias("_holder"),
            )
            .sort("_at")
        )
        judged = (
            _first_hits(hits)
            .with_columns(pl.col("source_instance").fill_null(-1).alias("_inst"))
            .sort("t_ms")
            .join_asof(
                holders,
                left_on="t_ms",
                right_on="_at",
                by=["source_id", "_inst"],
                strategy="backward",
                check_sortedness=False,
            )
        )
        is_tank = (pl.col("_holder") == pl.col("target_id")) & (pl.col("t_ms") - pl.col("_at") <= (rule.ms or 0))
        return _victims(judged.filter(~is_tank.fill_null(False)))

    if rule.rule == "per_cluster":
        # One failure per occurrence, on its first hit, charged to the player the blame spec points at.
        blame = rule.blame
        assert blame is not None  # enforced by FailureRule
        if blame.by == "nearest_carrier":
            return {seq: b.player for seq, b in _carrier_blame(frame, mech, table, duration_ms).items()}
        npc_ids = _blame_npcs(blame, game_ids)
        return {seq: _blamed(frame, aggro, blame, t0, npc_ids)[0] for seq, t0 in _occurrences(frame, mech)}

    return {}  # pragma: no cover - RuleName is exhaustive


# ---------------------------------------------------------------------------
# Blame context
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BlameContext:
    """Where a failure's blamed player was at the occurrence's first hit (the annotation's ``blame_*`` columns)."""

    state: BlameState
    dist_yd: float | None = None  # from the NPC, rounded to 0.1; living players with a position only
    pos_age_ms: int | None = None  # age of the player's sample
    sample: Sample | None = None  # the player's sample the distance was measured from


def _dead_at(frame: pl.DataFrame, player: int, t0: int) -> bool:
    """True if ``player`` has a Deaths row at or before ``t0`` and no cast or resurrect since."""
    deaths = frame.filter(_is_death() & (pl.col("target_id") == player) & (pl.col("t_ms") <= t0))
    if deaths.is_empty():
        return False
    died = deaths["t_ms"].max()
    since = frame.filter(
        (pl.col("t_ms") > died)
        & (pl.col("t_ms") <= t0)
        & (
            ((pl.col("source_id") == player) & type_is(*_ALIVE_AGAIN_SOURCE))
            | ((pl.col("target_id") == player) & type_is(*_ALIVE_AGAIN_TARGET))
        )
    )
    return since.is_empty()


def _context(
    frame: pl.DataFrame, positions: pl.DataFrame, player: int | None, npc_ids: set[int], t0: int, reach: float | None
) -> BlameContext:
    if player is None:
        return BlameContext("no_holder")
    if _dead_at(frame, player, t0):
        return BlameContext("dead")
    mine = position_at(positions, [player], t0, max_age_ms=BLAME_POSITION_MAX_AGE_MS)
    if mine is None:
        return BlameContext("no_position")
    # NPCs are sampled only on their own swings and casts, but stand on fixed spots: no age limit. Each NPC
    # counts on the map of its own latest sample, so one that has moved to another map is not measured from
    # where it last stood on the player's.
    near = [s for s in latest_per_unit(positions, npc_ids, t0, max_age_ms=None) if s.map_id == mine.map_id]
    dist = distance_yd(mine, near[-1]) if near else None
    if dist is None:
        return BlameContext("no_position")
    if reach is None:
        state: BlameState = "alive"
    else:
        state = "beyond_reach" if dist > reach else "in_reach"
    return BlameContext(state, round(dist, 1), mine.age_ms, mine)


def blame_context(
    frame: pl.DataFrame,
    mech: Mechanic,
    game_ids: dict[int, int | None],
    aggro: pl.DataFrame,
    positions: pl.DataFrame,
    duration_ms: int,
) -> dict[int, BlameContext]:
    """
    For a ``per_cluster`` mechanic, the blame context of each failure row (``seq``, the occurrence's first hit).

    ``no_holder``: the blame spec found nobody. ``dead``: the blamed player has a Deaths row at or before the
    hit and no cast or resurrect since. Otherwise their latest sample at or before the hit, at most
    ``BLAME_POSITION_MAX_AGE_MS`` old, against the latest sample of the NPCs whose own latest sample is on the
    player's map: ``beyond_reach`` or ``in_reach`` against the blame's ``reach_yd``, ``alive`` when it has none,
    ``no_position`` when the player has no sample or no NPC is on their map. ``nearest_carrier`` records its own
    lookup (``placement.nearest_carriers``): ``alive`` with the carrier's distance from the victim, ``no_position``
    or ``no_holder``; ``duration_ms`` (the pull's) closes auras never removed. Other mechanics, and ``per_cluster``
    with ``by: nobody`` (nobody to place), get no context.
    """
    if (
        mech.failure is None
        or mech.failure.rule != "per_cluster"
        or mech.failure.blame is None
        or mech.failure.blame.by == "nobody"
    ):
        return {}
    blame = mech.failure.blame
    if blame.by == "nearest_carrier":
        return {
            seq: BlameContext(b.state, b.dist_yd, b.pos_age_ms, b.sample)
            for seq, b in _carrier_blame(frame, mech, positions, duration_ms).items()
        }
    npc_ids = _blame_npcs(blame, game_ids)
    out = {}
    for seq, t0 in _occurrences(frame, mech):
        player, npcs = _blamed(frame, aggro, blame, t0, npc_ids)
        out[seq] = _context(frame, positions, player, npcs, t0, blame.reach_yd)
    return out
