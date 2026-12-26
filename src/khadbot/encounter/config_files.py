"""
encounter/config_files.py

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
import re
import weakref
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal, Self, TypeVar

import orjson
import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    SerializerFunctionWrapHandler,
    Tag,
    ValidationError,
    ValidationInfo,
    ValidatorFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from khadbot.encounter.models import Stakes
from khadbot.errors import ConfigurationError
from khadbot.yaml_loader import load_yaml

_CONFIG_ROOT = Path(__file__).resolve().parents[3] / "config"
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


class _Strict(BaseModel):
    """Unknown keys are errors, so a typo in an authored file never passes silently."""

    model_config = ConfigDict(extra="forbid", frozen=True)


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


class SpecSpells(_Strict):
    """Spells only these specs of a class have, so that a cast of one tells the caster's spec."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    class_name: str = Field(alias="class")
    spec_ids: list[int] = Field(min_length=1)
    spell_ids: list[int] = Field(min_length=1)


class SpellReaches(_Strict):
    """``config/registries/spell_reach.yaml``, generated from SimC by ``scripts/data/build_cooldown_builds.py``."""

    simc_commit: str
    wow_build: str
    spells: list[SpellReach]
    # Only the classes with a placed spell that some of their specs change.
    spec_spells: list[SpecSpells] = Field(default_factory=list)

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
    # Every size and time talents can give it, checked against the spell-reach file where the game data states them.
    # No size for one that is only cast from a known place; no time for a spell that is over at once.
    radii_yd: list[float] = Field(default_factory=list)
    stands_s: list[float] = Field(default_factory=list)
    # Casts of the same player that move it while it stands.
    moved_by: list[int] = Field(default_factory=list)
    source: str = Field(min_length=1)  # where the radius and the time come from
    verified: bool = False

    @model_validator(mode="after")
    def _fits_how_it_is_found(self) -> PlacedSpellEntry:
        if any(not 0 < r < ROOM_WIDE_YD for r in self.radii_yd):
            raise ValueError(f"placed spell {self.spell_id}: a radius must be over 0 and under {ROOM_WIDE_YD} yd")
        if self.find == "fit" and not (self.aura_ids and self.radii_yd and self.stands_s):
            raise ValueError(f"placed spell {self.spell_id}: a fit needs aura_ids, radii_yd and stands_s")
        if any(s <= 0 for s in self.stands_s):
            raise ValueError(f"placed spell {self.spell_id}: a time must be over 0 s")
        if self.find == "cast_from" and self.radii_yd:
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


# ---------------------------------------------------------------------------
# Encounter file
# ---------------------------------------------------------------------------

TriggerName = Literal[
    "pull", "boss_cast", "boss_aura_applied", "npc_aura_applied", "boss_hp_below", "time", "wcl_phase"
]
RuleName = Literal[
    "any_hit",
    "hits_per_cluster_gt",
    "not_interrupted",
    "debuff_duration_gt",
    "soak_count_lt",
    "hit_amount_gt",
    "aura_applied",
    "hits_on_non_tank",
    "per_cluster",
    "debuff_stacks_gt",
    "hit_while_aura",
    "aura_removed_by",
    "hit_without_aura",
    "hits_on_non_target",
    "cast_completed",
    "debuff_duration_lt",
    "aura_applied_within",
    "enemy_aura_applied",
]
BlameBy = Literal["cast_target", "aggro_holder", "nearest_carrier", "nobody"]
MechanicKind = Literal["avoidable", "soak", "interrupt", "dispel", "debuff", "unavoidable"]
Difficulty = Literal["lfr", "normal", "heroic", "mythic"]

# WCL fight ``difficulty`` codes. Heroic (4) and Mythic (5) are confirmed on recorded reports (docs/wcl/report-data.md).
WCL_DIFFICULTY: dict[int, Difficulty] = {1: "lfr", 3: "normal", 4: "heroic", 5: "mythic"}
_DIFFICULTY_ORDER: list[Difficulty] = ["lfr", "normal", "heroic", "mythic"]

# Required parameters per trigger / failure rule (None = no parameter).
_TRIGGER_PARAMS: dict[str, tuple[str, ...]] = {
    "pull": (),
    "boss_cast": ("ability_id",),
    "boss_aura_applied": ("ability_id",),
    "npc_aura_applied": ("ability_id", "npc_game_id"),
    "boss_hp_below": ("pct",),
    "time": ("t_ms",),
    "wcl_phase": ("phase",),
}
_RULE_PARAM: dict[str, str | None] = {
    "any_hit": None,
    "hits_per_cluster_gt": "value",
    "not_interrupted": None,
    "debuff_duration_gt": "ms",
    "soak_count_lt": "value",
    "hit_amount_gt": "value",
    "aura_applied": None,
    "hits_on_non_tank": "ms",
    "per_cluster": None,
    "debuff_stacks_gt": "value",
    "hit_while_aura": "aura_ids",
    "aura_removed_by": "ability_ids",
    "hit_without_aura": "aura_ids",
    "hits_on_non_target": "ms",
    "cast_completed": None,
    "debuff_duration_lt": "ms",
    "aura_applied_within": "ms",
    "enemy_aura_applied": None,
}
# Rules whose required ``ms`` must be positive.
_POSITIVE_MS_RULES: frozenset[str] = frozenset({"hits_on_non_target", "debuff_duration_lt", "aura_applied_within"})
_BLAME_PARAM: dict[str, str | None] = {
    "cast_target": "ability_id",
    "aggro_holder": "npc_game_id",
    "nearest_carrier": "aura_ids",
    "nobody": None,
}
# Rules that judge hits charged to the player hit; each may take a ``range``.
_RANGE_RULES: frozenset[str] = frozenset(
    {
        "any_hit",
        "hits_per_cluster_gt",
        "hit_amount_gt",
        "hit_while_aura",
        "hit_without_aura",
        "hits_on_non_tank",
        "hits_on_non_target",
    }
)
# Rules that judge a hit against the player's auras at the time of the hit.
_AURA_RULES: frozenset[str] = frozenset({"hit_while_aura", "hit_without_aura"})
# Triggers a phase in the repeating block may use: each can fire again after the block's last phase. A ``time``
# trigger fires once, and ``boss_hp_below`` would fire again at once.
REPEATABLE_TRIGGERS: frozenset[str] = frozenset({"boss_cast", "boss_aura_applied", "npc_aura_applied", "wcl_phase"})


class _Entry(_Strict):
    """An encounter-file entry that applies to the listed difficulties only."""

    difficulties: list[Difficulty] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_difficulties(self) -> _Entry:
        if len(set(self.difficulties)) != len(self.difficulties):
            raise ValueError(f"duplicate difficulty in {self.difficulties}")
        return self


_E = TypeVar("_E", bound=_Entry)


class PhaseTrigger(_Strict):
    """
    What starts a phase. ``npc_aura_applied`` fires on an application (apply or stack row) of ``ability_id`` on
    any actor with game ID ``npc_game_id``, friendly or hostile, such as an aura on an allied NPC that ends an
    intermission.
    """

    trigger: TriggerName
    ability_id: int | None = None
    npc_game_id: int | None = None
    pct: float | None = None
    t_ms: int | None = None
    phase: int | None = None

    @model_validator(mode="after")
    def _required_param(self) -> PhaseTrigger:
        for param in _TRIGGER_PARAMS[self.trigger]:
            if getattr(self, param) is None:
                raise ValueError(f"trigger '{self.trigger}' requires '{param}'")
        if self.npc_game_id is not None and "npc_game_id" not in _TRIGGER_PARAMS[self.trigger]:
            raise ValueError(f"trigger '{self.trigger}' takes no 'npc_game_id'")
        return self

    @model_serializer(mode="wrap")
    def _drop_unset_npc(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # Leaving an unset npc_game_id out keeps the content hash of files that don't use it what it was before.
        data: dict[str, Any] = handler(self)
        if data.get("npc_game_id") is None:
            data.pop("npc_game_id", None)
        return data


class Phase(_Entry):
    """
    One phase, started by its trigger. Phases with ``repeat: true`` form the repeating block: one run of the
    difficulty's phase list, after its first phase, which detection walks again from its first phase after its last
    one fires. The phase listed after the block, if any, ends it when its trigger fires.
    """

    id: str
    name: str
    start: PhaseTrigger
    repeat: bool = False

    @model_serializer(mode="wrap")
    def _drop_unset_repeat(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # Leaving an unset repeat out keeps the content hash of files that don't use it what it was before.
        data: dict[str, Any] = handler(self)
        if not data.get("repeat"):
            data.pop("repeat", None)
        return data


class Blame(_Strict):
    """
    Who a ``per_cluster`` failure is charged to, looked up at the occurrence's first hit.

    ``cast_target``: the friendly target of the latest enemy cast of ``ability_id`` in the ``ms`` before.
    ``aggro_holder``: the player holding the NPC with ``npc_game_id`` (game ID, since a boss can have two
    actors with one name): the latest melee swing or taunt on it in the ``ms`` before, from the Threat data.
    ``nearest_carrier``: the player carrying one of ``aura_ids`` who stood nearest the occurrence's reference
    victim (its first player hit who carries none, else its first player hit), at most ``max_yd`` away, from
    the position table.
    ``nobody``: no one; the occurrence is a failure of the whole raid. It takes no other key.

    ``reach_yd`` is the NPC's swing reach in yards: the caster of the cast for ``cast_target``, the NPC with
    ``npc_game_id`` for ``aggro_holder``. With it, annotation judges a living blamed player as in or beyond
    reach at the hit; without it, only as alive.
    """

    by: BlameBy
    ability_id: int | None = None
    npc_game_id: int | None = None
    ms: int = Field(10_000, gt=0)
    reach_yd: float | None = Field(None, gt=0)
    aura_ids: list[int] | None = Field(None, min_length=1)
    max_yd: float | None = Field(None, gt=0)

    @model_validator(mode="after")
    def _required_param(self) -> Blame:
        param = _BLAME_PARAM[self.by]
        if param is None:
            extra = sorted(self.model_fields_set - {"by"})
            if extra:
                raise ValueError(f"blame '{self.by}' takes no other key (got {', '.join(extra)})")
        elif getattr(self, param) is None:
            raise ValueError(f"blame '{self.by}' requires '{param}'")
        if self.by == "nearest_carrier":
            if self.max_yd is None:
                raise ValueError("blame 'nearest_carrier' requires 'max_yd'")
            extra = sorted(self.model_fields_set - {"by", "aura_ids", "max_yd"})
            if extra:
                raise ValueError(f"blame 'nearest_carrier' takes only 'aura_ids' and 'max_yd' (got {', '.join(extra)})")
        elif self.aura_ids is not None or self.max_yd is not None:
            raise ValueError("'aura_ids' and 'max_yd' are allowed on blame 'nearest_carrier' only")
        return self

    @model_serializer(mode="wrap")
    def _drop_unset_carrier_keys(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # Leaving unset carrier keys out keeps the content hash of files that don't use them what it was before.
        data: dict[str, Any] = handler(self)
        for key in ("aura_ids", "max_yd"):
            if data.get(key) is None:
                data.pop(key, None)
        return data


class HitRange(_Strict):
    """
    Which of a mechanic's hits a hit rule judges, by where the player hit stood at the hit: measured from the
    NPC with ``npc_game_id`` (the hit's own source unit when it is one, else the nearest unit), or from the
    nearest other player carrying one of ``aura_ids``. Only hits ``within_yd`` (at most that far) or ``beyond_yd``
    (farther) count. ``npc_max_age_ms`` limits how old the NPC's latest sample may be (unset: no limit). Hits that
    can't be placed are not judged.
    """

    npc_game_id: int | None = None
    aura_ids: list[int] | None = Field(None, min_length=1)
    within_yd: float | None = Field(None, gt=0)
    beyond_yd: float | None = Field(None, ge=0)
    npc_max_age_ms: int | None = Field(None, gt=0)

    @model_validator(mode="after")
    def _one_of_each(self) -> HitRange:
        if (self.npc_game_id is None) == (self.aura_ids is None):
            raise ValueError("'range' needs exactly one of 'npc_game_id' and 'aura_ids'")
        if (self.within_yd is None) == (self.beyond_yd is None):
            raise ValueError("'range' needs exactly one of 'within_yd' and 'beyond_yd'")
        if self.npc_max_age_ms is not None and self.npc_game_id is None:
            raise ValueError("'range' takes 'npc_max_age_ms' only with 'npc_game_id'")
        return self

    @property
    def limit_yd(self) -> float:
        """The distance that splits ``within`` (at most) from ``beyond`` (farther)."""
        return self.within_yd if self.within_yd is not None else self.beyond_yd or 0.0

    @model_serializer(mode="wrap")
    def _drop_unset(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        return {k: v for k, v in data.items() if v is not None}


class FailureRule(_Strict):
    """
    A mechanic's failure rule (``docs/encounter/failure-rules.md``). ``grace_ms`` and ``min_age_ms`` (aura rules
    only) bend aura activity at a hit: an aura still counts ``grace_ms`` after its removal, and counts only once it
    has been on for ``min_age_ms``. ``phases`` (any rule) keeps only the failures whose row falls in one of those
    phases.
    """

    rule: RuleName
    value: int | None = None
    ms: int | None = None
    aura_ids: list[int] | None = Field(None, min_length=1)
    grace_ms: int | None = Field(None, ge=0)
    min_age_ms: int | None = Field(None, ge=0)
    # aura_removed_by: what breaks the aura (may be other mechanics' IDs), auras that confirm the break, and
    # whether a removal at the player's death counts (charged to no one)
    ability_ids: list[int] | None = Field(None, min_length=1)
    followed_by_ids: list[int] | None = Field(None, min_length=1)
    on_death: bool = False
    blame: Blame | None = None
    phases: list[str] | None = Field(None, min_length=1)
    # hit rules: only hits within or beyond a distance count
    range: HitRange | None = None

    @model_validator(mode="after")
    def _required_param(self) -> FailureRule:
        param = _RULE_PARAM[self.rule]
        if param is not None and getattr(self, param) is None:
            raise ValueError(f"failure rule '{self.rule}' requires '{param}'")
        if self.rule == "debuff_stacks_gt" and (self.value or 0) < 0:
            raise ValueError("failure rule 'debuff_stacks_gt' requires 'value' >= 0")
        if (self.rule in _AURA_RULES) != (self.aura_ids is not None):
            raise ValueError(
                "'aura_ids' is required by failure rules 'hit_while_aura' and 'hit_without_aura' and allowed on no "
                "other rule"
            )
        if self.rule not in _AURA_RULES and (self.grace_ms is not None or self.min_age_ms is not None):
            raise ValueError(
                "'grace_ms' and 'min_age_ms' are allowed on failure rules 'hit_while_aura' and 'hit_without_aura' only"
            )
        if self.rule in _POSITIVE_MS_RULES and (self.ms or 0) <= 0:
            raise ValueError(f"failure rule '{self.rule}' requires 'ms' > 0")
        if self.phases is not None and len(set(self.phases)) != len(self.phases):
            raise ValueError(f"duplicate phase in 'phases' {self.phases}")
        if self.rule == "enemy_aura_applied" and self.ms is not None and self.ms <= 0:
            raise ValueError("failure rule 'enemy_aura_applied' takes 'ms' > 0 when set")
        if (self.rule == "aura_removed_by") != (self.ability_ids is not None):
            raise ValueError("'ability_ids' is required by failure rule 'aura_removed_by' and allowed on no other rule")
        if self.rule != "aura_removed_by" and (self.followed_by_ids is not None or self.on_death):
            raise ValueError("'followed_by_ids' and 'on_death' are allowed on failure rule 'aura_removed_by' only")
        if (self.rule == "per_cluster") != (self.blame is not None):
            raise ValueError("'blame' is required by failure rule 'per_cluster' and allowed on no other rule")
        if self.range is not None and self.rule not in _RANGE_RULES:
            raise ValueError(f"'range' is allowed only on rules that charge the player hit, not '{self.rule}'")
        return self

    @model_serializer(mode="wrap")
    def _drop_unset_options(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # Leaving unset options out keeps the content hash of rules that don't use them what it was before.
        data: dict[str, Any] = handler(self)
        for key in ("grace_ms", "min_age_ms", "phases", "range"):
            if data.get(key) is None:
                data.pop(key, None)
        return data


# ---------------------------------------------------------------------------
# Replay fields
# ---------------------------------------------------------------------------

# What the replay draws from a mechanic's ``replay`` block (docs/encounter/replay-fields.md). Analysis never reads it,
# so it is in no hash of analysis: ``encfile_hash`` leaves it out, and ``replay_hash`` covers it for the replay.

ReplayEffect = Literal["drop", "spread", "stack", "explode", "scream", "wave", "launch", "control"]
# The key is ``when`` because YAML 1.1 reads a bare ``on`` as true.
ReplayWhen = Literal["expiry", "dispel"]
# What a debuff does at its stack limit: kills the player, or takes the stacks and hits them.
ReplayLimitOutcome = Literal["kills", "bursts"]
ReplayFrontalTarget = Literal["target", "soakers"]
ReplayBuffKind = Literal["shield", "enrage", "immunity"]
# A debuff whose length is not set by the game's clock, as opposed to one whose length is not authored yet.
NoFixedLength = Literal["no_fixed_length"]
ReplaySeconds = Annotated[float, Field(gt=0, allow_inf_nan=False)]
REPLAY_LABEL_MAX_CHARS = 24
# Which failure rules say who belongs in a mechanic's frontal; under any other rule nothing does.
_FRONTAL_RULES: dict[str, ReplayFrontalTarget] = {
    "hits_on_non_target": "target",
    "hits_on_non_tank": "target",
    "soak_count_lt": "soakers",
}


def _is_one_line(text: str) -> bool:
    return text == text.strip() and text.splitlines() == [text]


def _check_replay_label(key: str, text: str) -> None:
    if not _is_one_line(text) or not text[0].isupper() or len(text) > REPLAY_LABEL_MAX_CHARS:
        raise ValueError(
            f"'{key}' must be one line of at most {REPLAY_LABEL_MAX_CHARS} characters that starts with a capital "
            f"(got {text!r})"
        )


class _Sourced(_Strict):
    """A size or limit, with where it comes from. ``verified`` turns true once a person has checked it."""

    source: str = Field(min_length=1)
    verified: bool = False

    @model_validator(mode="after")
    def _source_line(self) -> _Sourced:
        if not _is_one_line(self.source):
            raise ValueError("'source' must be one line of plain text with no surrounding spaces")
        return self


class ReplayRadius(_Sourced):
    """The circle around the player carrying a debuff."""

    yd: float = Field(gt=0, allow_inf_nan=False)


class ReplayCone(_Sourced):
    """A frontal's cone: its full angle and how far it reaches."""

    angle_deg: float = Field(gt=0, le=360)
    range_yd: float = Field(gt=0, allow_inf_nan=False)


class ReplayStackLimit(_Sourced):
    """
    The stack count a player can't hold, and what comes instead: the application that would make it this many ``kills``
    the player, or ``bursts``, which takes the stacks and hits the player with ``burst_id``, an ability of any mechanic.
    """

    stacks: int = Field(ge=1)
    outcome: ReplayLimitOutcome
    burst_id: int | None = Field(None, description="The burst's damage, with `bursts` only")

    @model_validator(mode="after")
    def _burst_has_an_id(self) -> ReplayStackLimit:
        if (self.outcome == "bursts") != (self.burst_id is not None):
            raise ValueError("'burst_id' goes with outcome 'bursts', which needs it")
        return self


class ReplayOutcome(_Strict):
    """
    What a debuff leads to. ``when`` says what sets it off: running out, being dispelled, or either. ``label`` names it
    while the debuff runs ("Drops cyst"); ``mark`` names what a ``drop`` leaves on the floor ("Cyst").
    """

    effect: ReplayEffect
    when: list[ReplayWhen] = Field(min_length=1)
    label: str = Field(min_length=1)
    mark: str | None = Field(None, min_length=1)

    @model_validator(mode="after")
    def _checks(self) -> ReplayOutcome:
        if len(set(self.when)) != len(self.when):
            raise ValueError(f"duplicate value in 'when' {self.when}")
        _check_replay_label("label", self.label)
        if self.mark is not None:
            if self.effect != "drop":
                raise ValueError(f"'mark' is allowed on effect 'drop' only, not '{self.effect}'")
            _check_replay_label("mark", self.mark)
        return self


class ReplayTankStacks(_Strict):
    """
    Marks a debuff whose stacks the replay counts on tanks, under ``label`` (the mechanic's name when unset). The limit
    is not written here: it is the ``value`` of the mechanic's ``debuff_stacks_gt`` rule.
    """

    label: str | None = Field(None, min_length=1)

    @model_validator(mode="after")
    def _checks(self) -> ReplayTankStacks:
        if self.label is not None:
            _check_replay_label("label", self.label)
        return self


class ReplayMerge(_Strict):
    """
    Marks a debuff that two players clear by meeting when their counts add up to exactly ``total``; any other sum leaves
    both with that sum as stacks. ``starts`` are the counts a player can begin with, which the log doesn't record:
    ``tick_id`` is the debuff's damage, which grows with the count. With one possible start it isn't needed.
    """

    total: int = Field(ge=2)
    starts: list[Annotated[int, Field(ge=1)]] = Field(min_length=1)
    tick_id: int | None = None

    @model_validator(mode="after")
    def _checks(self) -> ReplayMerge:
        if len(set(self.starts)) != len(self.starts):
            raise ValueError(f"duplicate value in 'starts' {self.starts}")
        if not any(self.total - s in self.starts for s in self.starts):
            raise ValueError(f"no two of 'starts' {self.starts} add up to 'total' {self.total}")
        if len(self.starts) > 1 and self.tick_id is None:
            raise ValueError("'tick_id' is required when 'starts' has more than one value")
        return self


# The fields of a debuff that take a map by difficulty as well as one value for all of its entry's.
_BY_DIFFICULTY = ("lasts_s", "stack_limit")


def _on_difficulty[T](value: T | Mapping[Difficulty, T | None] | None, difficulty: Difficulty) -> T | None:
    """The value on one difficulty; None for one the map leaves out."""
    return value.get(difficulty) if isinstance(value, Mapping) else value


def _limit_form(value: object) -> str:
    """Whether a ``stack_limit`` is one limit or a map, told by its keys so that an error names one of the two only."""
    one = isinstance(value, ReplayStackLimit) or (
        isinstance(value, dict) and value.keys() & ReplayStackLimit.model_fields
    )
    return "every_difficulty" if one else "by_difficulty"


_OneLimit = Annotated[ReplayStackLimit, Tag("every_difficulty")]


class ReplayWas(_Strict):
    """
    What a hotfix changed: the values a debuff had on pulls from before the day ``before``. A field left out was the same
    then, as is a difficulty a map leaves out. A null means the old value isn't known.
    """

    before: date
    lasts_s: ReplaySeconds | NoFixedLength | dict[Difficulty, ReplaySeconds | NoFixedLength | None] | None = None
    radius: ReplayRadius | None = None
    stack_limit: (
        Annotated[
            _OneLimit | Annotated[dict[Difficulty, ReplayStackLimit | None], Tag("by_difficulty")],
            Discriminator(_limit_form),
        ]
        | None
    ) = None

    @model_validator(mode="after")
    def _says_something(self) -> ReplayWas:
        if not self.model_fields_set - {"before"}:
            raise ValueError(f"the 'was' item before {self.before} names no changed field")
        return self


class ReplayDebuff(_Strict):
    """
    One debuff, by the ability ID its aura is applied under, which must be one of its mechanic's ``ability_ids``.
    ``lasts_s`` is its normal length in seconds, or ``no_fixed_length``. It and ``stack_limit`` can be a map, with one
    value per difficulty of the entry. Unset (or a difficulty the map leaves out) means not authored. A ``merge`` needs it in seconds on every difficulty:
    it is the time limit, which tells a debuff that ran out from one that was cleared. ``worsens`` lists the abilities,
    of any mechanic, whose hits do more to a player who has it. The stacks a player is meant to take those hits with are
    not written here: they are the ``value`` of the mechanic's ``debuff_stacks_gt`` rule, and none without one. The other
    fields hold what the game does now; ``was`` holds what hotfixes replaced, earliest first.
    """

    ability_id: int
    lasts_s: ReplaySeconds | NoFixedLength | dict[Difficulty, ReplaySeconds | NoFixedLength] | None = None
    then: ReplayOutcome | None = None
    radius: ReplayRadius | None = None
    stack_limit: (
        Annotated[
            _OneLimit | Annotated[dict[Difficulty, ReplayStackLimit], Tag("by_difficulty")],
            Discriminator(_limit_form),
        ]
        | None
    ) = None
    tank_stacks: ReplayTankStacks | None = None
    merge: ReplayMerge | None = None
    worsens: list[int] | None = Field(None, min_length=1)
    was: list[ReplayWas] = []

    @model_validator(mode="after")
    def _checks(self) -> ReplayDebuff:
        days = [w.before for w in self.was]
        if days != sorted(set(days)):
            raise ValueError("'was' must list its days earliest first, each once")
        if self.merge and any("lasts_s" in w.model_fields_set for w in self.was):
            raise ValueError("'was' can't change the 'lasts_s' of a 'merge'")
        return self

    def length_s(self, difficulty: Difficulty) -> ReplaySeconds | NoFixedLength | None:
        """``lasts_s`` on one difficulty, as the game is now."""
        return _on_difficulty(self.lasts_s, difficulty)

    def on(self, difficulty: Difficulty, day: date | None) -> ReplayDebuff:
        """The debuff as it was on ``day``, its maps that difficulty's value alone; as it is now with no day."""
        values: dict[str, Any] = {k: _on_difficulty(getattr(self, k), difficulty) for k in _BY_DIFFICULTY}
        for old in reversed(self.was if day is not None else []):  # the earliest that still applies has the last word
            if day is None or day >= old.before:
                continue
            for key in old.model_fields_set - {"before"}:
                value = getattr(old, key)
                if not isinstance(value, dict):
                    values[key] = value
                elif difficulty in value:
                    values[key] = value[difficulty]
        return self.model_copy(update=values)


class ReplaySoak(_Strict):
    """
    What shows that a player soaked. ``ability_id``, one of the mechanic's ``ability_ids``, is the row each soaker gets:
    the hit, or with ``taken_as: debuff`` the debuff an orb leaves on them, when its damage is a DoT. ``shared`` means
    one landing hits everyone in it, as every ``soak_count_lt`` mechanic's does; otherwise each row is one player's own
    orb. ``missed`` is the mechanic whose raid-wide hit follows each one nobody soaked. ``max_players`` is for a landing
    that hits each player in it in full: the most it should hit.
    """

    ability_id: int
    taken_as: Literal["hit", "debuff"] = "hit"
    shared: bool | None = None
    missed: str | None = Field(None, min_length=1)
    max_players: int | None = Field(None, ge=1)


class ReplayAimMark(_Strict):
    """A frontal aimed at the player who has a debuff, one of the mechanic's ``ability_ids``."""

    marked_by: int


# What a frontal is aimed by: the way its caster faces, the player its finish names, the player its caster was meleeing,
# or (``ReplayAimMark``) the player a debuff marks.
ReplayAim = Literal["facing", "cast_target", "melee_target"] | ReplayAimMark

# Whether a frontal's direction is fixed when its cast starts, or turns with its target until the finish.
ReplayTurns = Literal["locks", "follows"]


class ReplayFrontal(_Strict):
    """
    A frontal: ``ability_id`` is the cast, one of the mechanic's ``ability_ids``, and ``aim`` what tells its direction.
    Without an ``aim`` the replay gives it none. ``turns`` is measured, None while unknown. ``cone`` is its sourced
    shape; without one only the aim line is drawn.
    """

    ability_id: int
    aim: ReplayAim | None = None
    turns: ReplayTurns | None = None
    cone: ReplayCone | None = None


class ReplayEnemyBuff(_Strict):
    """
    A buff on an enemy that the replay shows, by the ability ID its aura is applied under, and what it is. Unlike a
    debuff's, the ID needn't be one of its mechanic's ``ability_ids``: enemy buffs are fetched unfiltered, and nothing
    analysis reads names them.
    """

    ability_id: int
    kind: ReplayBuffKind
    label: str | None = Field(None, min_length=1)

    @model_validator(mode="after")
    def _checks(self) -> ReplayEnemyBuff:
        if self.label is not None:
            _check_replay_label("label", self.label)
        return self


class MechanicReplay(_Strict):
    """A mechanic's ``replay`` block."""

    debuffs: list[ReplayDebuff] = []
    frontal: ReplayFrontal | None = None
    soak: ReplaySoak | None = None
    enemy_buffs: list[ReplayEnemyBuff] = []

    @model_validator(mode="after")
    def _unique_auras(self) -> MechanicReplay:
        for key, ids in (
            ("debuffs", [d.ability_id for d in self.debuffs]),
            ("enemy_buffs", [b.ability_id for b in self.enemy_buffs]),
        ):
            if len(set(ids)) != len(ids):
                raise ValueError(f"duplicate 'ability_id' in '{key}' {ids}")
        return self


class ReplayViewTankStacks(_Strict):
    label: str
    limit: int | None = Field(description="The most stacks that are fine; null when no rule holds a limit")


class ReplayViewDebuff(_Strict):
    """One authored debuff on one difficulty."""

    mechanic_id: str
    name: str
    dispellable: bool
    lasts_ms: int | None = Field(description="The normal length; null with `no_fixed_length` false: not authored")
    no_fixed_length: bool = Field(description="The debuff runs until something ends it")
    then: ReplayOutcome | None
    radius: ReplayRadius | None
    stack_limit: ReplayStackLimit | None
    tank_stacks: ReplayViewTankStacks | None


class ReplayViewSoak(_Strict):
    """A soak's head count, from its ``soak_count_lt`` rule; ``phases`` limits it as it limits the rule."""

    mechanic_id: str
    name: str
    needed: int
    phases: list[str] | None


class ReplayViewFrontal(_Strict):
    """One frontal, with who belongs in it (None when the mechanic's failure rule doesn't say)."""

    mechanic_id: str
    name: str
    aim: ReplayAim | None = Field(description="What tells its direction; null when nothing is known to")
    turns: ReplayTurns | None = Field(
        description="`locks`: its direction is fixed when the cast starts. `follows`: it turns with its target until the "
        "finish. Null when not known, and `aims` then treats it as one that follows"
    )
    cone: ReplayCone | None
    meant_for: ReplayFrontalTarget | None = Field(description="Who belongs in it; null when no failure rule says")


class ReplayViewEnemyBuff(_Strict):
    """
    A buff on an enemy the replay shows: every ``enemy_aura_applied`` mechanic's (``judged``) and every one listed under
    ``enemy_buffs``, which alone gives a ``kind`` and ``label``.
    """

    mechanic_id: str
    name: str
    judged: bool = Field(description="The mechanic's rule counts the buff as a failure")
    kind: ReplayBuffKind | None
    label: str | None


class ReplayView(_Strict):
    """
    What the replay draws from one difficulty's encounter file: ``debuffs`` by aura ability ID, ``soaks`` by each of a
    soak's ability IDs, ``frontals`` by cast ability ID and ``enemy_buffs`` by aura ability ID.
    """

    # The API serves the view: all four maps are always there, so the client's types say so.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    debuffs: dict[int, ReplayViewDebuff] = {}
    soaks: dict[int, ReplayViewSoak] = {}
    frontals: dict[int, ReplayViewFrontal] = {}
    enemy_buffs: dict[int, ReplayViewEnemyBuff] = {}


_NO_REPLAY = ReplayView()


# Hotfix notes are dated by Blizzard's day, in California. An hour off in summer, when it makes no odds.
_NOTES_CLOCK = timedelta(hours=-8)


def pull_day(report_start_ms: float, pull_start_ms: int) -> date:
    """The day a pull began, on the clock hotfix notes are dated by. ``pull_start_ms`` counts from the report's start."""
    return (datetime.fromtimestamp((report_start_ms + pull_start_ms) / 1000, UTC) + _NOTES_CLOCK).date()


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


def _replay_view(enc: EncounterFile, day: date | None) -> ReplayView:
    """``enc`` is one difficulty's view, so each mechanic lists that difficulty alone."""
    debuffs: dict[int, ReplayViewDebuff] = {}
    soaks: dict[int, ReplayViewSoak] = {}
    frontals: dict[int, ReplayViewFrontal] = {}
    enemy_buffs: dict[int, ReplayViewEnemyBuff] = {}
    for mech in enc.mechanics:
        rule = mech.failure
        judged = rule is not None and rule.rule == "enemy_aura_applied"
        authored = {b.ability_id: b for b in mech.replay.enemy_buffs} if mech.replay else {}
        for ability_id in [*(mech.ability_ids if judged else []), *authored]:
            buff = authored.get(ability_id)
            enemy_buffs[ability_id] = ReplayViewEnemyBuff(
                mechanic_id=mech.id,
                name=mech.name,
                judged=judged and ability_id in mech.ability_ids,
                kind=buff.kind if buff else None,
                label=buff.label if buff else None,
            )
        if rule is not None and rule.rule == "soak_count_lt" and rule.value is not None:
            soak = ReplayViewSoak(mechanic_id=mech.id, name=mech.name, needed=rule.value, phases=rule.phases)
            soaks.update(dict.fromkeys(mech.ability_ids, soak))
        if mech.replay is None:
            continue
        limit = rule.value if rule is not None and rule.rule == "debuff_stacks_gt" else None
        for debuff in (d.on(mech.difficulties[0], day) for d in mech.replay.debuffs):
            lasts = debuff.lasts_s
            stacks = debuff.tank_stacks
            debuffs[debuff.ability_id] = ReplayViewDebuff(
                mechanic_id=mech.id,
                name=mech.name,
                dispellable=mech.kind == "dispel",
                lasts_ms=round(lasts * 1000) if isinstance(lasts, float) else None,
                no_fixed_length=lasts == "no_fixed_length",
                then=debuff.then,
                radius=debuff.radius,
                stack_limit=_on_difficulty(debuff.stack_limit, mech.difficulties[0]),
                tank_stacks=ReplayViewTankStacks(label=stacks.label or mech.name, limit=limit) if stacks else None,
            )
        if (frontal := mech.replay.frontal) is not None:
            frontals[frontal.ability_id] = ReplayViewFrontal(
                mechanic_id=mech.id,
                name=mech.name,
                aim=frontal.aim,
                turns=frontal.turns,
                cone=frontal.cone,
                meant_for=_FRONTAL_RULES.get(rule.rule) if rule is not None else None,
            )
    return ReplayView(debuffs=debuffs, soaks=soaks, frontals=frontals, enemy_buffs=enemy_buffs)


MECHANIC_DESCRIPTION_MAX_CHARS = 300
# One line on the pull summary's card and two on the replay's.
MECHANIC_FIX_MAX_CHARS = 70


class Mechanic(_Entry):
    """
    One mechanic. ``description`` says in plain text what the mechanic does and, when it has a ``failure`` rule, what
    a failure means (who failed and how). It is shown to people and to the analyst, so a mechanic with a failure rule
    requires one. ``icon_ability_id`` picks which of its ``ability_ids`` stands for it as an icon (``icon_id``: the
    first ability ID when unset). ``fix`` says what to do differently on the next pull; without one a mechanic with
    a ``failure`` rule gets its rule's default line (``fix_lines``). ``verified`` is true only once a person has
    inspected the entry (IDs, rule, threshold, blame and description) against the logs; the dashboard tags unverified
    mechanics. ``replay`` says how the replay draws it. None of ``fix``, ``verified`` and ``replay`` is in
    ``encfile_hash``, since analysis never reads them.
    """

    id: str
    name: str
    description: str | None = Field(None, min_length=1, max_length=MECHANIC_DESCRIPTION_MAX_CHARS)
    fix: str | None = Field(None, min_length=1, max_length=MECHANIC_FIX_MAX_CHARS)
    ability_ids: list[int] = Field(min_length=1)
    icon_ability_id: int | None = None
    kind: MechanicKind
    failure: FailureRule | None = None
    cluster_window_ms: int = 1000
    # Cluster hits separately per source NPC (actor and instance), so adds that hit together are one occurrence each.
    cluster_per_source: bool = False
    severity: Literal["low", "medium", "high"] = "medium"
    verified: bool = False
    replay: MechanicReplay | None = None

    @property
    def icon_id(self) -> int:
        """The ability that stands for the mechanic as an icon: ``icon_ability_id``, else the first ability ID."""
        return self.icon_ability_id if self.icon_ability_id is not None else self.ability_ids[0]

    @field_validator("replay", mode="wrap")
    @classmethod
    def _name_the_mechanic(cls, value: Any, handler: ValidatorFunctionWrapHandler, info: ValidationInfo) -> Any:
        # Pydantic locates a nested error by list position only.
        try:
            return handler(value)
        except ValidationError as e:
            errors = "; ".join(f"{'.'.join(map(str, x['loc'])) or 'replay'}: {x['msg']}" for x in e.errors())
            raise ValueError(f"mechanic '{info.data.get('id')}': bad 'replay' block: {errors}") from e

    @model_validator(mode="after")
    def _replay_fits_the_entry(self) -> Mechanic:
        if self.replay is None:
            return self
        frontal, soak = self.replay.frontal, self.replay.soak
        named = [d.ability_id for d in self.replay.debuffs]
        named += [d.merge.tick_id for d in self.replay.debuffs if d.merge and d.merge.tick_id is not None]
        named += [part.ability_id for part in (frontal, soak) if part is not None]
        if frontal is not None and isinstance(frontal.aim, ReplayAimMark):
            named.append(frontal.aim.marked_by)
        unknown = sorted(set(named) - set(self.ability_ids))
        if unknown:
            raise ValueError(f"mechanic '{self.id}': 'replay' names ability IDs not in its 'ability_ids': {unknown}")
        for debuff in self.replay.debuffs:
            for key, value in ((k, getattr(x, k)) for x in (debuff, *debuff.was) for k in _BY_DIFFICULTY):
                extra = sorted(set(value) - set(self.difficulties)) if isinstance(value, dict) else []
                if extra:
                    raise ValueError(
                        f"mechanic '{self.id}': '{key}' of {debuff.ability_id} names difficulties the entry doesn't "
                        f"apply to: {', '.join(extra)}"
                    )
            if debuff.merge and not all(isinstance(debuff.length_s(d), float) for d in self.difficulties):
                raise ValueError(
                    f"mechanic '{self.id}': 'merge' of {debuff.ability_id} needs 'lasts_s' in seconds on every difficulty"
                )
        if soak is not None:
            self._check_soak(soak)
        return self

    def _check_soak(self, soak: ReplaySoak) -> None:
        """A soak must agree with the mechanic's failure rule, and its fields with each other."""
        rule = self.failure.rule if self.failure is not None else None
        needed = self.failure.value if self.failure is not None and rule == "soak_count_lt" else None
        if needed is not None and soak.shared is False:
            raise ValueError(f"mechanic '{self.id}': its 'soak_count_lt' rule makes the soak a 'shared' one")
        shared = soak.shared or needed is not None
        if soak.max_players is not None and (not shared or soak.max_players < (needed or 1)):
            raise ValueError(
                f"mechanic '{self.id}': 'max_players' needs a 'shared' soak and can't be under its 'soak_count_lt' value"
            )
        if soak.taken_as == "debuff" and shared:
            raise ValueError(
                f"mechanic '{self.id}': 'taken_as: debuff' is for orbs one player takes, not a 'shared' soak"
            )

    @model_validator(mode="after")
    def _description(self) -> Mechanic:
        if self.failure is not None and self.description is None:
            raise ValueError(f"mechanic '{self.id}' has a failure rule and needs a 'description'")
        if self.description is not None:
            text = self.description
            if text != text.strip() or "\n" in text or "\r" in text:
                raise ValueError(
                    f"mechanic '{self.id}': 'description' must be one line of plain text with no surrounding spaces"
                )
        if self.fix is not None and (self.fix != self.fix.strip() or self.fix.splitlines() != [self.fix]):
            raise ValueError(f"mechanic '{self.id}': 'fix' must be one line of plain text with no surrounding spaces")
        if self.icon_ability_id is not None and self.icon_ability_id not in self.ability_ids:
            raise ValueError(f"mechanic '{self.id}': 'icon_ability_id' must be one of its 'ability_ids'")
        return self

    @model_serializer(mode="wrap")
    def _drop_unset_optionals(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # Leaving an unset description, icon or cluster_per_source out keeps the content hash of mechanics without them.
        data: dict[str, Any] = handler(self)
        for key in ("description", "fix", "icon_ability_id", "replay"):
            if data.get(key) is None:
                data.pop(key, None)
        if not data.get("cluster_per_source"):
            data.pop("cluster_per_source", None)
        return data


class DamageWindow(_Entry):
    id: str
    name: str
    ability_ids: list[int] = Field(min_length=1)
    cluster_window_ms: int = 2000
    expected_defensive_cooldowns: int = 1  # defensive raid cooldowns a covered occurrence needs


class BurnWindow(_Entry):
    """
    A stretch of the fight to spend offensive cooldowns in, marked by events of ``ability_ids`` (hits on players and
    casts by enemies) and by spans of ``aura_ids`` (from each apply to its remove, on any actor, or only on actors
    with game ID ``npc_game_id``). It needs at least one of the two. Markers and spans whose gap is at most
    ``cluster_window_ms`` form one occurrence, which runs from its first marker or span start to its last marker or
    span end. ``phases`` keeps only the markers, and the spans starting, in one of those phases. ``stakes`` says what
    missing the window costs: ``critical`` when it wipes the raid, directly or through an enrage that leaves no room
    to miss it; ``optimal`` when using it only eases or shortens the fight. ``ends_with_adds`` says an occurrence runs
    as long as adds live, so its length is a result. ``opens_with`` names the enemy cast among ``ability_ids`` that
    opens each occurrence of such a window: an occurrence without one is adds left from the one before, so neither has
    a length. Both are for readers, and like a mechanic's ``fix`` they are not in ``encfile_hash``.
    """

    id: str
    name: str
    stakes: Stakes
    ability_ids: list[int] = []
    aura_ids: list[int] = []
    npc_game_id: int | None = None
    cluster_window_ms: int = Field(gt=0)
    phases: list[str] | None = Field(None, min_length=1)
    ends_with_adds: bool = False
    opens_with: int | None = None

    @model_validator(mode="after")
    def _checks(self) -> BurnWindow:
        if not self.ability_ids and not self.aura_ids:
            raise ValueError(f"burn window '{self.id}' needs 'ability_ids' or 'aura_ids'")
        if self.opens_with is not None and not (self.ends_with_adds and self.opens_with in self.ability_ids):
            raise ValueError(
                f"burn window '{self.id}': 'opens_with' needs 'ends_with_adds' and one of its 'ability_ids'"
            )
        if self.npc_game_id is not None and not self.aura_ids:
            raise ValueError(f"burn window '{self.id}': 'npc_game_id' limits aura holders and needs 'aura_ids'")
        for key, ids in (("ability_ids", self.ability_ids), ("aura_ids", self.aura_ids)):
            if len(set(ids)) != len(ids):
                raise ValueError(f"burn window '{self.id}': duplicate ID in '{key}' {ids}")
        if self.phases is not None and len(set(self.phases)) != len(self.phases):
            raise ValueError(f"burn window '{self.id}': duplicate phase in 'phases' {self.phases}")
        return self

    @model_serializer(mode="wrap")
    def _drop_unset(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # Leaving unset phases, aura_ids and npc_game_id out keeps the content hash of windows without them.
        data: dict[str, Any] = handler(self)
        for key in ("phases", "npc_game_id"):
            if data.get(key) is None:
                data.pop(key, None)
        if not data.get("aura_ids"):
            data.pop("aura_ids", None)
        if not data.get("ends_with_adds"):
            data.pop("ends_with_adds", None)
        if data.get("opens_with") is None:
            data.pop("opens_with", None)
        return data


class IgnoredAbility(_Entry):
    """Known noise, excluded from unregistered damage."""

    ability_id: int
    name: str


class Zone(_Strict):
    """The WCL zone (raid instance) the encounter belongs to."""

    id: int
    name: str


class EncounterFile(_Strict):
    encounter_id: int
    name: str
    zone: Zone
    file_version: int
    phases: list[Phase] = Field(min_length=1)
    mechanics: list[Mechanic] = []
    damage_windows: list[DamageWindow] = []
    burn_windows: list[BurnWindow] = []
    ignored_abilities: list[IgnoredAbility] = []

    @model_validator(mode="after")
    def _consistent(self) -> EncounterFile:
        for difficulty in self.difficulties():
            _check_view(self, difficulty)
        return self

    @model_serializer(mode="wrap")
    def _drop_no_burn_windows(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # Leaving an empty burn_windows out keeps the content hash of files without any what it was before.
        data: dict[str, Any] = handler(self)
        if not data.get("burn_windows"):
            data.pop("burn_windows", None)
        return data

    def difficulties(self) -> list[Difficulty]:
        """Every difficulty any entry applies to, easiest first."""
        entries: list[_Entry] = [
            *self.phases,
            *self.mechanics,
            *self.damage_windows,
            *self.burn_windows,
            *self.ignored_abilities,
        ]
        used = {d for e in entries for d in e.difficulties}
        return [d for d in _DIFFICULTY_ORDER if d in used]

    def for_difficulty(self, difficulty: int | str | None) -> EncounterFile | None:
        """
        The entries for one difficulty (a WCL code or a name), each listing only that difficulty.
        None when no phase covers it, which includes an unknown or missing difficulty.
        """
        name = WCL_DIFFICULTY.get(difficulty) if isinstance(difficulty, int) else difficulty
        if name is None or not any(name in p.difficulties for p in self.phases):
            return None

        def pick(entries: Sequence[_E]) -> list[_E]:
            return [e.model_copy(update={"difficulties": [name]}) for e in entries if name in e.difficulties]

        return self.model_copy(
            update={
                "phases": pick(self.phases),
                "mechanics": pick(self.mechanics),
                "damage_windows": pick(self.damage_windows),
                "burn_windows": pick(self.burn_windows),
                "ignored_abilities": pick(self.ignored_abilities),
            }
        )

    def ability_ids(self) -> list[int]:
        """Every ability ID the file refers to (mechanics, damage and burn windows, phase triggers), sorted."""
        ids = {i for m in self.mechanics for i in m.ability_ids}
        ids |= {i for w in self.damage_windows for i in w.ability_ids}
        ids |= {i for w in self.burn_windows for i in w.ability_ids}
        ids |= {p.start.ability_id for p in self.phases if p.start.ability_id is not None}
        return sorted(ids)

    def registered_ability_ids(self) -> set[int]:
        """Abilities that do not count as unregistered damage."""
        return set(self.ability_ids()) | {a.ability_id for a in self.ignored_abilities}


def _check_view(enc: EncounterFile, difficulty: Difficulty) -> None:
    """Rules that hold within one difficulty. IDs may repeat across entries whose difficulties don't overlap."""

    def on(entries: Sequence[_E]) -> list[_E]:
        return [e for e in entries if difficulty in e.difficulties]

    phases, mechanics = on(enc.phases), on(enc.mechanics)
    if not phases:
        raise ValueError(f"{difficulty}: entries apply to it but no phase does")
    _unique("phase", [p.id for p in phases], difficulty)
    _unique("mechanic", [m.id for m in mechanics], difficulty)
    _unique("damage window", [w.id for w in on(enc.damage_windows)], difficulty)
    if phases[0].start.trigger != "pull":
        raise ValueError(f"{difficulty}: first phase '{phases[0].id}' must use trigger: pull")
    for phase in phases[1:]:
        if phase.start.trigger == "pull":
            raise ValueError(f"{difficulty}: only the first phase may use trigger: pull (phase '{phase.id}')")
    _check_repeat(phases, difficulty)
    phase_ids = {p.id for p in phases}
    for mech in mechanics:
        unknown = [p for p in (mech.failure.phases or []) if p not in phase_ids] if mech.failure else []
        if unknown:
            raise ValueError(
                f"{difficulty}: mechanic '{mech.id}' limits its failures to phase(s) {', '.join(unknown)}, which "
                f"{difficulty} doesn't have"
            )
        missed = mech.replay.soak.missed if mech.replay and mech.replay.soak else None
        if missed is not None and (missed == mech.id or missed not in {m.id for m in mechanics}):
            raise ValueError(
                f"{difficulty}: mechanic '{mech.id}' has a soak whose 'missed' is '{missed}', which is no other "
                f"mechanic of {difficulty}"
            )
        listed = {i for m in mechanics for i in m.ability_ids}
        for debuff in mech.replay.debuffs if mech.replay else ():
            limits = [_on_difficulty(x, difficulty) for x in (debuff.stack_limit, *(w.stack_limit for w in debuff.was))]
            bursts = [limit.burst_id for limit in limits if limit is not None and limit.burst_id is not None]
            for key, named in (("worsens", debuff.worsens or []), ("burst_id", bursts)):
                loose = [i for i in named if i not in listed]
                if loose:
                    raise ValueError(
                        f"{difficulty}: mechanic '{mech.id}' has a debuff whose '{key}' names ability IDs no mechanic "
                        f"of {difficulty} lists: {loose}"
                    )
    owner: dict[int, str] = {}
    for mech in mechanics:
        for ability_id in mech.ability_ids:
            if ability_id in owner:
                raise ValueError(
                    f"{difficulty}: ability {ability_id} is in mechanics '{owner[ability_id]}' and '{mech.id}'"
                )
            owner[ability_id] = mech.id
    _check_enemy_buffs(mechanics, owner, difficulty)
    burns = on(enc.burn_windows)
    _unique("burn window", [b.id for b in burns], difficulty)
    burn_owner: dict[int, str] = {}
    aura_owner: dict[int, str] = {}
    for burn in burns:
        unknown = [p for p in (burn.phases or []) if p not in phase_ids]
        if unknown:
            raise ValueError(
                f"{difficulty}: burn window '{burn.id}' limits its markers to phase(s) {', '.join(unknown)}, which "
                f"{difficulty} doesn't have"
            )
        for ability_id in burn.ability_ids:
            if ability_id in burn_owner:
                raise ValueError(
                    f"{difficulty}: ability {ability_id} is in burn windows '{burn_owner[ability_id]}' and '{burn.id}'"
                )
            burn_owner[ability_id] = burn.id
        for aura_id in burn.aura_ids:
            if aura_id in aura_owner:
                raise ValueError(
                    f"{difficulty}: aura {aura_id} is in burn windows '{aura_owner[aura_id]}' and '{burn.id}'"
                )
            aura_owner[aura_id] = burn.id


def _check_enemy_buffs(mechanics: Sequence[Mechanic], owner: dict[int, str], difficulty: Difficulty) -> None:
    """One mechanic per enemy buff: its own ability, or one no mechanic lists. ``owner`` is who lists each ability."""
    shown: dict[int, str] = {}
    for mech in mechanics:
        for buff in mech.replay.enemy_buffs if mech.replay else []:
            other = shown.get(buff.ability_id, owner.get(buff.ability_id, mech.id))
            if other != mech.id:
                raise ValueError(
                    f"{difficulty}: enemy buff {buff.ability_id} is in mechanics '{other}' and '{mech.id}'"
                )
            shown[buff.ability_id] = mech.id


def _check_repeat(phases: list[Phase], difficulty: Difficulty) -> None:
    """The repeating phases are one run of the list, after the first phase, with triggers that refire."""
    flags = [p.repeat for p in phases]
    if not any(flags):
        return
    first = flags.index(True)
    if first == 0:
        raise ValueError(f"{difficulty}: the first phase '{phases[0].id}' cannot repeat")
    end = first + flags[first:].index(False) if not all(flags[first:]) else len(flags)
    if any(flags[end:]):
        stray = next(p.id for p in phases[end:] if p.repeat)
        raise ValueError(
            f"{difficulty}: repeating phases must be one run; '{stray}' repeats after '{phases[end].id}', which doesn't"
        )
    for phase in phases[first:end]:
        if phase.start.trigger not in REPEATABLE_TRIGGERS:
            raise ValueError(
                f"{difficulty}: repeating phase '{phase.id}' uses trigger '{phase.start.trigger}'; a repeating "
                f"phase needs one of {', '.join(sorted(REPEATABLE_TRIGGERS))}"
            )


def repeat_block(enc: EncounterFile) -> list[Phase]:
    """The phases with ``repeat: true`` (one difficulty's view), in order; empty when none repeat."""
    return [p for p in enc.phases if p.repeat]


def _unique(label: str, ids: list[str], difficulty: Difficulty) -> None:
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise ValueError(f"duplicate {label} id(s) on {difficulty}: {', '.join(dupes)}")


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
    Validate the spell-reach file. It must hold every placed spell of ``utility``, whose listed sizes and times must be
    the ones the game data and its talents give wherever the data states one.
    """
    try:
        reaches = SpellReaches.model_validate(data)
    except ValidationError as e:
        raise ConfigurationError(f"Schema validation failed for {label}:\n{e}") from e
    for entry in utility.placed:
        reach = reaches.get(entry.spell_id)
        if reach is None:
            raise ConfigurationError(f"{label}: placed spell {entry.spell_id} ({entry.name}) is missing; regenerate it")
        for what, listed in (("radius", entry.radii_yd), ("duration", [s * 1000 for s in entry.stands_s])):
            given = reach_values(reach, what)  # type: ignore[arg-type]
            if listed and given and sorted(listed) != given:
                raise ConfigurationError(
                    f"{label}: {entry.name} ({entry.spell_id}) lists {sorted(listed)} as its {what}, the game data "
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


def slugify(name: str) -> str:
    """Lowercase ASCII words joined by underscores; apostrophes are dropped (``Ula'tek`` -> ``ulatek``)."""
    return re.sub(r"[^a-z0-9]+", "_", re.sub(r"['’]", "", name.lower())).strip("_")


def encounter_relpath(enc: EncounterFile) -> str:
    """Where ``enc`` lives under the encounter root: ``<zone_id>-<zone_slug>/<encounter_id>-<encounter_slug>.yaml``."""
    return f"{enc.zone.id}-{slugify(enc.zone.name)}/{enc.encounter_id}-{slugify(enc.name)}.yaml"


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
