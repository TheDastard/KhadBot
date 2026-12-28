"""
encounter/scene/ring_fit.py

Where a ring of known size stood, from players known to be inside and outside it. The log never states where a totem or
a zone was put, but its buff says who stood in it.

A candidate centre's misfit is the share of samples on the wrong side of the ring. The best centre has the least; how
far another centre can be and fit almost as well says how much the samples settle. Both matter: a raid that never left
the ring fits perfectly almost anywhere.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import NamedTuple

import polars as pl

MIN_INSIDE = 8  # fewer samples inside than this place nothing
TOLERANCE = 0.01  # misfits closer than this can't be told apart: a sample or two either way

COARSE_YD = 1.0
FINE_YD = 0.5
SAME_YD = 0.1  # places are rounded to this
FEW_CENTRES = 9  # with more coarse centres than this as good as the best, a finer grid settles nothing

SAMPLE_SCHEMA: dict[str, pl.DataType] = {
    "spot": pl.Int64(),  # which ring the sample is for
    "x": pl.Float64(),
    "y": pl.Float64(),
    "inside": pl.Boolean(),
}


@dataclass(frozen=True)
class RingAsk:
    """A ring to place."""

    spot: int
    radius: float


@dataclass(frozen=True)
class RingFit:
    x: float
    y: float
    radius: float
    misfit: float  # share of samples on the wrong side, 0 to 1
    spread: float  # how far from (x, y) a centre can be and still fit within TOLERANCE


class _Centre(NamedTuple):
    wrong: int
    x: float
    y: float


_Centres = dict[int, list[_Centre]]  # by spot


# ---------------------------------------------------------------------------
# Counting the samples on the wrong side
# ---------------------------------------------------------------------------


def _grid(step: float, reach: float) -> list[tuple[float, float]]:
    n = round(reach / step)
    return [
        (i * step, j * step)
        for i in range(-n, n + 1)
        for j in range(-n, n + 1)
        if (i * step) ** 2 + (j * step) ** 2 <= reach**2
    ]


def _count(samples: pl.DataFrame, centres: list[tuple[int, float, float]], radius: Mapping[int, float]) -> _Centres:
    """
    For each (spot, x, y) centre, how many of the spot's samples (``n`` a row) are on the wrong side of its ring: all of
    those inside, less the ones the ring holds, and the ones outside that it holds.
    """
    table = pl.DataFrame(
        [(spot, x, y, radius[spot] ** 2) for spot, x, y in centres],
        schema={"spot": pl.Int64, "cx": pl.Float32, "cy": pl.Float32, "within": pl.Float32},
        orient="row",
    ).with_row_index("centre")
    weighed = samples.with_columns(n=pl.when("inside").then(-pl.col("n")).otherwise("n"))
    dx, dy = pl.col("x") - pl.col("cx"), pl.col("y") - pl.col("cy")
    held = (
        weighed.lazy()
        .join(table.lazy(), on="spot")
        .select("centre", "n", "within", apart=dx * dx + dy * dy)
        .filter(pl.col("apart") <= pl.col("within"))
        .group_by("centre")
        .agg(pl.col("n").sum())
        .collect()
    )
    changes = dict(held.iter_rows())
    inside = dict(samples.filter("inside").group_by("spot").agg(pl.col("n").sum()).iter_rows())
    out: _Centres = defaultdict(list)
    for centre, (spot, x, y) in enumerate(centres):
        out[spot].append(_Centre(inside[spot] + changes.get(centre, 0), x, y))
    return out


def _coarse(samples: pl.DataFrame, reach: Mapping[int, float]) -> list[tuple[int, float, float]]:
    """
    The coarse grid's centres for each spot. The origin is the middle of the players inside, so a centre is within a
    radius of it. One farther than that from the outermost tenth of them on any side misjudges at least those.
    """
    tenth = [pl.col(axis).filter("inside").quantile(q).alias(f"{axis}{q}") for axis in ("x", "y") for q in (0.1, 0.9)]
    grids = {r: _grid(COARSE_YD, r) for r in set(reach.values())}
    return [
        (spot, x, y)
        for spot, x_low, x_high, y_low, y_high in samples.group_by("spot").agg(tenth).sort("spot").iter_rows()
        for r in [reach[spot]]
        for x, y in grids[r]
        if (x_high - r <= x <= x_low + r and y_high - r <= y <= y_low + r)
        or (x, y) == (0, 0)  # players spread wider than the ring leave no centre, and still need a misfit
    ]


def _search(samples: pl.DataFrame, asks: Sequence[RingAsk]) -> _Centres:
    """Candidate centres per spot, relative to the spot's origin: a coarse grid, and a fine one around its best where few
    centres are as good."""
    radius = {ask.spot: ask.radius for ask in asks}
    # A player outside and farther than this is outside every candidate ring.
    far = 2 * pl.col("spot").replace_strict(radius, return_dtype=pl.Float64) + 1
    near = samples.filter(pl.col("inside") | (pl.col("x") ** 2 + pl.col("y") ** 2 <= far**2))
    # Players often stand still: counting a place once, with its number of samples, leaves under half as many.
    counted = near.group_by("spot", "inside", "x", "y").agg(pl.len().cast(pl.Int32).alias("n"))
    out = _count(counted, _coarse(near, radius), radius)
    around = _grid(FINE_YD, COARSE_YD * 0.75)
    seeds = set()
    for spot in radius:
        found = out[spot] = sorted(out[spot])
        if sum(c.wrong == found[0].wrong for c in found) <= FEW_CENTRES:
            seeds |= {(spot, c.x + dx, c.y + dy) for c in found[:FEW_CENTRES] for dx, dy in around}
    if seeds:
        for spot, centres in _count(counted, sorted(seeds), radius).items():
            out[spot] = out[spot] + centres
    return out


# ---------------------------------------------------------------------------
# The fit
# ---------------------------------------------------------------------------


def fit_rings(samples: pl.DataFrame, asks: Sequence[RingAsk]) -> dict[int, RingFit]:
    """
    The ring each ask's samples (``SAMPLE_SCHEMA``, in yards) describe, by ``spot``. A spot with fewer than
    ``MIN_INSIDE`` samples inside has none.
    """
    origins = {
        spot: (x, y, n)
        for spot, x, y, n, inside in samples.group_by("spot")
        .agg(
            pl.col("x").filter("inside").median().alias("ox"),
            pl.col("y").filter("inside").median().alias("oy"),
            pl.len().alias("n"),
            pl.col("inside").sum(),
        )
        .iter_rows()
        if inside >= MIN_INSIDE
    }
    asks = [a for a in asks if a.spot in origins]
    if not asks:
        return {}
    shift = pl.DataFrame(
        [(s, x, y) for s, (x, y, _) in origins.items()],
        schema={"spot": pl.Int64, "ox": pl.Float64, "oy": pl.Float64},
        orient="row",
    )
    local = samples.join(shift, on="spot").select(
        "spot",
        "inside",
        # Relative to the origin, single precision holds a place to far under an inch, and counts in half the memory.
        x=((pl.col("x") - pl.col("ox")) / SAME_YD).round().cast(pl.Float32) * SAME_YD,
        y=((pl.col("y") - pl.col("oy")) / SAME_YD).round().cast(pl.Float32) * SAME_YD,
    )
    centres = _search(local, asks)

    out: dict[int, RingFit] = {}
    for ask in asks:
        ox, oy, n = origins[ask.spot]
        found = centres[ask.spot]
        least = min(found).wrong
        best = [c for c in found if c.wrong == least]
        mx, my = sum(c.x for c in best) / len(best), sum(c.y for c in best) / len(best)
        x, y = min(((c.x - mx) ** 2 + (c.y - my) ** 2, c.x, c.y) for c in best)[1:]
        almost = [c for c in found if c.wrong - least <= TOLERANCE * n]
        out[ask.spot] = RingFit(
            x=ox + x,
            y=oy + y,
            radius=ask.radius,
            misfit=least / n,
            spread=max(((c.x - x) ** 2 + (c.y - y) ** 2) ** 0.5 for c in almost),
        )
    return out


__all__ = ["MIN_INSIDE", "SAMPLE_SCHEMA", "TOLERANCE", "RingAsk", "RingFit", "fit_rings"]
