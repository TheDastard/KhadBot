"""
encounter/config_files/replay_fields.py

A mechanic's ``replay`` block, and the view of a file's blocks that the replay reads.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Discriminator, Field, Tag, model_validator

from khadbot.encounter.config_files.base import Difficulty, _Strict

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
    it is the time limit, which tells a debuff that ran out from one that was cleared. ``dispellable`` is whether a
    dispel can take it off, for a debuff that differs from its mechanic: unset, it can under ``kind: dispel`` and can't
    under any other. ``worsens`` lists the abilities,
    of any mechanic, whose hits do more to a player who has it. The stacks a player is meant to take those hits with are
    not written here: they are the ``value`` of the mechanic's ``debuff_stacks_gt`` rule, and none without one. The other
    fields hold what the game does now; ``was`` holds what hotfixes replaced, earliest first.
    """

    ability_id: int
    lasts_s: ReplaySeconds | NoFixedLength | dict[Difficulty, ReplaySeconds | NoFixedLength] | None = None
    dispellable: bool | None = None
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
