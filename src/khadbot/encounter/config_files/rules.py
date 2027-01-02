"""
encounter/config_files/rules.py

An encounter file's phase triggers and failure rules, with the tables of what each one takes.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from khadbot.encounter.config_files.base import Difficulty, _Strict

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
