"""
encounter/config_files/__init__.py

Authored configuration for encounter review:

    config/registries/defensive_cooldowns.yaml                                → CooldownRegistry
    config/registries/friendly_damage.yaml                                    → FriendlyDamageRegistry
    config/registries/dispel_spells.yaml                                      → DispelSpells
    config/registries/replay_auras.yaml                                       → ReplayAuras
    config/registries/replay_utility.yaml                                     → ReplayUtility
    config/registries/cooldown_builds.yaml (generated from SimC)              → CooldownBuilds
    config/registries/spell_reach.yaml (generated from SimC)                  → SpellReaches
    config/encounters/<zone_id>-<zone_slug>/<encounter_id>-<encounter_slug>.yaml → EncounterFile

All are validated with Pydantic and fail fast with ``ConfigurationError``. Each has a
content hash (first 12 hex of SHA-256 over the canonical JSON dump) that keys derived data,
so editing a file invalidates annotations and digests built from it.

Every encounter-file entry (phase, mechanic, damage window, ignored ability) lists the
difficulties it applies to. Analysis works on one difficulty's view of the file
(``EncounterFile.for_difficulty``), and that view is what gets hashed, so editing the Mythic
entries does not invalidate Heroic annotations.

Loaders parse with libyaml's safe loader when it is installed, and memoize each validated file on its resolved
path, modification time and size. A load costs one ``stat``, and a file is reparsed only after it changed;
``clear_config_cache`` forgets everything. Files that fail to parse or validate are never cached.

Models are frozen, so what is derived from one model object (its content hash, an encounter file's view of one
difficulty) is memoized on that object and computed once per parsed file, or per registry a caller built.

Every loader and default path is here, not in a part, because tests replace them on the package, which a part's own
copy would not see. A new registry has its model in ``registries`` (or the part for its subject), its ``parse_*`` in
``checks``, any hash in ``hashes``, and its path and ``load_*`` here.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from pathlib import Path

import yaml

from khadbot.encounter.config_files.base import WCL_DIFFICULTY, Difficulty
from khadbot.encounter.config_files.checks import (
    check_cooldown_ids,
    fetch_filter_inputs,
    parse_cooldown_builds,
    parse_cooldown_specs,
    parse_cooldowns,
    parse_dispel_spells,
    parse_encounter,
    parse_friendly_damage,
    parse_replay_auras,
    parse_replay_utility,
    parse_seasons,
    parse_spell_reach,
)
from khadbot.encounter.config_files.cooldowns import (
    ENEMY_TARGETS,
    SHORT_COOLDOWN_S,
    CooldownBuild,
    CooldownBuilds,
    CooldownCategory,
    CooldownEntry,
    CooldownModifier,
    CooldownModifierKind,
    CooldownRegistry,
    CooldownSpecs,
    CooldownSpecsEntry,
    CooldownTarget,
    ReachModifier,
    ReachModifierKind,
    ReachProperty,
    SourcedModifier,
    SpellReach,
    SpellReaches,
    UtilityRole,
    reach_values,
)
from khadbot.encounter.config_files.encounter_file import (
    MECHANIC_DESCRIPTION_MAX_CHARS,
    MECHANIC_FIX_MAX_CHARS,
    BurnWindow,
    DamageWindow,
    EncounterFile,
    IgnoredAbility,
    Mechanic,
    Zone,
    encounter_relpath,
    slugify,
)
from khadbot.encounter.config_files.hashes import (
    cooldown_builds_hash,
    cooldowns_hash,
    encfile_hash,
    friendly_damage_hash,
    replay_hash,
    replay_utility_hash,
    spell_reach_hash,
)
from khadbot.encounter.config_files.memo import _cached_load, _derived, clear_config_cache
from khadbot.encounter.config_files.registries import (
    DispelSpell,
    DispelSpells,
    FriendlyDamageClass,
    FriendlyDamageEntry,
    FriendlyDamageOrigin,
    FriendlyDamageRegistry,
    RaidKind,
    Season,
    SeasonRaid,
    SeasonRegistry,
)
from khadbot.encounter.config_files.replay_fields import (
    REPLAY_LABEL_MAX_CHARS,
    MechanicReplay,
    NoFixedLength,
    ReplayAim,
    ReplayAimMark,
    ReplayBuffKind,
    ReplayCone,
    ReplayDebuff,
    ReplayEffect,
    ReplayEnemyBuff,
    ReplayFrontal,
    ReplayFrontalTarget,
    ReplayLimitOutcome,
    ReplayMerge,
    ReplayOutcome,
    ReplayRadius,
    ReplaySeconds,
    ReplaySoak,
    ReplayStackLimit,
    ReplayTankStacks,
    ReplayTurns,
    ReplayView,
    ReplayViewDebuff,
    ReplayViewEnemyBuff,
    ReplayViewFrontal,
    ReplayViewSoak,
    ReplayViewTankStacks,
    ReplayWas,
    ReplayWhen,
)
from khadbot.encounter.config_files.replay_lists import (
    ROOM_WIDE_YD,
    PlacedFind,
    PlacedSpellEntry,
    ReplayAnnounce,
    ReplayAuras,
    ReplayControl,
    ReplayControlEffect,
    ReplayControlSpell,
    ReplayGrip,
    ReplayGripMoves,
    ReplayMovementSpell,
    ReplayUtility,
)
from khadbot.encounter.config_files.replay_view import _replay_view, pull_day
from khadbot.encounter.config_files.rules import (
    REPEATABLE_TRIGGERS,
    Blame,
    BlameBy,
    FailureRule,
    HitRange,
    MechanicKind,
    Phase,
    PhaseTrigger,
    RuleName,
    TriggerName,
)
from khadbot.errors import ConfigurationError
from khadbot.yaml_loader import load_yaml

__all__ = [
    "DEFAULT_COOLDOWN_BUILDS_PATH",
    "DEFAULT_COOLDOWN_SPECS_PATH",
    "DEFAULT_DEFENSIVE_COOLDOWNS_PATH",
    "DEFAULT_DISPEL_SPELLS_PATH",
    "DEFAULT_ENCOUNTER_ROOT",
    "DEFAULT_FRIENDLY_DAMAGE_PATH",
    "DEFAULT_OFFENSIVE_COOLDOWNS_PATH",
    "DEFAULT_REPLAY_AURAS_PATH",
    "DEFAULT_REPLAY_UTILITY_PATH",
    "DEFAULT_SPELL_REACH_PATH",
    "DEFAULT_UTILITY_COOLDOWNS_PATH",
    "ENEMY_TARGETS",
    "MECHANIC_DESCRIPTION_MAX_CHARS",
    "MECHANIC_FIX_MAX_CHARS",
    "REPEATABLE_TRIGGERS",
    "REPLAY_LABEL_MAX_CHARS",
    "ROOM_WIDE_YD",
    "SEASONS_FILENAME",
    "SHORT_COOLDOWN_S",
    "WCL_DIFFICULTY",
    "Blame",
    "BlameBy",
    "BurnWindow",
    "CooldownBuild",
    "CooldownBuilds",
    "CooldownCategory",
    "CooldownEntry",
    "CooldownModifier",
    "CooldownModifierKind",
    "CooldownRegistry",
    "CooldownSpecs",
    "CooldownSpecsEntry",
    "CooldownTarget",
    "DamageWindow",
    "Difficulty",
    "DispelSpell",
    "DispelSpells",
    "EncounterFile",
    "FailureRule",
    "FriendlyDamageClass",
    "FriendlyDamageEntry",
    "FriendlyDamageOrigin",
    "FriendlyDamageRegistry",
    "HitRange",
    "IgnoredAbility",
    "Mechanic",
    "MechanicKind",
    "MechanicReplay",
    "NoFixedLength",
    "Phase",
    "PhaseTrigger",
    "PlacedFind",
    "PlacedSpellEntry",
    "RaidKind",
    "ReachModifier",
    "ReachModifierKind",
    "ReachProperty",
    "ReplayAim",
    "ReplayAimMark",
    "ReplayAnnounce",
    "ReplayAuras",
    "ReplayBuffKind",
    "ReplayCone",
    "ReplayControl",
    "ReplayControlEffect",
    "ReplayControlSpell",
    "ReplayDebuff",
    "ReplayEffect",
    "ReplayEnemyBuff",
    "ReplayFrontal",
    "ReplayFrontalTarget",
    "ReplayGrip",
    "ReplayGripMoves",
    "ReplayLimitOutcome",
    "ReplayMerge",
    "ReplayMovementSpell",
    "ReplayOutcome",
    "ReplayRadius",
    "ReplaySeconds",
    "ReplaySoak",
    "ReplayStackLimit",
    "ReplayTankStacks",
    "ReplayTurns",
    "ReplayUtility",
    "ReplayView",
    "ReplayViewDebuff",
    "ReplayViewEnemyBuff",
    "ReplayViewFrontal",
    "ReplayViewSoak",
    "ReplayViewTankStacks",
    "ReplayWas",
    "ReplayWhen",
    "RuleName",
    "Season",
    "SeasonRaid",
    "SeasonRegistry",
    "SourcedModifier",
    "SpellReach",
    "SpellReaches",
    "TriggerName",
    "UtilityRole",
    "Zone",
    "check_cooldown_ids",
    "clear_config_cache",
    "cooldown_builds_hash",
    "cooldowns_hash",
    "encfile_hash",
    "encounter_relpath",
    "fetch_filter_inputs",
    "friendly_damage_hash",
    "load_all_encounters",
    "load_cooldown_builds",
    "load_cooldown_specs",
    "load_cooldowns",
    "load_dispel_spells",
    "load_encounter",
    "load_encounter_file",
    "load_encounter_view",
    "load_friendly_damage",
    "load_replay_auras",
    "load_replay_utility",
    "load_replay_view",
    "load_seasons",
    "load_spell_reach",
    "parse_cooldown_builds",
    "parse_cooldown_specs",
    "parse_cooldowns",
    "parse_dispel_spells",
    "parse_encounter",
    "parse_friendly_damage",
    "parse_replay_auras",
    "parse_replay_utility",
    "parse_seasons",
    "parse_spell_reach",
    "pull_day",
    "reach_values",
    "replay_hash",
    "replay_utility_hash",
    "slugify",
    "spell_reach_hash",
]

_CONFIG_ROOT = Path(__file__).resolve().parents[4] / "config"
DEFAULT_DEFENSIVE_COOLDOWNS_PATH = _CONFIG_ROOT / "registries" / "defensive_cooldowns.yaml"
DEFAULT_OFFENSIVE_COOLDOWNS_PATH = _CONFIG_ROOT / "registries" / "offensive_cooldowns.yaml"
DEFAULT_UTILITY_COOLDOWNS_PATH = _CONFIG_ROOT / "registries" / "utility_cooldowns.yaml"
DEFAULT_COOLDOWN_BUILDS_PATH = _CONFIG_ROOT / "registries" / "cooldown_builds.yaml"
DEFAULT_COOLDOWN_SPECS_PATH = _CONFIG_ROOT / "registries" / "cooldown_specs.yaml"
DEFAULT_FRIENDLY_DAMAGE_PATH = _CONFIG_ROOT / "registries" / "friendly_damage.yaml"
DEFAULT_DISPEL_SPELLS_PATH = _CONFIG_ROOT / "registries" / "dispel_spells.yaml"
DEFAULT_REPLAY_AURAS_PATH = _CONFIG_ROOT / "registries" / "replay_auras.yaml"
DEFAULT_REPLAY_UTILITY_PATH = _CONFIG_ROOT / "registries" / "replay_utility.yaml"
DEFAULT_SPELL_REACH_PATH = _CONFIG_ROOT / "registries" / "spell_reach.yaml"
DEFAULT_ENCOUNTER_ROOT = _CONFIG_ROOT / "encounters"
SEASONS_FILENAME = "seasons.yaml"  # at the encounter root, beside the zone folders

_NO_REPLAY = ReplayView()


def load_replay_view(
    encounter_id: int, difficulty: int | None, root: Path | None = None, day: date | None = None
) -> ReplayView:
    """
    The replay's facts about the encounter on one difficulty, empty when no file covers it. Read them from here, not
    from a pull's records, which stay cached while these fields change. With a pull's ``day`` (``pull_day``) they are
    what the game did then; without one, what it does now.
    """
    view = load_encounter_view(encounter_id, difficulty, root)
    if view is None:
        return _NO_REPLAY
    changes = {w.before for m in view.mechanics if m.replay for d in m.replay.debuffs for w in d.was}
    ahead = min((c for c in changes if day is not None and day < c), default=None)  # one view between two changes
    return _derived(view, f"replay:{ahead}", lambda: _replay_view(view, day if ahead else None))


def _read_yaml(path: Path) -> object:
    try:
        return load_yaml(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ConfigurationError(f"YAML parse error in {path}:\n{e}") from e


def load_cooldowns(category: CooldownCategory, path: Path | None = None) -> CooldownRegistry:
    """One category's cooldown file: ``config/registries/<category>_cooldowns.yaml`` unless ``path`` is given."""
    defaults = {
        "defensive": DEFAULT_DEFENSIVE_COOLDOWNS_PATH,
        "offensive": DEFAULT_OFFENSIVE_COOLDOWNS_PATH,
        "utility": DEFAULT_UTILITY_COOLDOWNS_PATH,
    }
    path = Path(path) if path else defaults[category]
    return _cached_load(
        ("cooldowns", category, path.resolve()), path, lambda: parse_cooldowns(_read_yaml(path), category, str(path))
    )


def load_cooldown_builds(
    path: Path | None = None, registries: Sequence[CooldownRegistry] | None = None
) -> CooldownBuilds:
    """
    The cooldown-builds file (``config/registries/cooldown_builds.yaml`` unless ``path`` is given), checked against
    ``registries`` (the three default cooldown files unless given).
    """
    path = Path(path) if path else DEFAULT_COOLDOWN_BUILDS_PATH
    categories: tuple[CooldownCategory, ...] = ("defensive", "offensive", "utility")
    regs = list(registries) if registries is not None else [load_cooldowns(c) for c in categories]
    key = ("cooldown_builds", path.resolve(), tuple(cooldowns_hash(r) for r in regs))
    return _cached_load(key, path, lambda: parse_cooldown_builds(_read_yaml(path), regs, str(path)))


def load_cooldown_specs(path: Path | None = None, defensive: CooldownRegistry | None = None) -> CooldownSpecs:
    """The cooldown-specs file, checked against ``defensive`` (each the shipped file unless given)."""
    path = Path(path) if path else DEFAULT_COOLDOWN_SPECS_PATH
    registry = defensive or load_cooldowns("defensive")
    key = ("cooldown_specs", path.resolve(), cooldowns_hash(registry))
    return _cached_load(key, path, lambda: parse_cooldown_specs(_read_yaml(path), registry, str(path)))


def load_friendly_damage(path: Path | None = None) -> FriendlyDamageRegistry:
    path = Path(path) if path else DEFAULT_FRIENDLY_DAMAGE_PATH
    return _cached_load(("friendly", path.resolve()), path, lambda: parse_friendly_damage(_read_yaml(path), str(path)))


def load_replay_auras(path: Path | None = None) -> ReplayAuras:
    path = Path(path) if path else DEFAULT_REPLAY_AURAS_PATH
    return _cached_load(("replay_auras", path.resolve()), path, lambda: parse_replay_auras(_read_yaml(path), str(path)))


def load_dispel_spells(path: Path | None = None) -> DispelSpells:
    path = Path(path) if path else DEFAULT_DISPEL_SPELLS_PATH
    return _cached_load(("dispels", path.resolve()), path, lambda: parse_dispel_spells(_read_yaml(path), str(path)))


def load_replay_utility(path: Path | None = None) -> ReplayUtility:
    path = Path(path) if path else DEFAULT_REPLAY_UTILITY_PATH
    return _cached_load(
        ("replay_utility", path.resolve()), path, lambda: parse_replay_utility(_read_yaml(path), str(path))
    )


def load_spell_reach(path: Path | None = None, utility: ReplayUtility | None = None) -> SpellReaches:
    """The spell-reach file, checked against ``utility`` (each the shipped file unless given)."""
    path = Path(path) if path else DEFAULT_SPELL_REACH_PATH
    lists = utility or load_replay_utility()
    key = ("spell_reach", path.resolve(), replay_utility_hash(lists))
    return _cached_load(key, path, lambda: parse_spell_reach(_read_yaml(path), lists, str(path)))


def load_encounter_file(path: Path) -> EncounterFile:
    path = Path(path)
    return _cached_load(("encounter", path.resolve()), path, lambda: parse_encounter(_read_yaml(path), str(path)))


def _load_at(path: Path, root: Path) -> EncounterFile:
    """Load an encounter file and check that its path matches the zone and encounter it declares."""
    enc = load_encounter_file(path)
    expected = encounter_relpath(enc)
    if path.relative_to(root).as_posix() != expected:
        raise ConfigurationError(f"{path} declares {enc.name} ({enc.encounter_id}); it must live at {root / expected}")
    return enc


def load_encounter(encounter_id: int, root: Path | None = None) -> EncounterFile | None:
    """The whole authored file for ``encounter_id``, every difficulty; None when none is authored."""
    root = Path(root or DEFAULT_ENCOUNTER_ROOT)
    paths = sorted(root.glob(f"*/{encounter_id}-*.yaml"))
    if not paths:
        return None
    if len(paths) > 1:
        raise ConfigurationError(f"encounter {encounter_id} has several files: {', '.join(map(str, paths))}")
    return _load_at(paths[0], root)


def load_encounter_view(encounter_id: int, difficulty: int | None, root: Path | None = None) -> EncounterFile | None:
    """One difficulty's view of the encounter file; None when no file covers that encounter and difficulty."""
    enc = load_encounter(encounter_id, root)
    if enc is None:
        return None
    return _derived(enc, f"view:{difficulty!r}", lambda: enc.for_difficulty(difficulty))


def load_all_encounters(root: Path | None = None) -> dict[int, EncounterFile]:
    """Every encounter file under ``root``, all difficulties. Misplaced files and duplicate IDs raise."""
    root = Path(root or DEFAULT_ENCOUNTER_ROOT)
    if not root.is_dir():
        return {}
    found: dict[int, EncounterFile] = {}
    for path in sorted(root.rglob("*.yaml")):
        if path.parent == root and path.name == SEASONS_FILENAME:
            continue
        enc = _load_at(path, root)
        if enc.encounter_id in found:
            raise ConfigurationError(f"encounter {enc.encounter_id} has several files under {root}")
        found[enc.encounter_id] = enc
    return found


_NO_SEASONS = SeasonRegistry()  # one object, so a root without the file keeps the API's memo


def load_seasons(root: Path | None = None) -> SeasonRegistry:
    """The seasons registry at ``<root>/seasons.yaml``; an empty one when the root has none."""
    path = Path(root or DEFAULT_ENCOUNTER_ROOT) / SEASONS_FILENAME
    if not path.is_file():
        return _NO_SEASONS
    return _cached_load(("seasons", path.resolve()), path, lambda: parse_seasons(_read_yaml(path), str(path)))
