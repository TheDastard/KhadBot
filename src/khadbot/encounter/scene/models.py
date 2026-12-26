"""
encounter/scene/models.py

What every section of a pull's scene shares: how a unit is named, how missing data is reported, and ``SceneSource``, the
stored rows and lookups a section is built from.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import polars as pl
from pydantic import BaseModel, ConfigDict, Field

from khadbot.encounter.analysis.units import number_npcs, numbered_npcs
from khadbot.encounter.config_files import (
    CooldownRegistry,
    EncounterFile,
    ReplayUtility,
    load_cooldowns,
    load_replay_utility,
)
from khadbot.encounter.models import Actor, Pull

# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class Unit(BaseModel):
    """An NPC or a player, by the same key as the positions route's ``actors``."""

    model_config = ConfigDict(frozen=True)

    actor_id: int = Field(description="WCL actor ID")
    instance: int | None = Field(description="Instance number of an NPC that shares its actor ID; null otherwise")


class Spot(BaseModel):
    """A place on a map, in world yards, as the positions route gives them."""

    model_config = ConfigDict(frozen=True)

    x: float
    y: float
    uimap_id: int


class UnplacedUnit(Unit):
    """An NPC that an event names and the log never places, so the positions route doesn't list it."""

    name: str
    game_id: int | None = Field(description="The NPC's game ID, the key of `GET /v1/art/npcs`")


class SceneGap(BaseModel):
    """A section whose rows the stored pull lacks. An empty section without a gap means there were none."""

    section: Literal["casts", "grips", "dispels", "utility", "control", "soaks", "merges", "vulnerable"] = Field(
        description="The section's field name"
    )
    reason: Literal["truncated"] = Field(
        description="`truncated`: loading stopped before the end of the log's rows, so later ones are missing"
    )
    partial: bool = Field(description="True when the section holds what was recorded; false when it holds nothing")


# ---------------------------------------------------------------------------
# What a section is built from
# ---------------------------------------------------------------------------


def _is_npc(actor: Actor) -> bool:
    """A boss or another NPC; not the Environment (actor -1), which WCL lists as one and names when there is no target."""
    return actor.kind in ("npc", "boss") and actor.actor_id >= 0


@dataclass(frozen=True)
class SceneSource:
    """A pull's stored rows and the lookups its sections share."""

    pull: Pull
    events: pl.DataFrame  # ``store.EVENT_SCHEMA``, instances as WCL logged them: name units with ``unit``
    actors: Mapping[int, Actor]
    abilities: Mapping[int, str]
    enc: EncounterFile | None  # the encounter file's entries for the pull's difficulty
    mechanic_of: Mapping[int, str]  # ability ID to the mechanic that lists it; empty without an encounter file
    truncated: frozenset[str]  # keys of the fetch specs whose rows were cut short
    placed: frozenset[tuple[int, int | None]]  # the NPC units the positions route has a track of
    positions: pl.DataFrame  # ``store.POSITION_SCHEMA``, rows on a map only, instances keyed as the positions route's
    cooldowns: tuple[CooldownRegistry, ...]  # the cooldown files the pull's records are built with
    replay_utility: ReplayUtility

    @classmethod
    def of(
        cls,
        pull: Pull,
        events: pl.DataFrame,
        positions: pl.DataFrame,
        actors: list[Actor],
        abilities: Mapping[int, str],
        enc: EncounterFile | None,
        truncated: list[str],
        cooldowns: Sequence[CooldownRegistry] | None = None,
        replay_utility: ReplayUtility | None = None,
    ) -> SceneSource:
        """
        ``enc`` is the pull's encounter file for its difficulty; ``positions`` is empty when none were stored.
        ``cooldowns`` and ``replay_utility`` are the shipped files unless given.
        """
        npcs = {a.actor_id for a in actors if _is_npc(a)}
        numbered = number_npcs(positions, numbered_npcs(positions, npcs), "actor_id", "instance")
        on_map = numbered.filter(pl.col("map_id").fill_null(0) > 0)
        live = on_map.filter(pl.col("actor_id").is_in(list(npcs)))
        if cooldowns is None:
            cooldowns = [load_cooldowns(c) for c in ("defensive", "offensive", "utility")]
        return cls(
            pull=pull,
            events=events,
            actors={a.actor_id: a for a in actors},
            abilities=abilities,
            enc=enc,
            mechanic_of={ability: m.id for m in (enc.mechanics if enc else []) for ability in m.ability_ids},
            truncated=frozenset(truncated),
            placed=frozenset(live.select("actor_id", "instance").unique().iter_rows()),
            positions=on_map,
            cooldowns=tuple(cooldowns),
            replay_utility=replay_utility or load_replay_utility(),
        )

    def is_npc(self, actor_id: int | None) -> bool:
        actor = self.actors.get(actor_id) if actor_id is not None else None
        return actor is not None and _is_npc(actor)

    def is_player(self, actor_id: int | None) -> bool:
        """Whether the actor is one of the pull's players."""
        return actor_id in self.pull.friendly_player_ids

    def unit(self, actor_id: int, instance: int | None) -> Unit:
        """
        The unit a row names, keyed as the positions route keys it: of a missing instance and 1, whichever has a track.
        A unit with no track keeps the instance the row gave.
        """
        if instance in (None, 1):
            for same in (instance, 1, None):
                if (actor_id, same) in self.placed:
                    return Unit(actor_id=actor_id, instance=same)
        return Unit(actor_id=actor_id, instance=instance)

    def player_behind(self, actor_id: int | None) -> int | None:
        """The pull's player an actor is, or whose pet it is; None for anyone else."""
        actor = self.actors.get(actor_id) if actor_id is not None else None
        if actor is not None and actor.kind == "pet":
            actor_id = actor.owner_id
        return actor_id if self.is_player(actor_id) else None

    def same_spell(self, a: int, b: int) -> bool:
        """
        Whether two ability IDs are one spell: the same ID, name or mechanic. A cast, its damage and its debuff each
        have an ID of their own.
        """
        if a == b:
            return True
        name, mechanic = self.abilities.get(a), self.mechanic_of.get(a)
        return (name is not None and name == self.abilities.get(b)) or (
            mechanic is not None and mechanic == self.mechanic_of.get(b)
        )

    def spell_ids(self, ability_ids: Collection[int]) -> set[int]:
        """Every ability ID that is ``same_spell`` as one of ``ability_ids``: what to filter the rows by."""
        names = {self.abilities.get(a) for a in ability_ids} - {None}
        mechanics = {self.mechanic_of.get(a) for a in ability_ids} - {None}
        named = (a for a, name in self.abilities.items() if name in names)
        listed = (a for a, mechanic in self.mechanic_of.items() if mechanic in mechanics)
        return {*ability_ids, *named, *listed}
