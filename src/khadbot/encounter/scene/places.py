"""
encounter/scene/places.py

Where the pull's players were at given moments, for the sections that place an event on them.
"""

from __future__ import annotations

from collections.abc import Collection

import polars as pl

from khadbot.encounter.analysis.positions import Sample, to_world
from khadbot.encounter.scene.grips import FRESH_MS
from khadbot.encounter.scene.models import SceneSource, Spot


def samples_at(
    src: SceneSource, moments: Collection[tuple[int, int]], max_age_ms: int = FRESH_MS
) -> dict[tuple[int, int], Sample]:
    """The latest sample of each ``(player, t_ms)`` at or before that moment, left out when older than ``max_age_ms``."""
    if not moments:
        return {}
    asked = pl.DataFrame(sorted(set(moments)), schema={"actor_id": pl.Int32(), "at_ms": pl.Int32()}, orient="row")
    samples = src.positions.lazy().filter(pl.col("actor_id").is_in(asked["actor_id"].unique().to_list()))
    found = (
        asked.lazy()
        .sort("at_ms")
        .join_asof(
            samples.sort("t_ms", maintain_order=True),
            left_on="at_ms",
            right_on="t_ms",
            by="actor_id",
            strategy="backward",
            tolerance=max_age_ms,
            coalesce=False,
            check_sortedness=False,
        )
        .select("actor_id", "at_ms", "t_ms", "x", "y", "map_id")
        .collect()
    )
    return {
        (actor, at): Sample(t_ms=t, actor_id=actor, instance=None, x=x, y=y, map_id=map_id, age_ms=at - t)
        for actor, at, t, x, y, map_id in found.iter_rows()
        if t is not None
    }


def spot(sample: Sample | None) -> Spot | None:
    """A sample as the scene sends it; None without one."""
    if sample is None or sample.map_id is None:
        return None
    x, y = to_world(sample.x, sample.y)
    return Spot(x=round(x, 1) + 0.0, y=round(y, 1) + 0.0, uimap_id=sample.map_id)


__all__ = ["samples_at", "spot"]
