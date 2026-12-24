"""
encounter/analysis/units.py

One key per NPC unit. WCL numbers instances only when several NPCs share an actor, and some rows of one NPC carry the
number while others don't. A null instance and 1 therefore name the same unit, and an NPC with a numbered position
sample has its unnumbered rows read as instance 1. Every route that names units keys them this way, so their
answers join on actor ID and instance.
"""

from __future__ import annotations

import polars as pl


def numbered_npcs(positions: pl.DataFrame, npcs: set[int]) -> list[int]:
    """The NPC actors with an instance number on at least one sample."""
    rows = positions.filter(pl.col("actor_id").is_in(list(npcs)) & pl.col("instance").is_not_null())
    return rows["actor_id"].unique().sort().to_list()


def number_npcs(rows: pl.DataFrame, numbered: list[int], actor: str, instance: str) -> pl.DataFrame:
    """``rows`` with a missing instance read as 1 for the ``numbered`` NPCs, so a unit's rows share one key."""
    missing = pl.col(actor).is_in(numbered) & pl.col(instance).is_null()
    return rows.with_columns(
        pl.when(missing).then(1).otherwise(pl.col(instance)).cast(rows.schema[instance]).alias(instance)
    )


def first_instance(instance: int | None) -> int:
    """WCL leaves out the instance of an NPC that has its actor to itself; null and 1 are the same unit."""
    return 1 if instance is None else instance
