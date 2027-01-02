"""
encounter/analysis/positions.py

Lookups over a pull's position table (``store.POSITION_SCHEMA``): where an actor was at a moment, and how far
apart two samples are; and over its facing table (``store.FACING_SCHEMA``): which way an enemy unit faced.

Positions are in WCL's map units, 1/100 yard (players run 700 to 750 units/s at a base speed of 7 yards/s).
The table stores raw units; ``distance_yd`` converts for what people and the analyst read, and ``to_world`` converts
to the game's world yards, the one place the axes are swapped (the API speaks only world yards). A unit is only
sampled on rows where it is the resource actor, so every lookup returns the sample's age and the caller
decides how old is too old.

``map_id`` is WCL's ``mapID``: the UI map the unit's client was on. A pull can span several maps (another
floor, a portal to a separate area, part of the raid sent elsewhere), and coordinates on two maps share no
frame, so nothing may measure across them: ``distance_yd`` returns None, and a caller pairing two units takes
each unit's latest sample (``latest_per_unit``) before matching maps, never an older sample that happens to be on
the wanted map. Anything that follows one unit over time must also break its track where ``map_id`` changes.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass

import polars as pl

UNITS_PER_YARD = 100


@dataclass(frozen=True)
class Sample:
    """One position sample (raw units), taken ``age_ms`` before the moment it was looked up for."""

    t_ms: int
    actor_id: int
    instance: int | None
    x: int
    y: int
    map_id: int | None
    age_ms: int


# ---------------------------------------------------------------------------
# What the replay places
# ---------------------------------------------------------------------------


def placed_samples(positions: pl.DataFrame) -> pl.DataFrame:
    """
    The samples that say where a unit was. WCL also logs samples that don't: on map 0 (no map), and at exactly
    ``(0, 0)`` on a real map, the world's origin, far from the room the unit is in.
    """
    return positions.filter((pl.col("map_id").fill_null(0) > 0) & ((pl.col("x") != 0) | (pl.col("y") != 0)))


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------


def _before(
    positions: pl.DataFrame, actor_ids: Iterable[int], t_ms: int, instance: int | None, max_age_ms: int | None
) -> pl.DataFrame:
    """Samples of ``actor_ids`` at or before ``t_ms`` (and within ``max_age_ms``), oldest first, ties in table order."""
    cond = pl.col("actor_id").is_in(list(actor_ids)) & (pl.col("t_ms") <= t_ms)
    if instance is not None:
        cond &= pl.col("instance") == instance
    if max_age_ms is not None:
        cond &= pl.col("t_ms") >= t_ms - max_age_ms
    return positions.filter(cond).sort("t_ms", maintain_order=True)


def _sample(r: dict, t_ms: int) -> Sample:
    return Sample(
        t_ms=r["t_ms"],
        actor_id=r["actor_id"],
        instance=r["instance"],
        x=r["x"],
        y=r["y"],
        map_id=r["map_id"],
        age_ms=t_ms - r["t_ms"],
    )


def position_at(
    positions: pl.DataFrame,
    actor_ids: Iterable[int],
    t_ms: int,
    *,
    instance: int | None = None,
    max_age_ms: int | None,
) -> Sample | None:
    """
    The latest sample at or before ``t_ms`` for any of ``actor_ids`` (only ``instance`` when given), with its
    age. None when there is none, or when it is older than ``max_age_ms`` (None: no age limit).
    """
    rows = _before(positions, actor_ids, t_ms, instance, max_age_ms)
    if rows.is_empty():
        return None
    # Latest last; same-millisecond samples break ties by the table's own order (actor, instance, x, y).
    return _sample(rows.row(-1, named=True), t_ms)


def latest_per_unit(
    positions: pl.DataFrame, actor_ids: Iterable[int], t_ms: int, *, max_age_ms: int | None
) -> list[Sample]:
    """
    Each unit's (actor and instance) latest sample at or before ``t_ms``, at most ``max_age_ms`` old (None: no
    limit), oldest first. A unit that has since moved to another map shows up on its new map only.
    """
    rows = _before(positions, actor_ids, t_ms, None, max_age_ms)
    latest = rows.unique(subset=["actor_id", "instance"], keep="last", maintain_order=True).sort(
        "t_ms", maintain_order=True
    )
    return [_sample(r, t_ms) for r in latest.iter_rows(named=True)]


def to_world(x: float, y: float) -> tuple[float, float]:
    """
    WCL map units to the game's world coordinates in yards, as ``(world X, world Y)``: world X (north) is ``y / 100``
    and world Y (west) is ``-x / 100`` (``docs/wcl/positions.md``).
    """
    return y / UNITS_PER_YARD, -x / UNITS_PER_YARD


def distance_yd(a: Sample, b: Sample) -> float | None:
    """Straight-line distance in yards; None if the samples are on different maps."""
    if a.map_id != b.map_id:
        return None
    return math.hypot(a.x - b.x, a.y - b.y) / UNITS_PER_YARD


# ---------------------------------------------------------------------------
# Facings
# ---------------------------------------------------------------------------


def world_heading(facing: int) -> float:
    """
    WCL's ``facing`` as a heading in the frame ``to_world`` returns, in radians from 0 up to 2 pi: the unit faces
    ``(cos h, sin h)`` in (world X, world Y), so 0 is north and pi / 2 is west.

    WCL sends hundredths of a radian that grow clockwise, so the direction in its raw ``x`` and ``y`` is
    ``-facing / 100``; ``to_world`` turns those axes by a quarter (``docs/wcl/positions.md``).
    """
    return (-facing / 100 - math.pi / 2) % (2 * math.pi)


@dataclass(frozen=True)
class Facing:
    """Which way a unit faced (``world_heading``), sampled ``age_ms`` before the moment it was looked up for."""

    t_ms: int
    heading: float
    age_ms: int


class FacingIndex:
    """
    Lookups over one pull's facing table (``EventStore.facing``). Build it once per pull: a lookup is then a binary
    search in the unit's own samples.
    """

    def __init__(self, table: pl.DataFrame) -> None:
        self._units: dict[tuple[int, int], tuple[list[int], list[int | None]]] = {}
        rows = table.sort("t_ms", maintain_order=True).select("actor_id", "instance", "t_ms", "facing")
        for actor_id, instance, t_ms, facing in rows.iter_rows():
            times, facings = self._units.setdefault((actor_id, instance), ([], []))
            times.append(t_ms)
            facings.append(facing)

    def at(self, actor_id: int, instance: int | None, t_ms: int, *, max_age_ms: int | None) -> Facing | None:
        """
        The unit's latest facing at or before ``t_ms``, never a later one, with its age. A missing ``instance`` is
        read as 1. None when the unit has no sample by then, when the latest is older than ``max_age_ms`` (None: no
        age limit), or when the log's rows of that moment disagree.
        """
        times, facings = self._units.get((actor_id, 1 if instance is None else instance), ([], []))
        i = bisect_right(times, t_ms) - 1
        if i < 0:
            return None
        facing, age = facings[i], t_ms - times[i]
        if facing is None or (max_age_ms is not None and age > max_age_ms):
            return None
        return Facing(t_ms=times[i], heading=world_heading(facing), age_ms=age)

    def unchanged_since(self, actor_id: int, instance: int | None, t_ms: int, *, since_ms: int) -> int | None:
        """
        The first sample from ``since_ms`` on after which every sample up to ``t_ms`` has the facing ``at`` gives for
        ``t_ms``. None when no sample lies between the two, or the latest is a moment whose rows disagree.
        """
        times, facings = self._units.get((actor_id, 1 if instance is None else instance), ([], []))
        i = last = bisect_right(times, t_ms) - 1
        if i < 0 or times[i] < since_ms or facings[i] is None:
            return None
        while i > 0 and times[i - 1] >= since_ms and facings[i - 1] == facings[last]:
            i -= 1
        return times[i]


__all__ = [
    "UNITS_PER_YARD",
    "Facing",
    "FacingIndex",
    "Sample",
    "distance_yd",
    "latest_per_unit",
    "position_at",
    "to_world",
    "world_heading",
]
