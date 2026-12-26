"""
encounter/scene/aims.py

Which way each frontal pointed. The encounter file names a frontal's cast and what its aim is read from
(``replay.frontal.aim``); a frontal has a row only when it finished and the log settles its direction:

- ``facing``: the way the caster faced at the finish.
- ``cast_target``: the one player the finish names.
- ``melee_target``: the player the caster last swung at, unless the log shows it had turned to someone else by then
  (``_melee_target``).
- ``marked_player``: the one player with the debuff that marks who it is aimed at.

A frontal turns with its target until the finish, so its direction holds from there. What is known earlier is who it
follows, never where it will point: ``preview_from_ms`` says from when. One the encounter file says ``locks``
(``replay.frontal.turns``) points where its target stood when the cast began, and its direction holds from then:
``settled_from_ms`` says from when for both. The figures behind the windows below are in ``docs/encounter/replay-aims.md``.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from typing import Literal, NamedTuple

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.positions import UNITS_PER_YARD, FacingIndex, to_world
from khadbot.encounter.analysis.units import first_instance
from khadbot.encounter.annotate import type_is
from khadbot.encounter.config_files import ReplayAim, ReplayAimMark
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.casts import CastRow, SceneCast, UnitKey, enemy_casts, finish_target
from khadbot.encounter.scene.grips import FRESH_MS
from khadbot.encounter.scene.holds import aggro_rows
from khadbot.encounter.scene.models import SceneGap, SceneSource, Unit

AIMS_VERSION = 1  # part of the scene's ETag: raise it when the same rows give another answer

SWING_MS = 8000  # a caster's last swing longer before the finish no longer says who it is on
MARK_ENDS_MS = 100  # the mark goes as the frontal lands, a little before or after it
SAME_CAST_MS = 60  # rows of one unbarred cast
MAX_GAP_MS = 1200  # a unit's place is read between two samples at most this far apart
MIN_APART_YD = 1.0  # any closer, and a small step decides the direction

KnownBy = Literal["facing", "cast_target", "melee_target", "marked_player"]

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class SceneAim(BaseModel):
    """Which way one frontal pointed when it went off, from when that holds, and how it is known."""

    event_ref: Ref = Field(description="Evidence ref of the cast's finish")
    cast_ref: Ref | None = Field(
        description="The `event_ref` of its row in `casts`; null for a frontal the log gives no cast time, which has none"
    )
    caster: Unit
    ability_id: int = Field(description="The key of its facts in `mechanics.frontals`")
    known_by: KnownBy = Field(
        description="What the direction rests on. `facing`: the caster's logged facing. `cast_target`: the player the "
        "finish names. `melee_target`: the player the caster was meleeing, which the log never says it aimed at. "
        "`marked_player`: the player with the debuff that marks its target"
    )
    player_id: int | None = Field(description="Actor ID of the player it was aimed at; null for `facing`")
    start_ms: int = Field(
        description="When the cast began, ms from fight start: its start, the mark for a `marked_player` one without a "
        "cast time, else the finish"
    )
    preview_from_ms: int | None = Field(
        description="From here to `end_ms` the log already says it is aimed at `player_id`, wherever they go, and not "
        "yet where it will point: a line to them is a preview, not the recorded aim. Null when only the finish tells, "
        "and for a frontal that locks"
    )
    settled_from_ms: int = Field(
        description="`settled_heading` holds from here on, never before. The finish, but for a frontal that locks: then "
        "the start of its cast (or the mark, when that came later), and for `facing` the first facing logged since the "
        "start that is the one it went off in"
    )
    end_ms: int = Field(description="The finish, ms from fight start")
    settled_heading: float = Field(
        description="The direction it went off in, in radians from 0 up to 2 pi in the positions' frame: it points along "
        "(cos, sin) in (x, y)"
    )


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------


class _Finish(NamedTuple):
    """A frontal's finish, with the start of its cast when it has a cast time."""

    caster: UnitKey
    row: CastRow
    cast: SceneCast | None


def _finishes(
    rows: Mapping[UnitKey, list[CastRow]], casts: Sequence[SceneCast], frontals: Collection[int]
) -> list[_Finish]:
    """
    Every finished cast of ``frontals`` in log order. A finish without a start counts only for a spell that never has
    one in the pull: beside starts it is a tick, or a cast whose ending ``casts`` tells.
    """
    barred = {
        (c.caster.actor_id, first_instance(c.caster.instance), c.ability_id, c.end_ms): c
        for c in casts
        if c.ended == "finished" and c.ability_id in frontals
    }
    with_starts = {c.ability_id for c in casts}
    out: list[_Finish] = []
    for caster, mine in rows.items():
        last: dict[int, int] = {}
        for row in mine:
            if row.kind != "cast" or row.ability not in frontals:
                continue
            if row.ability in with_starts:
                cast = barred.pop((*caster, row.ability, row.t), None)
                if cast is not None:
                    out.append(_Finish(caster, row, cast))
            elif row.t - last.get(row.ability, -SAME_CAST_MS - 1) > SAME_CAST_MS:
                last[row.ability] = row.t
                out.append(_Finish(caster, row, None))
    return sorted(out, key=lambda f: f.row.seq)


# ---------------------------------------------------------------------------
# Who it was aimed at
# ---------------------------------------------------------------------------


class _Aggro(NamedTuple):
    t: int
    target: int
    kind: str  # "melee" or "taunt"


def _aggro(src: SceneSource) -> dict[UnitKey, list[_Aggro]]:
    """Each NPC's swings, on pets too, and the taunts on it, in log order."""
    out: dict[UnitKey, list[_Aggro]] = defaultdict(list)
    for _, t, npc, instance, target, kind in src.shared(aggro_rows).iter_rows():
        if kind != "death":
            out[(npc, first_instance(instance))].append(_Aggro(t, target, kind))
    return out


def _melee_target(events: Sequence[_Aggro], finish_ms: int) -> tuple[int, int] | None:
    """
    Who the caster last swung at before the finish, and when. None when the log contradicts that it was still on them: a
    taunt came between that swing and the finish, or the next swing is at someone else with no taunt after the finish
    to explain it. Tanks who swap on the frontal make the next swing alone no contradiction.
    """
    swings = [e for e in events if e.kind == "melee" and finish_ms - SWING_MS <= e.t <= finish_ms + SWING_MS]
    before = [e for e in swings if e.t <= finish_ms]
    if not before:
        return None
    last = before[-1]
    taunts = [e.t for e in events if e.kind == "taunt"]
    if any(last.t < t <= finish_ms for t in taunts):
        return None
    after = next((e for e in swings if e.t > finish_ms), None)
    if after is not None and after.target != last.target and not any(finish_ms < t <= after.t for t in taunts):
        return None
    return last.target, last.t


class _Mark(NamedTuple):
    player: int
    start: int
    end: int
    by: UnitKey


def _marks(src: SceneSource, debuffs: Collection[int]) -> dict[int, list[_Mark]]:
    """Every stretch of a player having one of ``debuffs``, by debuff."""
    if not debuffs:
        return {}
    rows = (
        src.events.filter(
            pl.col("ability_id").is_in(list(debuffs))
            & type_is("applydebuff", "removedebuff")
            & pl.col("target_id").is_in(src.pull.friendly_player_ids)
        )
        .sort("seq")
        .select(pl.col("type").cast(pl.Utf8), "t_ms", "ability_id", "target_id", "source_id", "source_instance")
    )
    since: dict[tuple[int, int, UnitKey], int] = {}
    out: dict[int, list[_Mark]] = defaultdict(list)
    for kind, t, debuff, player, source, instance in rows.iter_rows():
        key = (debuff, player, (source, first_instance(instance)))
        if kind == "applydebuff":
            since.setdefault(key, t)
        elif key in since:
            out[debuff].append(_Mark(player, since.pop(key), t, key[2]))
    for (debuff, player, by), start in since.items():
        out[debuff].append(_Mark(player, start, src.pull.duration_ms, by))
    return out


def _marked(marks: Sequence[_Mark], finish: _Finish) -> tuple[int, int] | None:
    """The one player marked at the finish, and since when. Of several, the one its own caster marked."""
    t = finish.row.t
    on = [m for m in marks if m.start <= t <= m.end + MARK_ENDS_MS]
    if len({m.player for m in on}) > 1:
        on = [m for m in on if m.by == finish.caster]
    if len({m.player for m in on}) != 1:
        return None
    return on[0].player, min(m.start for m in on)


# ---------------------------------------------------------------------------
# Where they stood
# ---------------------------------------------------------------------------


class _Place(NamedTuple):
    """In WCL's units."""

    x: float
    y: float
    uimap_id: int


class _Track(NamedTuple):
    times: list[int]
    x: list[int]
    y: list[int]
    maps: list[int]

    def at(self, t: int) -> _Place | None:
        """Between the samples around ``t`` when they are close, else at the last one while it is fresh."""
        i = bisect_right(self.times, t) - 1
        if i < 0:
            return None
        since, x, y, uimap_id = t - self.times[i], self.x[i], self.y[i], self.maps[i]
        if since and i + 1 < len(self.times) and self.maps[i + 1] == uimap_id:
            gap = self.times[i + 1] - self.times[i]
            if gap <= MAX_GAP_MS:
                part = since / gap
                return _Place(x + (self.x[i + 1] - x) * part, y + (self.y[i + 1] - y) * part, uimap_id)
        return _Place(x, y, uimap_id) if since <= FRESH_MS else None


def _tracks(src: SceneSource, actors: Collection[int], moments: Collection[int]) -> dict[UnitKey, _Track]:
    """The samples of ``actors`` that ``_Track.at`` can use for one of ``moments``."""
    near = {t // MAX_GAP_MS + step for t in moments for step in (-1, 0, 1)}
    rows = src.positions.filter(
        pl.col("actor_id").is_in(list(actors)) & (pl.col("t_ms") // MAX_GAP_MS).is_in(list(near))
    ).sort("t_ms", maintain_order=True)
    parts = rows.partition_by("actor_id", "instance", as_dict=True, maintain_order=True)
    return {
        (actor, first_instance(instance)): _Track(*(part[c].to_list() for c in ("t_ms", "x", "y", "map_id")))
        for (actor, instance), part in parts.items()
    }


def _heading(caster: _Place | None, player: _Place | None) -> float | None:
    """The direction from one place to the other in world coordinates; None when they are too close to have one."""
    if caster is None or player is None or caster.uimap_id != player.uimap_id:
        return None
    if math.hypot(player.x - caster.x, player.y - caster.y) < MIN_APART_YD * UNITS_PER_YARD:
        return None
    north, west = to_world(player.x - caster.x, player.y - caster.y)
    return math.atan2(west, north) % (2 * math.pi)


# ---------------------------------------------------------------------------
# The section
# ---------------------------------------------------------------------------


class _Target(NamedTuple):
    player: int
    since_ms: int | None  # from when the log says so; None when only the finish does


def _gaps(src: SceneSource, cast: Collection[ReplayAim], rows: Sequence[SceneAim]) -> list[SceneGap]:
    """What the pull lacks of the rows its own frontals' aims are read from."""
    marked = any(isinstance(aim, ReplayAimMark) for aim in cast)
    lacks_facing = "facing" in cast and src.facing is None
    lacks_places = src.positions.is_empty() and any(aim != "facing" for aim in cast)
    gaps = []
    if lacks_facing or lacks_places:
        gaps.append(SceneGap(section="aims", reason="not_recorded", partial=bool(rows)))
    specs = {"Casts-Enemies"} | ({"Threat"} if "melee_target" in cast else set()) | ({"Debuffs"} if marked else set())
    return gaps + src.cut_short("aims", specs, rows)


def build_aims(src: SceneSource, casts: Sequence[SceneCast]) -> tuple[list[SceneAim], list[SceneGap]]:
    """
    The aims of the pull's frontals in log order, and the gaps when a frontal was cast and the pull lacks the rows its
    aim is read from. ``casts`` are the scene's.
    """
    aims = {ability: f.aim for ability, f in src.replay.frontals.items() if f.aim is not None}
    locking = {ability for ability in aims if src.replay.frontals[ability].turns == "locks"}
    if not aims:
        return [], []
    rows = src.shared(enemy_casts)
    finishes = _finishes(rows, casts, aims)
    used = [aims[f.row.ability] for f in finishes]
    aggro = _aggro(src) if "melee_target" in used else {}
    marks = _marks(src, {aim.marked_by for aim in used if isinstance(aim, ReplayAimMark)})
    casters = {f.caster[0] for f in finishes}
    facings = (
        FacingIndex(src.facing.filter(pl.col("actor_id").is_in(list(casters)))) if src.facing is not None else None
    )

    def target(f: _Finish, aim: ReplayAim) -> _Target | None:
        begun = f.row.t if f.cast is None else f.cast.start_ms
        if isinstance(aim, ReplayAimMark):
            marked = _marked(marks.get(aim.marked_by, ()), f)
            if marked is None:
                return None
            return _Target(marked[0], marked[1] if f.cast is None else max(begun, marked[1]))
        if aim == "melee_target":
            swung = _melee_target(aggro.get(f.caster, ()), begun if f.row.ability in locking else f.row.t)
            return _Target(swung[0], max(begun, swung[1])) if swung is not None else None
        named = finish_target(src, f.caster, f.row, rows[f.caster])
        return _Target(named.actor_id, None) if named is not None else None

    def settled_by_place(f: _Finish, at: _Target) -> int:
        """When a frontal aimed at a player stops turning."""
        if f.row.ability not in locking:
            return f.row.t
        begun = f.cast.start_ms if f.cast is not None else None
        return max((t for t in (begun, at.since_ms) if t is not None), default=f.row.t)

    found = [(f, aim, None if aim == "facing" else target(f, aim)) for f in finishes for aim in (aims[f.row.ability],)]
    moments = {settled_by_place(f, at) for f, _, at in found if at is not None}
    tracks = _tracks(src, casters | {at.player for _, _, at in found if at is not None}, moments)
    out: list[SceneAim] = []
    for f, aim, at in found:
        end, settled, heading = f.row.t, f.row.t, None
        locks = f.row.ability in locking
        begun = f.cast.start_ms if f.cast is not None else None
        if aim == "facing" and facings is not None:
            faced = facings.at(*f.caster, end, max_age_ms=FRESH_MS)
            heading = faced.heading if faced is not None else None
            held = facings.unchanged_since(*f.caster, end, since_ms=begun) if locks and begun is not None else None
            settled = end if held is None else held
        elif at is not None and src.is_player(at.player) and f.caster in tracks and (at.player, 1) in tracks:
            settled = settled_by_place(f, at)
            heading = _heading(tracks[f.caster].at(settled), tracks[at.player, 1].at(settled))
        if heading is None:
            continue
        since = at.since_ms if at is not None else None
        out.append(
            SceneAim(
                event_ref=make_ref(src.pull.pull_key, "event", f.row.seq),
                cast_ref=f.cast.event_ref if f.cast is not None else None,
                caster=src.unit(f.caster[0], f.row.instance),
                ability_id=f.row.ability,
                known_by="marked_player" if isinstance(aim, ReplayAimMark) else aim,
                player_id=at.player if at is not None else None,
                start_ms=begun if begun is not None else end if since is None else since,
                preview_from_ms=None if locks else since,
                settled_from_ms=settled,
                end_ms=end,
                settled_heading=round(heading, 3),
            )
        )
    return out, _gaps(src, used, out)


__all__ = ["AIMS_VERSION", "KnownBy", "SceneAim", "build_aims"]
