"""
encounter/scene/talent_guess.py

Everything that works out a player's spec or talents from what the log shows them doing, for pulls stored without
talents. All of it is to be deleted once every pull has them: "Talent data for every pull, then delete the talent
guessing" in ``docs/follow-ups.md`` lists what goes. Add nothing here, and guess nothing elsewhere.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping

import polars as pl

from khadbot.encounter.annotate import type_is
from khadbot.encounter.scene.models import SceneSource


def specs_from_casts(src: SceneSource, players: Collection[int]) -> dict[int, frozenset[int]]:
    """
    The specs each player can have been, by actor ID, from the spells they cast that only some specs have. A player
    whose casts name none, or point at no single set of specs, is left out.
    """
    only = {spell: frozenset(group.spec_ids) for group in src.reach.spec_spells for spell in group.spell_ids}
    if not players or not only:
        return {}
    rows = src.events.filter(
        pl.col("ability_id").is_in(list(only))
        & pl.col("source_id").is_in(list(players))
        & type_is("cast")
        & (pl.col("data_type") == "Casts")
    )
    told: dict[int, list[frozenset[int]]] = defaultdict(list)
    for player, spell in rows.select("source_id", "ability_id").unique().iter_rows():
        told[player].append(only[spell])
    return {p: specs for p, sets in told.items() if (specs := frozenset.intersection(*sets))}


def sizes_that_fit(wrong: Mapping[float, int], margin: float) -> tuple[float, ...]:
    """The sizes of a ring that misjudge at most ``margin`` samples more than the best one does, largest first."""
    least = min(wrong.values())
    return tuple(sorted((r for r, n in wrong.items() if n - least <= margin), reverse=True))


__all__ = ["sizes_that_fit", "specs_from_casts"]
