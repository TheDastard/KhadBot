"""
encounter/analysis/per_second.py

Raid damage taken and healing received per whole second of a pull, for the pull timeline's series row. Computed
at request time; never feeds the digest or the analyst.

Damage taken is every ``damage`` row on a friendly target (``amount`` plus ``absorbed``), less the abilities the
friendly-damage registry lists (Spirit Link's redistribution and the like are not damage the encounter dealt).
Healing is ``amount`` plus ``absorbed`` of ``heal`` rows on friendly targets (``amount`` already leaves overheal
out; ``absorbed`` there is healing eaten by a heal-absorb), plus the ``amount`` of ``absorbed`` rows, the damage a
shield soaked: damage taken counts that damage, so healing counts the shield that met it.
"""

from __future__ import annotations

from typing import NamedTuple

import polars as pl

from khadbot.encounter.annotate import Annotated, is_hit, type_is
from khadbot.encounter.config_files import FriendlyDamageRegistry


class PerSecond(NamedTuple):
    damage_taken: list[int]
    healing: list[int]


def _bucketed(rows: pl.DataFrame, value: pl.Expr, seconds: int) -> list[int]:
    """``value`` summed per whole second of ``t_ms`` (second ``i`` holds ``[i*1000, (i+1)*1000)``), clamped in."""
    out = [0] * seconds
    if rows.is_empty() or not seconds:
        return out
    sums = (
        rows.select((pl.col("t_ms") // 1000).clip(0, seconds - 1).alias("s"), value.alias("v"))
        .group_by("s")
        .agg(pl.col("v").sum())
    )
    for s, v in sums.rows():
        out[s] = int(v or 0)
    return out


def per_second(a: Annotated, friendly: FriendlyDamageRegistry) -> PerSecond:
    """
    One value per whole second of the pull (``ceil(duration_ms / 1000)``, at least one): damage players took and
    healing they received. Rows before 0 or past the last second count in the first or last second, so each list
    sums to the pull's total.
    """
    seconds = max(1, -(-a.pull.duration_ms // 1000))
    frame = a.frame
    listed = [e.ability_id for e in friendly.abilities]
    hits = frame.filter(is_hit() & ~pl.col("ability_id").is_in(listed).fill_null(False))
    taken = _bucketed(hits, pl.col("amount").fill_null(0) + pl.col("absorbed").fill_null(0), seconds)
    healed = frame.filter(type_is("heal", "absorbed") & pl.col("target_friendly").fill_null(False))
    value = pl.col("amount").fill_null(0) + pl.when(type_is("heal")).then(pl.col("absorbed").fill_null(0)).otherwise(0)
    return PerSecond(taken, _bucketed(healed, value, seconds))
