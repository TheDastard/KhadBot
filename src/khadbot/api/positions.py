"""
api/positions.py

The builder behind ``GET /v1/reports/{code}/pulls/{fight}/positions``: one pull's position table, health and encounter
debuffs as columnar series in world yards. It reads the event store's position table and event rows, the pull's
encounter file and its fetch manifest, and never calls WCL.

- Positions go through ``analysis.positions.to_world`` and are rounded to one decimal; WCL's map units stop here. A
  sample that places nothing (map 0, or the world's origin) is dropped (``analysis.positions.placed_samples``).
- Every track is thinned to one sample per ``TRACK_THIN_MS`` (the first sample at least that long after the last one
  kept, and always the first on a new map). Players are sampled several times a second, and an NPC on every hit it
  takes (the damage taken by NPCs), often many times in one ``TRACK_THIN_MS``.
- Health is the ``hp_pct`` of rows that target the unit, the last one in each second.
- The response is gzipped when the client accepts it. Its ETag is the position table's hash plus a short hash of
  what else the body depends on (the pull's event rows, its encounter file with the replay fields ``encfile_hash``
  leaves out, whether every row a debuff's end rests on was loaded, and ``DEBUFF_VERSION``), so a 304 never hides a
  changed debuff, and ``RESPONSE_VERSION``, so a browser never keeps a response of an older shape;
  ``Cache-Control`` is ``private, no-cache`` (revalidate every time, on a report that may be
  private).
- Debuffs are only those on a player whose ability a mechanic of the encounter file lists, built from the stored
  ``applydebuff``, ``applydebuffstack``, ``removedebuffstack`` and ``removedebuff`` rows, each with how it ended
  (``analysis/debuff_ends.py``). No other player aura leaves this module.
- A player's role is their specialization's in the pull (the stored build's ``spec_id``), looked up in the
  specialization registry (``encounter/spec_roles.py``); the ETag carries the builds' hash and the registry's.
- An NPC is ``boss`` when its actor is the log's boss (WCL subType ``Boss``). Its ``death_ms`` are the stored
  ``death`` rows that target it, which come from the Threat data (normalize keeps NPC deaths there; the friendly
  Deaths data has players only). WCL numbers instances only when several NPCs share an actor, so an instance of
  null and of 1 name the same unit here. Some rows of one NPC carry the number and others don't, so an NPC with
  numbered rows has its unnumbered ones read as instance 1 (``analysis.units``): one unit, one track. The event rows
  are in the ETag already.
- A late hit can place a unit just after it died, which would read as it living again, so samples up to
  ``DEATH_ECHO_MS`` after a unit's death are dropped.
- An NPC that left without dying (a mechanic removed it) has no row that says so. Its ``gone_ms`` is the last moment
  the log has anything of it, when the pull went on for ``QUIET_MS`` or more without it (``npc_departures``).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping

import polars as pl
from fastapi import Request, Response

from khadbot.api.cache_headers import revalidated_response
from khadbot.api.schemas import (
    DebuffInterval,
    HealthSeries,
    PlayerDebuffs,
    PositionActor,
    PositionTrack,
    PullPositions,
    StackPoint,
)
from khadbot.api.views import ApiContext, ApiError
from khadbot.encounter.analysis.debuff_ends import debuff_ends, ends_recorded
from khadbot.encounter.analysis.debuffs import debuff_spans
from khadbot.encounter.analysis.positions import placed_samples, to_world
from khadbot.encounter.analysis.units import first_instance, number_npcs, numbered_npcs
from khadbot.encounter.config_files import (
    EncounterFile,
    ReplayView,
    ReplayViewDebuff,
    encfile_hash,
    load_encounter_view,
    replay_hash,
)
from khadbot.encounter.models import Actor, PlayerBuild, Pull
from khadbot.encounter.spec_roles import SpecRoles
from khadbot.encounter.store import EventStore

RESPONSE_VERSION = 5  # part of the ETag: raise it when the response gains or changes a field, or drops samples
TRACK_THIN_MS = 200  # a unit's samples are kept this far apart at least
HEALTH_BUCKET_MS = 1000  # at most one health point per unit per bucket
DEATH_ECHO_MS = 1000  # a sample this soon after a unit's death is a late hit on it, not the unit alive again
QUIET_MS = 5000  # an NPC unheard of for less than this at the pull's end may still be there

DEBUFF_VERSION = 4  # bump when the intervals built from the same rows change, so cached answers are refetched
Unit = tuple[int, int | None]  # (actor ID, instance)

# ---------------------------------------------------------------------------
# Tracks
# ---------------------------------------------------------------------------


def thin_track(t_ms: list[int], map_id: list[int], interval_ms: int) -> list[int]:
    """
    The indices of the samples to keep: the first, then each one at least ``interval_ms`` after the last one kept or
    on another map than it. ``t_ms`` is ascending.
    """
    keep: list[int] = []
    last_t = last_map = None
    for i, (t, m) in enumerate(zip(t_ms, map_id, strict=True)):
        if last_t is None or t - last_t >= interval_ms or m != last_map:
            keep.append(i)
            last_t, last_map = t, m
    return keep


def _world_yards(x: int, y: int) -> tuple[float, float]:
    """A sample's world position rounded to one decimal; ``+ 0.0`` turns a negative zero into zero."""
    wx, wy = to_world(x, y)
    return round(wx, 1) + 0.0, round(wy, 1) + 0.0


def _tracks(positions: pl.DataFrame, kinds: dict[int, str]) -> tuple[list[PositionTrack], list[int]]:
    """Each known unit's track, thinned, units in (actor, instance) order; and the floors they stand on."""
    live = placed_samples(positions).sort(["actor_id", "instance", "t_ms"], nulls_last=False)
    tracks: list[PositionTrack] = []
    floors: set[int] = set()
    for group in live.partition_by(["actor_id", "instance"], maintain_order=True):
        actor_id = group["actor_id"][0]
        if actor_id not in kinds:
            continue
        t_ms, map_id = group["t_ms"].to_list(), group["map_id"].to_list()
        keep = thin_track(t_ms, map_id, TRACK_THIN_MS)
        xs, ys = group["x"].to_list(), group["y"].to_list()
        world = [_world_yards(xs[i], ys[i]) for i in keep]
        tracks.append(
            PositionTrack(
                actor_id=actor_id,
                instance=group["instance"][0],
                t_ms=[t_ms[i] for i in keep],
                x=[w[0] for w in world],
                y=[w[1] for w in world],
                uimap_id=[map_id[i] for i in keep],
            )
        )
        floors.update(map_id[i] for i in keep)
    return tracks, sorted(floors)


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


def _health(events: pl.DataFrame, units: set[Unit]) -> list[HealthSeries]:
    """The last ``hp_pct`` of each second for every unit with a track, from the rows that target it."""
    rows = (
        events.filter(pl.col("hp_pct").is_not_null() & pl.col("target_id").is_not_null())
        .select("t_ms", "seq", actor_id="target_id", instance="target_instance", pct="hp_pct")
        .with_columns(bucket=pl.col("t_ms") // HEALTH_BUCKET_MS)
        .sort("t_ms", "seq")
        .unique(subset=["actor_id", "instance", "bucket"], keep="last", maintain_order=True)
        .sort("actor_id", "instance", "t_ms", nulls_last=False)
    )
    out: list[HealthSeries] = []
    for group in rows.partition_by(["actor_id", "instance"], maintain_order=True):
        unit = (group["actor_id"][0], group["instance"][0])
        if unit not in units:
            continue
        out.append(
            HealthSeries(
                actor_id=unit[0],
                instance=unit[1],
                t_ms=group["t_ms"].to_list(),
                pct=[round(p, 1) for p in group["pct"].to_list()],
            )
        )
    return out


# ---------------------------------------------------------------------------
# Deaths and departures
# ---------------------------------------------------------------------------


def npc_deaths(events: pl.DataFrame, npcs: set[int]) -> dict[tuple[int, int], list[int]]:
    """Each NPC unit's death times (keyed by actor and instance, null read as 1), ascending and distinct."""
    if not npcs:
        return {}
    rows = events.filter((pl.col("type").cast(pl.Utf8) == "death") & pl.col("target_id").is_in(list(npcs))).sort(
        "t_ms", "seq"
    )
    out: dict[tuple[int, int], list[int]] = {}
    for t, actor, instance in rows.select("t_ms", "target_id", "target_instance").iter_rows():
        times = out.setdefault((actor, first_instance(instance)), [])
        if not times or t != times[-1]:
            times.append(t)
    return out


def unit_deaths(events: pl.DataFrame, npcs: set[int]) -> pl.DataFrame:
    """Every unit's deaths as ``(actor_id, unit, death_ms)``, ``unit`` its instance with null read as 1 for an NPC."""
    return events.filter((pl.col("type").cast(pl.Utf8) == "death") & pl.col("target_id").is_not_null()).select(
        actor_id="target_id",
        unit=pl.when(pl.col("target_id").is_in(list(npcs))).then(pl.col("target_instance").fill_null(1)).otherwise(0),
        death_ms="t_ms",
    )


def drop_death_echoes(positions: pl.DataFrame, events: pl.DataFrame, npcs: set[int]) -> pl.DataFrame:
    """``positions`` without the samples up to ``DEATH_ECHO_MS`` after their own unit's death."""
    rows = positions.with_row_index("row").with_columns(
        unit=pl.when(pl.col("actor_id").is_in(list(npcs))).then(pl.col("instance").fill_null(1)).otherwise(0)
    )
    echoes = rows.join(unit_deaths(events, npcs), on=["actor_id", "unit"]).filter(
        (pl.col("t_ms") > pl.col("death_ms")) & (pl.col("t_ms") <= pl.col("death_ms") + DEATH_ECHO_MS)
    )
    return rows.filter(~pl.col("row").is_in(echoes["row"].to_list())).drop("row", "unit")


def npc_departures(
    events: pl.DataFrame,
    tracks: list[PositionTrack],
    npcs: set[int],
    bosses: set[int],
    deaths: Mapping[tuple[int, int], list[int]],
    end_ms: int,
) -> dict[tuple[int, int], int]:
    """
    When each NPC unit with a track was last heard of, for those that left the pull without dying: its last sample, or
    a later row that names it as target, as the caster, or as the source of a debuff (one that ends with its caster
    would otherwise outlive it). Damage alone isn't heard: an effect left on the floor goes on without its caster. For
    a boss it is, because some bosses only ever deal damage. Left out are a unit whose last death has no later sample,
    and one heard of less than ``QUIET_MS`` before ``end_ms``.
    """
    kind = pl.col("type").cast(pl.Utf8)
    own = kind.is_in(["cast", "begincast"]) | kind.str.contains("debuff") | pl.col("source_id").is_in(list(bosses))
    heard: dict[tuple[int, int], int] = {}
    for side, rows in (("target", events), ("source", events.filter(own))):
        latest = (
            rows.filter(pl.col(f"{side}_id").is_in(list(npcs)))
            .group_by(actor=pl.col(f"{side}_id"), unit=pl.col(f"{side}_instance").fill_null(1))
            .agg(pl.col("t_ms").max())
        )
        for actor, unit, t in latest.iter_rows():
            heard[actor, unit] = max(t, heard.get((actor, unit), t))
    out: dict[tuple[int, int], int] = {}
    for track in tracks:
        key = (track.actor_id, first_instance(track.instance))
        if track.actor_id not in npcs or (key in deaths and deaths[key][-1] >= track.t_ms[-1]):
            continue
        last = max(track.t_ms[-1], heard.get(key, 0))
        if end_ms - last >= QUIET_MS:
            out[key] = last
    return out


# ---------------------------------------------------------------------------
# Debuffs
# ---------------------------------------------------------------------------


def _debuffs(
    events: pl.DataFrame,
    players: set[int],
    mechanic_of: dict[int, str],
    end_ms: int,
    authored: Mapping[int, ReplayViewDebuff],
    recorded: bool,
) -> dict[int, list[DebuffInterval]]:
    """
    The encounter file's debuffs on players (``analysis.debuffs.debuff_spans``), each with its mechanic and how it
    ended, for which ``authored`` has the replay fields; ``recorded`` is ``ends_recorded``.
    """
    out: dict[int, list[DebuffInterval]] = {}
    spans = debuff_spans(events, players, mechanic_of, end_ms)
    for span, end in zip(spans, debuff_ends(events, spans, authored, end_ms, recorded=recorded), strict=True):
        out.setdefault(span.player_id, []).append(
            DebuffInterval(
                ability_id=span.ability_id,
                mechanic_id=mechanic_of[span.ability_id],
                start_ms=span.start_ms,
                end_ms=span.end_ms,
                stacks=[StackPoint(t_ms=s.t_ms, n=s.n) for s in span.stacks],
                reapplied_ms=end.reapplied_ms,
                outcome=end.outcome,
            )
        )
    return out


# ---------------------------------------------------------------------------
# The response
# ---------------------------------------------------------------------------


def build_positions(
    store: EventStore,
    pull: Pull,
    actors: list[Actor],
    enc: EncounterFile | None,
    replay: ReplayView,
    positions_hash: str,
    roles: SpecRoles | None = None,
    builds: list[PlayerBuild] | None = None,
    *,
    recorded: bool,
) -> PullPositions:
    """
    The pull's positions, health, debuffs, and when NPCs died or left. Pets are left out. ``enc`` is the pull's encounter file
    for its difficulty (None: no debuff is an encounter debuff, so there are none) and ``replay`` its replay fields on
    the pull's day. ``recorded`` is false when rows that tell how a debuff ended weren't all loaded. A player's role is
    their build's spec in ``roles``; without either, every role is null.
    """
    spec_of = {b.actor_id: b.spec_id for b in builds or []}
    known = {a.actor_id: a for a in actors if a.kind != "pet"}
    kinds = {i: "player" if a.kind == "player" else "npc" for i, a in known.items()}
    npcs = {i for i, k in kinds.items() if k == "npc"}
    positions = store.positions(pull.pull_key)
    numbered = numbered_npcs(positions, npcs)
    events = store.events(pull.pull_key)
    alive = drop_death_echoes(number_npcs(positions, numbered, "actor_id", "instance"), events, npcs)
    tracks, floors = _tracks(alive, kinds)
    mechanic_of = {ability: m.id for m in (enc.mechanics if enc else []) for ability in m.ability_ids}
    players = {i for i, k in kinds.items() if k == "player"}
    debuffs = _debuffs(events, players, mechanic_of, pull.duration_ms, replay.debuffs, recorded)
    health = _health(
        number_npcs(events, numbered, "target_id", "target_instance"), {(t.actor_id, t.instance) for t in tracks}
    )
    units = {(t.actor_id, t.instance) for t in tracks} | {(p, None) for p in debuffs}
    deaths = npc_deaths(events, npcs)
    bosses = {i for i, a in known.items() if a.kind == "boss"}
    gone = npc_departures(events, tracks, npcs, bosses, deaths, pull.duration_ms)
    return PullPositions(
        pull_key=pull.pull_key,
        positions_hash=positions_hash,
        uimap_ids=floors,
        actors=[
            PositionActor(
                id=i,
                instance=inst,
                name=known[i].name,
                kind="player" if kinds[i] == "player" else "npc",
                class_name=known[i].sub_type if kinds[i] == "player" else None,
                role=roles.role(spec_of.get(i)) if roles is not None and kinds[i] == "player" else None,
                boss=known[i].kind == "boss",
                game_id=known[i].game_id if kinds[i] == "npc" else None,
                death_ms=deaths.get((i, first_instance(inst)), []) if kinds[i] == "npc" else [],
                gone_ms=gone.get((i, first_instance(inst))) if kinds[i] == "npc" else None,
            )
            for i, inst in sorted(units, key=lambda u: (u[0], -1 if u[1] is None else u[1]))
        ],
        tracks=tracks,
        health=health,
        debuffs=[PlayerDebuffs(actor_id=p, intervals=v) for p, v in debuffs.items()],
    )


# ---------------------------------------------------------------------------
# The route's answer
# ---------------------------------------------------------------------------


def positions_response(
    ctx: ApiContext, request: Request, code: str, fight: int, roles: SpecRoles | None = None
) -> Response:
    """
    The pull's ``PullPositions`` as JSON, gzipped when accepted, or a 304 when ``If-None-Match`` names its ETag.
    ``roles`` is the specialization registry (None: every role is null). Raises ``pull_not_found``,
    ``report_not_found`` and 404 ``positions_unavailable`` (the pull has no position table).
    """
    began = ctx.report_start_ms(code)
    with ctx.lock:
        pull = next((p for p in ctx.pulls(code) if p.fight_id == fight), None)
        if pull is None:
            raise ApiError(404, "pull_not_found", f"Fight {fight} of report {code} has not been ingested.")
        store = ctx.data.store
        pos_hash = store.positions_hash(pull.pull_key)
        if pos_hash is None:
            raise ApiError(
                404,
                "positions_unavailable",
                f"Fight {fight} of report {code} was ingested before positions were stored; ingest it again.",
            )
        enc = load_encounter_view(pull.encounter_id, pull.difficulty, ctx.data.encounter_root_for(pull.encounter_id))
        replay = ctx.replay_view(pull, began)
        recorded = ends_recorded(store.truncated(pull.pull_key), ctx.fetched(code, fight))
        inputs = [
            RESPONSE_VERSION,
            store.events_hash(pull.pull_key),
            encfile_hash(enc),
            replay_hash(replay),
            recorded,
            store.builds_hash(pull.pull_key),
            roles.digest if roles is not None else None,
            DEBUFF_VERSION,
        ]
        rest = hashlib.sha256(":".join(str(i) for i in inputs).encode()).hexdigest()[:12]
        etag = f'"{pos_hash}-{rest}"'

        def build() -> bytes:
            builds = store.builds(pull.pull_key) if roles is not None else None
            positions = build_positions(
                store, pull, store.actors(code), enc, replay, pos_hash, roles, builds, recorded=recorded
            )
            return positions.model_dump_json().encode()

        return revalidated_response(request, etag, build)
