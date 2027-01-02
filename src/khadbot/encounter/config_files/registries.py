"""
encounter/config_files/registries.py

The friendly-damage, dispel-spell and seasons registries.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from khadbot.encounter.config_files.base import _Strict

# ---------------------------------------------------------------------------
# Friendly-damage registry
# ---------------------------------------------------------------------------

FriendlyDamageClass = Literal["redistribution", "delayed_boss", "self_inflicted", "involuntary"]
# Where the ability comes from: a class spell or talent, an expansion-wide borrowed power, or an item (trinkets,
# embellishments), which players may keep using past the season that added it.
FriendlyDamageOrigin = Literal["class", "borrowed_power", "item"]


class FriendlyDamageEntry(_Strict):
    """
    An ability whose damage lands on players: shared out (``redistribution``), boss damage taken late
    (``delayed_boss``), a cost the player chose to pay (``self_inflicted``), or self-damage the player can't
    control, such as a trinket proc (``involuntary``). Matched by ability ID whatever the
    damage row's source, since some are recorded with the Environment as source.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    ability_id: int
    name: str
    class_name: FriendlyDamageClass = Field(alias="class")
    origin: FriendlyDamageOrigin | None = None  # None when the records don't show where it comes from
    verified: bool = False


class FriendlyDamageRegistry(_Strict):
    abilities: list[FriendlyDamageEntry]

    @model_validator(mode="after")
    def _unique_ability_ids(self) -> FriendlyDamageRegistry:
        seen: set[int] = set()
        for entry in self.abilities:
            if entry.ability_id in seen:
                raise ValueError(f"duplicate ability_id {entry.ability_id} in friendly-damage registry")
            seen.add(entry.ability_id)
        return self

    def get(self, ability_id: int) -> FriendlyDamageEntry | None:
        return next((e for e in self.abilities if e.ability_id == ability_id), None)

    def ability_ids(self, classes: Sequence[FriendlyDamageClass] | None = None) -> list[int]:
        return [e.ability_id for e in self.abilities if classes is None or e.class_name in classes]


# ---------------------------------------------------------------------------
# Dispel spells
# ---------------------------------------------------------------------------


class DispelSpell(_Strict):
    """A spell a log names as a dispel (a Dispels row's ability), so the dashboard can draw its icon."""

    spell_id: int
    name: str
    verified: bool = False


class DispelSpells(_Strict):
    spells: list[DispelSpell]

    @model_validator(mode="after")
    def _unique_spell_ids(self) -> DispelSpells:
        seen: set[int] = set()
        for entry in self.spells:
            if entry.spell_id in seen:
                raise ValueError(f"duplicate spell_id {entry.spell_id} in dispel spell list")
            seen.add(entry.spell_id)
        return self

    def spell_ids(self) -> list[int]:
        return [e.spell_id for e in self.spells]


# ---------------------------------------------------------------------------
# Seasons
# ---------------------------------------------------------------------------

RaidKind = Literal["raid", "lair"]


class SeasonRaid(_Strict):
    """One raid as the game lists it: its name, whether it is the season's lair, and its bosses in journal order."""

    name: str = Field(min_length=1)
    kind: RaidKind = "raid"
    encounters: list[int] = Field(min_length=1)


class Season(_Strict):
    """
    One season of an expansion ("Midnight", "Season 2"): the WCL zone its bosses are filed under and the raids the game
    splits them into, in order.
    """

    expansion: str = Field(min_length=1)
    name: str = Field(min_length=1)
    zone_id: int
    raids: list[SeasonRaid] = Field(min_length=1)


class SeasonRegistry(_Strict):
    """
    ``config/encounters/seasons.yaml``: every season in display order. A season (expansion and name), a zone and a boss
    appear once at most.
    """

    seasons: list[Season] = []

    @model_validator(mode="after")
    def _unique(self) -> SeasonRegistry:
        for label, values in (
            ("season", [f"{s.expansion}: {s.name}" for s in self.seasons]),
            ("zone_id", [str(s.zone_id) for s in self.seasons]),
            ("encounter", [str(e) for s in self.seasons for r in s.raids for e in r.encounters]),
        ):
            repeated = sorted({v for v in values if values.count(v) > 1})
            if repeated:
                raise ValueError(f"{label} listed more than once: {', '.join(repeated)}")
        return self
