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
"""

from __future__ import annotations

import hashlib
import weakref
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import orjson
import yaml
from pydantic import BaseModel, ValidationError

from khadbot.encounter.config_files.base import WCL_DIFFICULTY, Difficulty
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


def replay_hash(view: ReplayView) -> str:
    """The content hash of what the replay reads from an encounter file, which ``encfile_hash`` doesn't cover."""
    return _content_hash(view)


# ---------------------------------------------------------------------------
# Loading and hashing
# ---------------------------------------------------------------------------


# Validated models by (kind, [category,] resolved path) -> ((st_mtime_ns, st_size), model). One entry per file.
# Plain dict operations only: a race between threads costs at most a duplicate parse.
_CONFIG_CACHE: dict[tuple[Any, ...], tuple[tuple[int, int], BaseModel]] = {}


# Values derived from a model object, by (id(model), what) -> (weak reference to the model, value). An entry goes
# when its model is collected; the reference check keeps a reused id from returning another model's value.
_DERIVED: dict[tuple[int, str], tuple[weakref.ref[BaseModel], Any]] = {}


def clear_config_cache() -> None:
    """
    Forget every cached config file.

    For tests and tools that rewrite a file faster than the file system's timestamp resolution.
    """
    _CONFIG_CACHE.clear()
    _DERIVED.clear()


def _derived[T](model: BaseModel, what: str, compute: Callable[[], T]) -> T:
    """``compute()`` for a frozen ``model``, computed once per model object. Races cost at most a duplicate."""
    key = (id(model), what)
    hit = _DERIVED.get(key)
    if hit is not None and hit[0]() is model:
        return hit[1]  # type: ignore[no-any-return]
    value = compute()

    def forget(_ref: weakref.ref[BaseModel]) -> None:
        _DERIVED.pop(key, None)

    _DERIVED[key] = (weakref.ref(model, forget), value)
    return value


def _cached_load[M: BaseModel](key: tuple[Any, ...], path: Path, build: Callable[[], M]) -> M:
    """The model for ``path``, from the cache while the file's modification time and size are unchanged."""
    stat = path.stat()  # FileNotFoundError for a missing file, as reading it would raise
    state = (stat.st_mtime_ns, stat.st_size)
    hit = _CONFIG_CACHE.get(key)
    if hit is not None and hit[0] == state:
        return hit[1]  # type: ignore[return-value]
    model = build()
    _CONFIG_CACHE[key] = (state, model)
    return model


def _read_yaml(path: Path) -> object:
    try:
        return load_yaml(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ConfigurationError(f"YAML parse error in {path}:\n{e}") from e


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


def parse_seasons(data: object, label: str = "seasons registry") -> SeasonRegistry:
    try:
        return SeasonRegistry.model_validate(data)
    except ValidationError as e:
        raise ConfigurationError(f"Schema validation failed for {label}:\n{e}") from e


def load_seasons(root: Path | None = None) -> SeasonRegistry:
    """The seasons registry at ``<root>/seasons.yaml``; an empty one when the root has none."""
    path = Path(root or DEFAULT_ENCOUNTER_ROOT) / SEASONS_FILENAME
    if not path.is_file():
        return _NO_SEASONS
    return _cached_load(("seasons", path.resolve()), path, lambda: parse_seasons(_read_yaml(path), str(path)))


def _content_hash(model: BaseModel, exclude: dict[str, Any] | None = None) -> str:
    """First 12 hex of SHA-256 over the canonical JSON dump, memoized per model object and ``exclude``."""

    def compute() -> str:
        data = model.model_dump(mode="json", by_alias=True, exclude=exclude)
        return hashlib.sha256(orjson.dumps(data, option=orjson.OPT_SORT_KEYS)).hexdigest()[:12]

    return _derived(model, f"hash:{exclude!r}", compute)


def encfile_hash(enc: EncounterFile | None) -> str:
    """
    The content hash of an encounter file or view. A mechanic's ``verified`` flag, ``fix`` line and ``replay`` block
    and a burn window's ``ends_with_adds`` and ``opens_with`` are left out: they are for readers and analysis never
    reads them, so changing any keeps annotations, digests and findings cached.
    """
    if enc is None:
        return "none"
    return _content_hash(
        enc,
        exclude={
            "mechanics": {"__all__": {"fix", "verified", "replay"}},
            "burn_windows": {"__all__": {"ends_with_adds", "opens_with"}},
        },
    )


def cooldowns_hash(registry: CooldownRegistry) -> str:
    return _content_hash(registry)


def friendly_damage_hash(registry: FriendlyDamageRegistry) -> str:
    return _content_hash(registry)


def replay_utility_hash(utility: ReplayUtility) -> str:
    """For the replay's ETag only; no records or findings key holds it."""
    return _content_hash(utility)


def spell_reach_hash(reaches: SpellReaches) -> str:
    """For the replay's ETag only; no records or findings key holds it."""
    return _content_hash(reaches)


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


def cooldown_builds_hash(builds: CooldownBuilds) -> str:
    return _content_hash(builds)
