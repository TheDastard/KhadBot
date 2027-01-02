"""
encounter/config_files/checks.py

Validation of parsed YAML into models, the checks across files, and the filters ingest takes from them.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import ValidationError

from khadbot.encounter.config_files.cooldowns import (
    CooldownBuilds,
    CooldownCategory,
    CooldownRegistry,
    CooldownSpecs,
    SpellReaches,
)
from khadbot.encounter.config_files.encounter_file import EncounterFile
from khadbot.encounter.config_files.registries import DispelSpells, FriendlyDamageRegistry, SeasonRegistry
from khadbot.encounter.config_files.replay_lists import ReplayAuras, ReplayUtility
from khadbot.errors import ConfigurationError


def parse_cooldowns(data: object, category: CooldownCategory, label: str | None = None) -> CooldownRegistry:
    """Validate one cooldown file; its ``category`` must be the one the caller asked for."""
    label = label or f"{category} cooldowns"
    try:
        registry = CooldownRegistry.model_validate(data)
    except ValidationError as e:
        raise ConfigurationError(f"Schema validation failed for {label}:\n{e}") from e
    if registry.category != category:
        raise ConfigurationError(f"{label} is a {registry.category} cooldown file, expected {category}")
    return registry


def parse_friendly_damage(data: object, label: str = "friendly-damage registry") -> FriendlyDamageRegistry:
    try:
        return FriendlyDamageRegistry.model_validate(data)
    except ValidationError as e:
        raise ConfigurationError(f"Schema validation failed for {label}:\n{e}") from e


def parse_dispel_spells(data: object, label: str = "dispel spell list") -> DispelSpells:
    try:
        return DispelSpells.model_validate(data)
    except ValidationError as e:
        raise ConfigurationError(f"Schema validation failed for {label}:\n{e}") from e


def parse_replay_auras(data: object, label: str = "replay aura list") -> ReplayAuras:
    try:
        return ReplayAuras.model_validate(data)
    except ValidationError as e:
        raise ConfigurationError(f"Schema validation failed for {label}:\n{e}") from e


def parse_replay_utility(data: object, label: str = "replay utility list") -> ReplayUtility:
    try:
        return ReplayUtility.model_validate(data)
    except ValidationError as e:
        raise ConfigurationError(f"Schema validation failed for {label}:\n{e}") from e


def parse_spell_reach(data: object, utility: ReplayUtility, label: str = "spell reach") -> SpellReaches:
    """
    Validate the spell-reach file. It must hold every placed spell of ``utility``, whose listed size and time must be
    the ones the game data gives before talents, where it states one.
    """
    try:
        reaches = SpellReaches.model_validate(data)
    except ValidationError as e:
        raise ConfigurationError(f"Schema validation failed for {label}:\n{e}") from e
    for entry in utility.placed:
        reach = reaches.get(entry.spell_id)
        if reach is None:
            raise ConfigurationError(f"{label}: placed spell {entry.spell_id} ({entry.name}) is missing; regenerate it")
        for what, listed, given in (
            ("radius", entry.radius_yd, reach.radius_yd),
            ("duration", entry.stands_s and entry.stands_s * 1000, reach.duration_ms),
        ):
            if listed is not None and given is not None and listed != given:
                raise ConfigurationError(
                    f"{label}: {entry.name} ({entry.spell_id}) lists {listed:g} as its {what}, the game data "
                    f"gives {given}"
                )
    return reaches


def parse_encounter(data: object, label: str = "encounter file") -> EncounterFile:
    try:
        return EncounterFile.model_validate(data)
    except ValidationError as e:
        raise ConfigurationError(f"Schema validation failed for {label}:\n{e}") from e


def check_cooldown_ids(*registries: CooldownRegistry) -> None:
    """
    Raise ``ConfigurationError`` when a spell, cast or aura ID appears in more than one cooldown file.

    A ``cd:`` ref and an aura interval each name one cooldown, and the Buffs filters of different files must not
    fetch the same aura twice, so every ID belongs to exactly one category.
    """
    owner: dict[int, str] = {}
    for registry in registries:
        for aura in sorted(registry.all_ids()):
            if aura in owner and owner[aura] != registry.category:
                raise ConfigurationError(
                    f"spell {aura} is in both the {owner[aura]} and the {registry.category} cooldowns"
                )
            owner[aura] = registry.category


def parse_cooldown_builds(
    data: object, registries: Sequence[CooldownRegistry], label: str = "cooldown builds"
) -> CooldownBuilds:
    """Validate the cooldown-builds file; every spell it names must be in the cooldown file of its category."""
    try:
        builds = CooldownBuilds.model_validate(data)
    except ValidationError as e:
        raise ConfigurationError(f"Schema validation failed for {label}:\n{e}") from e
    owner = {c.spell_id: r.category for r in registries for c in r.cooldowns}
    for entry in builds.spells:
        if entry.spell_id not in owner:
            raise ConfigurationError(f"{label}: spell {entry.spell_id} ({entry.name}) is in no cooldown file")
        if owner[entry.spell_id] != entry.category:
            raise ConfigurationError(
                f"{label}: spell {entry.spell_id} is {entry.category} here and in the {owner[entry.spell_id]} file"
            )
    return builds


def parse_cooldown_specs(data: object, defensive: CooldownRegistry, label: str = "cooldown specs") -> CooldownSpecs:
    """Validate the cooldown-specs file; it must hold exactly ``defensive``'s raid and external cooldowns."""
    try:
        specs = CooldownSpecs.model_validate(data)
    except ValidationError as e:
        raise ConfigurationError(f"Schema validation failed for {label}:\n{e}") from e
    listed = [s.spell_id for s in specs.spells]
    expected = {c.spell_id for c in defensive.cooldowns if c.target != "personal"}
    if len(listed) != len(set(listed)) or set(listed) != expected:
        off = sorted(set(listed) ^ expected) or sorted({s for s in listed if listed.count(s) > 1})
        raise ConfigurationError(
            f"{label}: must list each raid and external defensive once; check {off} and regenerate it"
        )
    return specs


def parse_seasons(data: object, label: str = "seasons registry") -> SeasonRegistry:
    try:
        return SeasonRegistry.model_validate(data)
    except ValidationError as e:
        raise ConfigurationError(f"Schema validation failed for {label}:\n{e}") from e


def fetch_filter_inputs(
    defensive: CooldownRegistry | None,
    offensive: CooldownRegistry | None,
    encounters: dict[int, EncounterFile],
    *,
    utility: CooldownRegistry | None = None,
    replay: ReplayAuras | None = None,
) -> dict[str, Any]:
    """
    The ``defensive_spell_ids`` / ``offensive_spell_ids`` / ``enemy_cast_ids`` arguments ``ingest_report``
    expects. Each cooldown file's IDs are one Buffs filter, so they include each entry's ``aura_spell_ids`` as
    well as its cast ID. Raises ``ConfigurationError`` when any two files share an ID.

    The utility file gets no filter: its casts come from the unfiltered friendly Casts request, and nothing reads
    its auras, so it is only checked against the other files. With ``replay``, the result also has the
    ``control_spell_ids`` and ``movement_spell_ids`` of the two replay-only requests.
    """
    check_cooldown_ids(*(r for r in (defensive, offensive, utility) if r is not None))
    inputs: dict[str, Any] = {
        "defensive_spell_ids": list(defensive.aura_ids()) if defensive is not None else None,
        "offensive_spell_ids": list(offensive.aura_ids()) if offensive is not None else None,
        "enemy_cast_ids": {eid: enc.ability_ids() for eid, enc in encounters.items()},
    }
    if replay is not None:
        inputs |= {"control_spell_ids": replay.control_ids(), "movement_spell_ids": replay.movement_ids()}
    return inputs
