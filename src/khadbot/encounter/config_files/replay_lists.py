"""
encounter/config_files/replay_lists.py

The replay's own spell lists: the auras fetched for it alone, and its utility spells.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from khadbot.encounter.config_files.base import _Strict


class ReplayControlSpell(_Strict):
    """A crowd-control debuff the replay draws on an enemy."""

    spell_id: int
    name: str


class ReplayMovementSpell(_Strict):
    """A movement spell that helps allies: the IDs its casts and its buffs are logged under."""

    name: str
    cast_ids: list[int] = Field(default_factory=list)
    aura_ids: list[int] = Field(default_factory=list)


class ReplayAuras(_Strict):
    """
    The auras ingest fetches for the replay alone: nothing else reads them, and no hash covers this file, so editing
    it makes no review stale and fetches nothing again for a pull already loaded.
    """

    control: list[ReplayControlSpell]
    movement: list[ReplayMovementSpell]

    @model_validator(mode="after")
    def _ids_listed_once(self) -> ReplayAuras:
        seen: set[int] = set()
        groups = [[c.spell_id] for c in self.control] + [sorted({*m.cast_ids, *m.aura_ids}) for m in self.movement]
        for ids in groups:
            for spell_id in ids:
                if spell_id in seen:
                    raise ValueError(f"spell {spell_id} is listed twice in the replay aura list")
                seen.add(spell_id)
        return self

    def control_ids(self) -> list[int]:
        return sorted(c.spell_id for c in self.control)

    def movement_ids(self) -> list[int]:
        return sorted({i for m in self.movement for i in (*m.cast_ids, *m.aura_ids)})


# ---------------------------------------------------------------------------
# Replay utility
# ---------------------------------------------------------------------------

# What a grip moves: the ally it names (`ally`), whatever it names to the caster (`unit`), or everything around the
# unit it names (`around_target`) or around the caster (`around_caster`).
ReplayGripMoves = Literal["ally", "unit", "around_target", "around_caster"]
# What crowd control does, in the utility cooldowns' words (``UtilityRole``).
ReplayControlEffect = Literal["stun", "incapacitate", "knockback", "grip", "root", "slow"]


class ReplayGrip(_Strict):
    """A player spell that moves a unit."""

    spell_id: int
    name: str
    moves: ReplayGripMoves
    verified: bool = False


class ReplayAnnounce(_Strict):
    """A raid or ally utility spell the cooldown files don't list: ``ally`` ones count only when cast on another."""

    spell_id: int
    name: str
    target: Literal["raid", "ally"]
    verified: bool = False


class ReplayControl(_Strict):
    """A crowd-control aura a player can put on another that the utility cooldowns don't list."""

    spell_id: int
    name: str
    effect: ReplayControlEffect
    verified: bool = False


# How the replay finds where a spell was put, which the log never states: ``fit`` a ring to who had its buff, ``caster``
# for one centred on its caster, ``cast_from`` when only the place it was cast from is known.
PlacedFind = Literal["fit", "caster", "cast_from"]

# A ring this wide covers most rooms, so drawing it says nothing: such a spell's radius is left out.
ROOM_WIDE_YD = 40


class PlacedSpellEntry(_Strict):
    """A spell an ally puts on the floor or casts around themselves, and how the replay finds its spot."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    spell_id: int
    name: str
    class_name: str = Field(alias="class")
    find: PlacedFind
    # The buffs a player has for standing in it, or gets from it.
    aura_ids: list[int] = Field(default_factory=list)
    # Its size and time before talents, the spell-reach file's where the game data states them. No size for one that is
    # only cast from a known place or covers most of a room; no time for a spell that is over at once.
    radius_yd: float | None = None
    stands_s: float | None = None
    # Casts of the same player that move it while it stands.
    moved_by: list[int] = Field(default_factory=list)
    source: str = Field(min_length=1)  # where the radius and the time come from
    verified: bool = False

    @model_validator(mode="after")
    def _fits_how_it_is_found(self) -> PlacedSpellEntry:
        if self.radius_yd is not None and not 0 < self.radius_yd < ROOM_WIDE_YD:
            raise ValueError(f"placed spell {self.spell_id}: a radius must be over 0 and under {ROOM_WIDE_YD} yd")
        if self.find == "fit" and not (self.aura_ids and self.radius_yd and self.stands_s):
            raise ValueError(f"placed spell {self.spell_id}: a fit needs aura_ids, radius_yd and stands_s")
        if self.stands_s is not None and self.stands_s <= 0:
            raise ValueError(f"placed spell {self.spell_id}: a time must be over 0 s")
        if self.find == "cast_from" and self.radius_yd:
            raise ValueError(f"placed spell {self.spell_id}: a radius without a spot can't be drawn; leave it out")
        if self.moved_by and not self.stands_s:
            raise ValueError(f"placed spell {self.spell_id}: moved_by needs stands_s")
        return self


class ReplayUtility(_Strict):
    """
    The replay's own spell lists, beside the cooldown files. The records, the digest and no review's key read them,
    so adding to them makes nothing stale.
    """

    grips: list[ReplayGrip] = Field(default_factory=list)
    announce: list[ReplayAnnounce] = Field(default_factory=list)
    control: list[ReplayControl] = Field(default_factory=list)
    placed: list[PlacedSpellEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_spell_ids(self) -> ReplayUtility:
        sections: list[tuple[str, Sequence[ReplayGrip | ReplayAnnounce | ReplayControl | PlacedSpellEntry]]] = [
            ("grips", self.grips),
            ("announce", self.announce),
            ("control", self.control),
            ("placed", self.placed),
        ]
        for section, entries in sections:
            seen: set[int] = set()
            for entry in entries:
                if entry.spell_id in seen:
                    raise ValueError(f"duplicate spell_id {entry.spell_id} in replay utility {section}")
                seen.add(entry.spell_id)
        auras = [aura for entry in self.placed for aura in entry.aura_ids]
        if len(auras) != len(set(auras)):
            raise ValueError("replay utility placed: a buff can be of one spell only")
        return self
