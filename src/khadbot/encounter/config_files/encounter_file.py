"""
encounter/config_files/encounter_file.py

The encounter file: its mechanics and windows, and the rules that hold within one difficulty.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, Literal, TypeVar

from pydantic import (
    Field,
    SerializerFunctionWrapHandler,
    ValidationError,
    ValidationInfo,
    ValidatorFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from khadbot.encounter.config_files.base import _DIFFICULTY_ORDER, WCL_DIFFICULTY, Difficulty, _Strict
from khadbot.encounter.config_files.replay_fields import (
    _BY_DIFFICULTY,
    MechanicReplay,
    ReplayAimMark,
    ReplaySoak,
    _on_difficulty,
)
from khadbot.encounter.config_files.rules import REPEATABLE_TRIGGERS, FailureRule, MechanicKind, Phase, _Entry
from khadbot.encounter.models import Stakes

_E = TypeVar("_E", bound=_Entry)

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


def _unique(label: str, ids: list[str], difficulty: Difficulty) -> None:
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise ValueError(f"duplicate {label} id(s) on {difficulty}: {', '.join(dupes)}")


def slugify(name: str) -> str:
    """Lowercase ASCII words joined by underscores; apostrophes are dropped (``Ula'tek`` -> ``ulatek``)."""
    return re.sub(r"[^a-z0-9]+", "_", re.sub(r"['’]", "", name.lower())).strip("_")


def encounter_relpath(enc: EncounterFile) -> str:
    """Where ``enc`` lives under the encounter root: ``<zone_id>-<zone_slug>/<encounter_id>-<encounter_slug>.yaml``."""
    return f"{enc.zone.id}-{slugify(enc.zone.name)}/{enc.encounter_id}-{slugify(enc.name)}.yaml"
