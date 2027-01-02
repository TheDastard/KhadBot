"""
encounter/config_files/cooldowns.py

The cooldown files and what is generated from SimC beside them: builds, specs and spell reach.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Sequence
from typing import Any, Literal, Self

from pydantic import ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from khadbot.encounter.config_files.base import _Strict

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
