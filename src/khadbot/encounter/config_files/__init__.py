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
import itertools
import math
import weakref
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from typing import Any, Literal, Self

import orjson
import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    ValidationError,
    model_serializer,
    model_validator,
)

from khadbot.encounter.config_files.base import WCL_DIFFICULTY, Difficulty, _Strict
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


# ---------------------------------------------------------------------------
# Cooldown registries
# ---------------------------------------------------------------------------

# Which registry file a cooldown lives in. Defensive cooldowns keep players alive: damage reduction, absorbs,
# immunities and healing cooldowns. Offensive cooldowns raise damage done: haste, damage or stat buffs. Utility
# cooldowns help allies move, cast or come back, or control enemies.
CooldownCategory = Literal["defensive", "offensive", "utility"]
# Who a cooldown's effect lands on: only the caster, one chosen ally, or an area or the whole raid; for utility
# cooldowns also one enemy or the enemies in an area.
CooldownTarget = Literal["raid", "external", "personal", "enemy", "enemies"]
ENEMY_TARGETS: frozenset[str] = frozenset({"enemy", "enemies"})
# A cooldown under this many seconds is short: ready most of the time, so being ready says little.
SHORT_COOLDOWN_S = 60.0
# What a utility cooldown does: on allies, speed (movement), mana, a battle resurrection, root and snare immunity
# (freedom) or moving an ally (reposition); on enemies, a stun, an incapacitate, a knockback, a grip, a root or a
# slow.
UtilityRole = Literal[
    "resurrect",
    "mana",
    "freedom",
    "reposition",
    "movement",
    "stun",
    "incapacitate",
    "knockback",
    "grip",
    "root",
    "slow",
]


class CooldownEntry(_Strict):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    spell_id: int
    name: str
    class_name: str = Field(alias="class")
    target: CooldownTarget
    cooldown_s: float | None = None
    duration_s: float | None = None
    verified: bool = False
    # Spells the logs show the cast under when they differ from the player spell ``spell_id`` (Havoc's
    # Metamorphosis is the player spell 191427 and is logged as cast 200166). Cast rows under these IDs count as
    # this entry's uses, under ``spell_id``; without them the cast is ``spell_id`` itself.
    cast_spell_ids: list[int] = Field(default_factory=list)
    # Spells the cooldown's aura is applied under when they differ from the cast (Rallying Cry casts 97462 and
    # buffs players with 97463). Buffs rows under these IDs count as this entry's aura.
    aura_spell_ids: list[int] = Field(default_factory=list)
    # What a utility cooldown does; only utility entries have one.
    role: UtilityRole | None = None

    @property
    def logged_cast_ids(self) -> list[int]:
        """The IDs the logs show this cooldown's casts under: ``cast_spell_ids``, else ``spell_id``."""
        return self.cast_spell_ids or [self.spell_id]

    @property
    def short(self) -> bool:
        """Whether the base cooldown is under ``SHORT_COOLDOWN_S``; an unknown cooldown is not short."""
        return self.cooldown_s is not None and self.cooldown_s < SHORT_COOLDOWN_S

    @model_serializer(mode="wrap")
    def _drop_unset_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # Leaving an unset role or empty cast IDs out keeps the files' content hashes what they were before those
        # fields existed, so only an entry that sets one changes its file's hash.
        data: dict[str, Any] = handler(self)
        if data.get("role") is None:
            data.pop("role", None)
        if not data.get("cast_spell_ids"):
            data.pop("cast_spell_ids", None)
        return data


class CooldownRegistry(_Strict):
    """One category's cooldown file. Every category shares this schema; the file names its own ``category``."""

    category: CooldownCategory
    cooldowns: list[CooldownEntry]

    @model_validator(mode="after")
    def _roles_and_targets_fit_the_category(self) -> CooldownRegistry:
        for entry in self.cooldowns:
            if self.category == "utility" and entry.role is None:
                raise ValueError(f"utility cooldown {entry.spell_id} has no role")
            if self.category != "utility" and entry.role is not None:
                raise ValueError(f"{self.category} cooldown {entry.spell_id} has a role; only utility ones do")
            if self.category != "utility" and entry.target in ENEMY_TARGETS:
                raise ValueError(f"{self.category} cooldown {entry.spell_id} targets enemies; only utility ones can")
        return self

    @model_validator(mode="after")
    def _unique_spell_ids(self) -> CooldownRegistry:
        seen: set[int] = set()
        for entry in self.cooldowns:
            if entry.spell_id in seen:
                raise ValueError(f"duplicate spell_id {entry.spell_id} in {self.category} cooldowns")
            seen.add(entry.spell_id)
        # A cast or aura ID must name one entry, so a cast or an aura interval maps back to a single cooldown.
        owner = {entry.spell_id: entry.spell_id for entry in self.cooldowns}
        for entry in self.cooldowns:
            for field, ids in (("cast_spell_id", entry.cast_spell_ids), ("aura_spell_id", entry.aura_spell_ids)):
                for spell in ids:
                    if spell in owner:
                        raise ValueError(
                            f"{field} {spell} of cooldown {entry.spell_id} is already used by cooldown {owner[spell]}"
                        )
                    owner[spell] = entry.spell_id
        return self

    def get(self, spell_id: int) -> CooldownEntry | None:
        return next((c for c in self.cooldowns if c.spell_id == spell_id), None)

    def spell_ids(self, targets: Sequence[CooldownTarget] | None = None) -> list[int]:
        """Spell IDs of the entries with these ``targets`` (all entries when None)."""
        return [c.spell_id for c in self.cooldowns if targets is None or c.target in targets]

    def short_ids(self) -> set[int]:
        """Spell IDs of the entries with a short cooldown (``CooldownEntry.short``)."""
        return {c.spell_id for c in self.cooldowns if c.short}

    def cast_ids(self) -> dict[int, CooldownEntry]:
        """Every ID a cast row of these entries is logged under (``logged_cast_ids``) -> its entry."""
        return {cast: c for c in self.cooldowns for cast in c.logged_cast_ids}

    def aura_ids(self, targets: Sequence[CooldownTarget] | None = None) -> dict[int, int]:
        """
        Every spell ID a Buffs row of these entries can carry -> its entry's spell_id: the logged cast IDs
        (``logged_cast_ids``) and ``aura_spell_ids``. These are also the file's Buffs filter, so an entry with
        ``cast_spell_ids`` filters on those, not on a player spell the logs never show.
        """
        return {
            aura: c.spell_id
            for c in self.cooldowns
            if targets is None or c.target in targets
            for aura in (*c.logged_cast_ids, *c.aura_spell_ids)
        }

    def aura_durations_ms(self, targets: Sequence[CooldownTarget] | None = None) -> dict[int, int]:
        """
        Every ID ``aura_ids`` returns -> its entry's ``duration_s`` in milliseconds, for entries with a duration:
        how long one application or refresh of the aura lasts when the log never records its end.
        """
        return {
            aura: round(c.duration_s * 1000)
            for c in self.cooldowns
            if c.duration_s is not None and (targets is None or c.target in targets)
            for aura in (*c.logged_cast_ids, *c.aura_spell_ids)
        }

    def all_ids(self) -> set[int]:
        """Every ID the file names: each entry's spell_id, cast IDs and aura IDs."""
        return {i for c in self.cooldowns for i in (c.spell_id, *c.cast_spell_ids, *c.aura_spell_ids)}


# ---------------------------------------------------------------------------
# Cooldown builds
# ---------------------------------------------------------------------------

# What a modifier changes: the cooldown by milliseconds or percent, the charges, the charge cooldown by milliseconds
# or percent (static, exact values); ``hasted`` makes the cooldown scale with haste; ``other`` is an effect the data
# can't value (scripted, dummy, trigger, reset).
CooldownModifierKind = Literal[
    "cooldown_flat_ms",
    "cooldown_pct",
    "charges",
    "charge_cooldown_flat_ms",
    "charge_cooldown_pct",
    "hasted",
    "other",
]
_EXACT_KINDS: frozenset[str] = frozenset(
    {"cooldown_flat_ms", "cooldown_pct", "charges", "charge_cooldown_flat_ms", "charge_cooldown_pct"}
)


class SourcedModifier(_Strict):
    """An effect of a talent, set bonus or class or spec spell on another spell, and who has it."""

    spell_id: int
    name: str
    source: Literal["talent", "set", "baseline"]
    node_entry: int | None = None  # talent
    ranks: int | None = None  # talent with more than one rank
    set_id: int | None = None  # set
    pieces: int | None = None  # set
    spec_ids: list[int] = Field(default_factory=list)  # empty: every spec of the class
    via: Literal["family", "label", "category", "description"]
    value: float | None = None
    proc: bool
    # The spell owning the effect when the source triggers it, rather than the source itself.
    effect_spell_id: int | None = None

    @model_validator(mode="after")
    def _source_fields_fit(self) -> Self:
        talent, bonus = self.node_entry is not None, self.set_id is not None and self.pieces is not None
        if (self.source == "talent") != talent or (self.source == "set") != bonus:
            raise ValueError(f"modifier {self.spell_id}: a talent names node_entry, a set set_id and pieces")
        return self


class CooldownModifier(SourcedModifier):
    """One effect that touches a cooldown (docs/encounter/cooldown-registries.md)."""

    kind: CooldownModifierKind

    @model_validator(mode="after")
    def _value_fits(self) -> CooldownModifier:
        if self.kind in _EXACT_KINDS and self.value is None:
            raise ValueError(f"modifier {self.spell_id}: {self.kind} needs a value")
        if self.kind not in _EXACT_KINDS and not self.proc:
            raise ValueError(f"modifier {self.spell_id}: a {self.kind} modifier is always a proc")
        return self


class CooldownBuild(_Strict):
    """One cooldown's base values, who has it, and what changes it."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    spell_id: int
    name: str
    category: CooldownCategory
    class_name: str = Field(alias="class")
    # The spell's cooldown, its charge cooldown (0 without a charge category) and its charges, before modifiers;
    # None when the spell is missing from the game data. ``cooldown_*`` modifiers change the first, ``charge_*``
    # ones the other two.
    cooldown_ms: int | None
    charge_cooldown_ms: int | None
    charges: int | None
    # Whether a class or spec spell makes the cooldown scale with haste; None when the data can't tell.
    hasted: bool | None
    # Talent node entries (CombatantInfo talentTree IDs) whose talent teaches the spell.
    talents: list[int] = Field(default_factory=list)
    # Talent node entries whose talent replaces the spell with another.
    replaced_by: list[int] = Field(default_factory=list)
    # Specs that have the spell without a talent; empty for every spec of the class, None for none.
    baseline_spec_ids: list[int] | None = None
    modifiers: list[CooldownModifier] = Field(default_factory=list)

    @property
    def base_recovery_ms(self) -> int | None:
        """Time to get one use back before modifiers: the charge cooldown for several charges, else the longer one."""
        if self.cooldown_ms is None or self.charge_cooldown_ms is None:
            return None
        if (self.charges or 1) > 1 and self.charge_cooldown_ms:
            return self.charge_cooldown_ms
        return max(self.cooldown_ms, self.charge_cooldown_ms)


class CooldownBuilds(_Strict):
    """``config/registries/cooldown_builds.yaml``, generated from SimC by ``scripts/data/build_cooldown_builds.py``."""

    simc_commit: str
    wow_build: str
    spells: list[CooldownBuild]

    @model_validator(mode="after")
    def _unique_spell_ids(self) -> CooldownBuilds:
        seen: set[int] = set()
        for entry in self.spells:
            if entry.spell_id in seen:
                raise ValueError(f"duplicate spell_id {entry.spell_id} in cooldown builds")
            seen.add(entry.spell_id)
        return self

    def get(self, spell_id: int) -> CooldownBuild | None:
        return next((s for s in self.spells if s.spell_id == spell_id), None)


# ---------------------------------------------------------------------------
# Spell reach
# ---------------------------------------------------------------------------

ReachProperty = Literal["radius", "range", "duration"]
# How a modifier changes a radius or range in yards or a duration in milliseconds; ``other`` can't be valued.
ReachModifierKind = Literal[
    "radius_flat_yd",
    "radius_pct",
    "radius_other",
    "range_flat_yd",
    "range_pct",
    "range_other",
    "duration_flat_ms",
    "duration_pct",
    "duration_other",
]


class ReachModifier(SourcedModifier):
    """One effect that changes a spell's radius, range or duration. ``proc``: its value can't be applied exactly."""

    kind: ReachModifierKind

    @model_validator(mode="after")
    def _value_fits(self) -> ReachModifier:
        if self.kind.endswith("_other") != (self.value is None) or (self.value is None and not self.proc):
            raise ValueError(f"modifier {self.spell_id}: {self.kind} and its value and proc do not fit")
        return self

    def of(self, what: ReachProperty) -> bool:
        return self.kind.startswith(what)


class SpellReach(_Strict):
    """How far one spell reaches and how long it lasts, before modifiers, and what changes that."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    spell_id: int
    name: str
    class_name: str = Field(alias="class")
    # How far it can be cast; None on or around the caster, or when the spell is missing from the game data.
    range_yd: float | None
    # None for a spell over at once, or missing from the data.
    duration_ms: int | None
    # The radius of what it leaves or does, and the spell that states it; None when the data states none.
    radius_yd: float | None
    area_spell_id: int | None
    modifiers: list[ReachModifier] = Field(default_factory=list)

    def base(self, what: ReachProperty) -> float | None:
        return {"radius": self.radius_yd, "range": self.range_yd, "duration": self.duration_ms}[what]


class SpellReaches(_Strict):
    """``config/registries/spell_reach.yaml``, generated from SimC by ``scripts/data/build_cooldown_builds.py``."""

    simc_commit: str
    wow_build: str
    spells: list[SpellReach]

    @model_validator(mode="after")
    def _unique_spell_ids(self) -> SpellReaches:
        ids = [s.spell_id for s in self.spells]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate spell_id in spell reach")
        return self

    def get(self, spell_id: int) -> SpellReach | None:
        return next((s for s in self.spells if s.spell_id == spell_id), None)


class CooldownSpecsEntry(_Strict):
    """Which specs can have one defensive."""

    spell_id: int
    name: str
    class_name: str = Field(alias="class")
    # Specs that have the spell or can take a talent for it; empty for every spec of the class, None when the game
    # data doesn't say.
    spec_ids: list[int] | None


class CooldownSpecs(_Strict):
    """
    ``config/registries/cooldown_specs.yaml``, generated beside the cooldown builds: who can have each raid and
    external defensive. No record is built from it, so it is in no hash and changing it leaves reviews current.
    """

    simc_commit: str
    wow_build: str
    spells: list[CooldownSpecsEntry]

    def by_spell(self) -> dict[int, list[int] | None]:
        return {s.spell_id: s.spec_ids for s in self.spells}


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


def reach_values(
    reach: SpellReach, what: ReachProperty, applies: Callable[[ReachModifier], bool | None] = lambda m: None
) -> list[float]:
    """
    Every value ``what`` can have, ascending: the base with each modifier that ``applies``, and with and without each
    that may (None), but never two that no one spec has. Flat changes come before percentages. Modifiers that can't be
    valued are left out; empty without a base. Yards are rounded to a tenth.
    """
    base = reach.base(what)
    if base is None:
        return []
    held = [(m, applies(m)) for m in reach.modifiers if m.of(what) and not m.proc]
    ways: list[list[tuple[ReachModifier, ...]]] = [[(m,)] if a else [(m,), ()] for m, a in held if a is not False]
    out = set()
    for picked in itertools.product(*ways):
        mods = [m for each in picked for m in each]
        specs = [set(m.spec_ids) for m in mods if m.spec_ids]
        if specs and not set.intersection(*specs):
            continue  # nobody has both
        value = base + sum(m.value or 0 for m in mods if "_flat_" in m.kind)
        value *= math.prod(1 + (m.value or 0) / 100 for m in mods if m.kind.endswith("_pct"))
        out.add(round(value, 0 if what == "duration" else 1))
    return sorted(out)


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
