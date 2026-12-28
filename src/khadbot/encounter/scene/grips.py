"""
encounter/scene/grips.py

Who moved whom: the casts of the replay list's ``grips`` (``config/registries/replay_utility.yaml``), with where the
moved unit stood, and where and when it landed, when the stored positions show both.

- No log row says where a unit was moved to. A landing is read from the moved player's own samples: a run of steps
  faster than anyone moves on foot, starting soon after the cast, and ending in a sample they are no longer flying from.
  Without all of that both spots and the landing's time are null. The figures are in ``docs/encounter/replay-scene.md``.
- An NPC is placed only when it swings, casts or is hit, so a gripped add's landing is never read: only where it stood.
- A grip that pulls others (Gorefiend's Grasp, Abomination Limb) gives the place they are pulled to and no one's track.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Iterable, Sequence
from typing import NamedTuple

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.positions import UNITS_PER_YARD, to_world
from khadbot.encounter.analysis.units import first_instance
from khadbot.encounter.annotate import type_is
from khadbot.encounter.config_files import ReplayGrip
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource, Spot, Unit

GRIPS_VERSION = 3  # part of the scene's ETag: raise it when the same rows give another answer

FRESH_MS = 1000  # an older sample doesn't say where a unit is at a cast
FLIGHT_YD_S = 20.0  # faster than this is no one's running speed
FLIGHT_MIN_STEP_YD = 1.0  # shorter steps between two samples are jitter, however fast they read
FLIGHT_BUCKET_MS = 100  # one sample is kept per this long: samples bunch up, and a bunch reads as a jump
FLIGHT_START_MS = 800  # a move that starts later than this after the cast is not the grip's
FLIGHT_GAP_MS = 300  # fast steps further apart than this are two moves
FLIGHT_STEP_MS = 600  # samples further apart than this say nothing about the speed between them
FLIGHT_MAX_MS = 2500  # a grip has landed by now
LANDING_CONFIRM_MS = 800  # a sample this soon after the landing shows it ended there


class SceneGrip(BaseModel):
    """One cast that moves a unit."""

    event_ref: Ref = Field(description="Evidence ref of the cast")
    t_ms: int = Field(description="When it was cast, ms from fight start")
    ability_id: int
    by: int = Field(description="Actor ID of the player who cast it")
    target: Unit | None = Field(
        description="The unit the cast names: who was moved, or for a spell that pulls others, who they are pulled to. "
        "Null when it names nobody but the caster"
    )
    from_spot: Spot | None = Field(
        description="Where the moved unit stood at the cast. Null when not known, and for a spell that pulls others"
    )
    to_spot: Spot | None = Field(
        description="Where the moved player landed, or the place a spell that pulls others pulls to. Null when not "
        "known: a landing is given only when the positions show the flight, and never for an NPC"
    )
    distance_yd: float | None = Field(description="Yards from `from_spot` to `to_spot`; null without both")
    landed_ms: int | None = Field(
        description="When the moved player landed, ms from fight start: the time of their sample at `to_spot`, so "
        "nothing of the landing is known before it. Null when no landing was read, and for a spell that pulls others"
    )


# ---------------------------------------------------------------------------
# Tracks
# ---------------------------------------------------------------------------


class _Sample(NamedTuple):
    t: int
    x: int
    y: int
    map_id: int


_Key = tuple[int, int]  # (actor ID, instance), a missing instance read as 1


class _Cast(NamedTuple):
    seq: int
    t: int
    ability: int
    source: int
    instance: int | None
    target: int | None
    target_instance: int | None


def _tracks(src: SceneSource, casts: Sequence[_Cast]) -> dict[_Key, list[_Sample]]:
    """The samples a cast can read, of the units the casts name or are by."""
    units = {a for c in casts for a in (c.source, c.target) if a is not None}
    near = [pl.col("t_ms").is_between(c.t - FRESH_MS, c.t + FLIGHT_MAX_MS + LANDING_CONFIRM_MS) for c in casts]
    wanted = src.positions.filter(pl.col("actor_id").is_in(list(units)))
    rows = wanted.filter(pl.any_horizontal(near)).sort("t_ms", maintain_order=True) if casts else wanted.clear()
    out: dict[_Key, list[_Sample]] = {}
    for actor, instance, *rest in rows.select("actor_id", "instance", "t_ms", "x", "y", "map_id").iter_rows():
        out.setdefault((actor, first_instance(instance)), []).append(_Sample(*rest))
    return out


def _at(track: list[_Sample], t_ms: int) -> _Sample | None:
    """The latest sample at or before ``t_ms``, unless it is older than ``FRESH_MS``."""
    i = bisect_right(track, t_ms, key=lambda s: s.t)
    return track[i - 1] if i and t_ms - track[i - 1].t <= FRESH_MS else None


def _spot(s: _Sample) -> Spot:
    x, y = to_world(s.x, s.y)
    return Spot(x=round(x, 1) + 0.0, y=round(y, 1) + 0.0, uimap_id=s.map_id)


def _yards(a: _Sample, b: _Sample) -> float:
    return math.hypot(a.x - b.x, a.y - b.y) / UNITS_PER_YARD


def _flying(a: _Sample, b: _Sample) -> bool:
    """Whether the step from ``a`` to ``b`` is too fast for someone on foot."""
    dt = b.t - a.t
    if a.map_id != b.map_id or not 0 < dt <= FLIGHT_STEP_MS:
        return False
    yards = _yards(a, b)
    return yards >= FLIGHT_MIN_STEP_YD and yards * 1000 > FLIGHT_YD_S * dt


def _landing(track: list[_Sample], t_ms: int, start: _Sample) -> _Sample | None:
    """Where a player moved by a grip cast at ``t_ms`` landed, from ``start``; None unless the samples show it."""
    lo = bisect_right(track, t_ms, key=lambda s: s.t)
    hi = bisect_right(track, t_ms + FLIGHT_MAX_MS + LANDING_CONFIRM_MS, key=lambda s: s.t)
    kept = {(s.t - t_ms) // FLIGHT_BUCKET_MS: s for s in track[lo:hi]}  # each bucket's last sample
    samples = [start, *kept.values()]
    end: int | None = None  # index of the flight's last sample
    for i in range(1, len(samples)):
        a, b = samples[i - 1], samples[i]
        if not _flying(a, b):
            continue
        if end is None:
            if a.t > t_ms + FLIGHT_START_MS:
                return None
        elif a.t - samples[end].t > FLIGHT_GAP_MS:
            break
        end = i
    if end is None or end + 1 == len(samples):
        return None
    landed, after = samples[end], samples[end + 1]
    if landed.t > t_ms + FLIGHT_MAX_MS or after.t - landed.t > LANDING_CONFIRM_MS or _flying(landed, after):
        return None
    return landed if landed.map_id == start.map_id else None


# ---------------------------------------------------------------------------
# The section
# ---------------------------------------------------------------------------


def _casts(src: SceneSource, grips: Iterable[int]) -> list[_Cast]:
    rows = (
        src.events.filter(
            type_is("cast")
            & (pl.col("data_type") == "Casts")
            & pl.col("ability_id").is_in(list(grips))
            & pl.col("source_id").is_not_null()
        )
        .sort("seq")
        .select("seq", "t_ms", "ability_id", "source_id", "source_instance", "target_id", "target_instance")
    )
    return [_Cast(*r) for r in rows.iter_rows()]


def _grip(src: SceneSource, grip: ReplayGrip, c: _Cast, by: int, tracks: dict[_Key, list[_Sample]]) -> SceneGrip | None:
    """One cast as a grip; None when it moved nothing the replay shows."""
    named = c.target if c.target is not None and c.target not in (c.source, by) else None
    player = named if src.is_player(named) else None
    npc = named if src.is_npc(named) else None
    target: Unit | None = None
    start: _Sample | None = None
    end: _Sample | None = None
    landed: int | None = None
    if grip.moves in ("ally", "unit") and player is not None:
        target = Unit(actor_id=player, instance=None)
        track = tracks.get((player, 1), [])
        start = _at(track, c.t)
        end = _landing(track, c.t, start) if start is not None else None
        if end is None:
            start = None  # half a move says nothing
        else:
            landed = end.t
    elif grip.moves == "unit" and npc is not None and src.actors[npc].kind != "boss":
        target = src.unit(npc, c.target_instance)
        start = _at(tracks.get((npc, first_instance(c.target_instance)), []), c.t)
    elif grip.moves == "around_target" and (player is not None or npc is not None):
        target = Unit(actor_id=player, instance=None) if player is not None else src.unit(npc, c.target_instance)
        end = _at(tracks.get((target.actor_id, first_instance(target.instance)), []), c.t)
    elif grip.moves == "around_target" and c.target not in (c.source, by):
        pass  # no unit named, or one the positions aren't read for, such as a pet: the place stays unknown
    elif grip.moves in ("around_target", "around_caster"):
        end = _at(tracks.get((c.source, first_instance(c.instance)), []), c.t)
    else:  # an ally spell on no other player, or a Death Grip on a boss (it only taunts) or on nothing
        return None
    return SceneGrip(
        event_ref=make_ref(src.pull.pull_key, "event", c.seq),
        t_ms=c.t,
        ability_id=c.ability,
        by=by,
        target=target,
        from_spot=_spot(start) if start is not None else None,
        to_spot=_spot(end) if end is not None else None,
        distance_yd=round(_yards(start, end), 1) if start is not None and end is not None else None,
        landed_ms=landed,
    )


def build_grips(src: SceneSource) -> tuple[list[SceneGrip], list[SceneGap]]:
    """The pull's grips in log order, and the gap when the casts were cut short."""
    grips = {g.spell_id: g for g in src.replay_utility.grips}
    casts = _casts(src, grips)
    tracks = _tracks(src, casts)
    out: list[SceneGrip] = []
    for c in casts:
        by = src.player_behind(c.source)
        if by is None:
            continue
        row = _grip(src, grips[c.ability], c, by, tracks)
        if row is not None:
            out.append(row)
    cut = "Casts" in src.truncated
    return out, [SceneGap(section="grips", reason="truncated", partial=bool(out))] if cut else []


__all__ = ["GRIPS_VERSION", "SceneGrip", "build_grips"]
