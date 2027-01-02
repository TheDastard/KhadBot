"""
encounter/scene/models.py

What every section of a pull's scene shares: how a unit and a place are named, how missing data is reported, and
``SceneSource``, the stored rows and lookups a section is built from.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence, Sized
from dataclasses import dataclass, field
from typing import Any, Literal, TypeVar

import polars as pl
from pydantic import BaseModel, ConfigDict, Field

from khadbot.encounter.analysis.positions import placed_samples
from khadbot.encounter.analysis.units import number_npcs, numbered_npcs
from khadbot.encounter.annotate.phases import boss_ids_of, detect_phases
from khadbot.encounter.config_files import (
    CooldownRegistry,
    EncounterFile,
    ReplayUtility,
    ReplayView,
    SpellReaches,
    load_cooldowns,
    load_replay_utility,
    load_spell_reach,
)
from khadbot.encounter.models import Actor, PhaseSpan, PlayerBuild, Pull, Ref, make_ref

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


# The sections that can report a gap, by field name.
SectionName = Literal[
    "casts",
    "aims",
    "grips",
    "dispels",
    "utility",
    "control",
    "enemy_control",
    "soaks",
    "merges",
    "vulnerable",
    "kicks",
    "drops",
    "holds",
    "shields",
    "lethal",
    "stack_bursts",
    "bursts",
    "placed",
]


class SceneGap(BaseModel):
    """A section whose rows the stored pull lacks. An empty section without a gap means there were none."""

    section: SectionName = Field(description="The section's field name")
    reason: Literal["truncated", "not_recorded"] = Field(
        description="`truncated`: loading stopped before the end of the log's rows, so later ones are missing. "
        "`not_recorded`: the pull was loaded without the rows the section is built from"
    )
    partial: bool = Field(description="True when the section holds what was recorded; false when it holds nothing")


# ---------------------------------------------------------------------------
# What a section is built from
# ---------------------------------------------------------------------------


_Built = TypeVar("_Built")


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
    positions: pl.DataFrame  # ``store.POSITION_SCHEMA``, ``placed_samples`` only, instances as the positions route's
    cooldowns: tuple[CooldownRegistry, ...]  # the cooldown files the pull's records are built with
    replay_utility: ReplayUtility
    reach: SpellReaches  # how far the replay's spells reach, and what changes that
    builds: Mapping[int, PlayerBuild]  # each player's talents and sets; empty for a pull loaded without them
    replay: ReplayView  # what the encounter file says the replay draws; empty without one
    kick_rules: Mapping[int, frozenset[str] | None]  # must-kick ability ID to its rule's phases; None: every phase
    phases: tuple[PhaseSpan, ...]  # only worked out when a must-kick rule is limited to phases
    fetched: frozenset[str]  # keys of the fetch specs the pull's manifest names; empty without a manifest
    # The tables beside the events, each None when the pull was stored without it: not recorded, as opposed to empty.
    facing: pl.DataFrame | None  # ``store.FACING_SCHEMA``
    control_auras: pl.DataFrame | None  # ``store.REPLAY_AURA_SCHEMA``: crowd control on enemies
    movement_auras: pl.DataFrame | None  # the same schema: movement buffs on players and pets
    _shared: dict[Callable[..., Any], Any] = field(default_factory=dict, init=False, repr=False, compare=False)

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
        *,
        replay: ReplayView | None = None,
        fetched: Collection[str] = (),
        facing: pl.DataFrame | None = None,
        control_auras: pl.DataFrame | None = None,
        movement_auras: pl.DataFrame | None = None,
        reach: SpellReaches | None = None,
        builds: Sequence[PlayerBuild] | None = None,
    ) -> SceneSource:
        """
        ``enc`` is the pull's encounter file for its difficulty; ``positions`` is empty when none were stored.
        ``cooldowns``, ``replay_utility`` and ``reach`` are the shipped files unless given; ``builds`` is what the store
        has of the players' talents.
        """
        npcs = {a.actor_id for a in actors if _is_npc(a)}
        numbered = number_npcs(positions, numbered_npcs(positions, npcs), "actor_id", "instance")
        on_map = placed_samples(numbered)
        live = on_map.filter(pl.col("actor_id").is_in(list(npcs)))
        kick_rules = {
            ability: frozenset(m.failure.phases) if m.failure.phases is not None else None
            for m in (enc.mechanics if enc else [])
            if m.failure is not None and m.failure.rule == "not_interrupted"
            for ability in m.ability_ids
        }
        phases: list[PhaseSpan] = []
        if enc is not None and any(limit is not None for limit in kick_rules.values()):
            game_ids = {a.actor_id: a.game_id for a in actors}
            phases = detect_phases(pull, events.sort("seq"), enc, boss_ids_of(actors), game_ids)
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
            reach=reach or load_spell_reach(),
            builds={b.actor_id: b for b in builds or ()},
            replay=replay or ReplayView(),
            kick_rules=kick_rules,
            phases=tuple(phases),
            fetched=frozenset(fetched),
            facing=facing,
            control_auras=control_auras,
            movement_auras=movement_auras,
        )

    def shared(self, build: Callable[[SceneSource], _Built]) -> _Built:
        """``build(self)``, worked out once and kept with the source: for rows that more than one section reads."""
        if build not in self._shared:
            self._shared[build] = build(self)
        return self._shared[build]

    def must_kick(self, ability_id: int, t_ms: int) -> bool:
        """Whether an ``not_interrupted`` rule says this cast has to be interrupted, at ``t_ms``."""
        if ability_id not in self.kick_rules:
            return False
        limit = self.kick_rules[ability_id]
        return limit is None or next((p.phase_id for p in reversed(self.phases) if p.start_ms <= t_ms), None) in limit

    def event_ref(self, seq: int) -> Ref:
        """Evidence ref of the pull's event row ``seq``."""
        return make_ref(self.pull.pull_key, "event", seq)

    def cut_short(self, section: SectionName, specs: Collection[str], rows: Sized) -> list[SceneGap]:
        """The section's gap when one of the fetch ``specs`` it reads was cut short; none otherwise."""
        if not self.truncated & set(specs):
            return []
        return [SceneGap(section=section, reason="truncated", partial=bool(len(rows)))]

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
