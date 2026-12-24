"""
api/schemas/night_mechanics.py

One boss's mechanics across a night (``GET /v1/reports/{code}/encounters/{encounter_id}/{difficulty}/mechanics``), and
what the report's pull list says ended each pull.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from khadbot.api.schemas.common import DifficultyName, Outcome
from khadbot.encounter.analysis.story_text import Sentence, StorySubject

NightState = Literal["ready", "pending", "stale"]

_STATE = (
    "`ready`: worked out with the current rules; `pending`: not worked out yet; `stale`: worked out with rules, an "
    "encounter file or registries that have since changed. Neither of the last two is served any figure"
)
_AFTER = "after the pull was decided (the wipe cutoff); not in the field without `_after_wipe`"


# ---------------------------------------------------------------------------
# On the pull list
# ---------------------------------------------------------------------------


class PullCauseBrief(BaseModel):
    """What the pull's story says ended it, as short as a list shows it."""

    short: str = Field(description="What ended it in a word or two, as the pull's story has it (`Killed` on a kill)")
    basis: Literal["cause", "facts", "short", "kill"] = Field(description="The story's `basis`")
    sure: bool = Field(description="The cause is stated; false for a probable one or none")
    cause: str | None = Field(description="The named cause's mechanic or ability ID, or null")
    sources: list[StorySubject] = Field(description="What the cause was, the main one first")


class PullFirstDeath(BaseModel):
    t_ms: int = Field(description="ms from fight start")
    name: str
    ref: str = Field(description="The `death` ref")


# ---------------------------------------------------------------------------
# One boss across a night
# ---------------------------------------------------------------------------


class BossPull(BaseModel):
    fight: int
    ordinal: int = Field(description="1-based among the report's pulls of this encounter and difficulty")
    label: str
    outcome: Outcome
    duration_ms: int
    decided_ms: int | None = Field(description="When the pull was decided, ms from fight start; null on a kill or none")
    state: NightState = Field(description=_STATE)


class BossPlayer(BaseModel):
    actor_id: int
    name: str
    class_name: str | None
    role: Literal["tank", "healer", "damage"] | None = Field(
        description="From the player's specialization; without a stored build, `tank` for who took the boss's swings, "
        "else null"
    )


class BossReading(BaseModel):
    """One player in one occurrence: who was charged, and the number the rule judged them by."""

    actor_id: int
    failures: int = Field(description="Failures charged to them before the pull was decided")
    failures_after_wipe: int = Field(description=f"Failures charged to them {_AFTER}")
    measured: float | None = Field(
        description="The number the rule judged them by: hit size before absorbs, highest stacks, or the debuff's or "
        "gap's ms; null when the rule has none"
    )
    dist_yd: float | None = Field(description="The distance the rule used, in yards; null when it used none")


class BossOccurrence(BaseModel):
    """One time the mechanic's rule was put to the raid."""

    fight: int
    n: int = Field(description="1-based in time order among the pull's occurrences of this mechanic")
    ref: str = Field(description="The `event` ref of its first row")
    t_ms: int = Field(description="ms from fight start")
    end_ms: int = Field(description="ms from fight start of its last row; for casts, when the last was settled")
    outcome: Literal["clean", "failed", "unresolved"] = Field(
        description="`unresolved`: the pull ended while a cast could still finish, so neither clean nor failed"
    )
    after_wipe: bool = Field(description="Its failure, or a clean one's settling, came after the pull was decided")
    failures: int = Field(description="Failure rows, charged or not")
    measured: float | None = Field(
        description="Players soaking, casts completed, or ms an enemy kept the aura; null for other rules"
    )
    started: int | None = Field(description="Casts begun, for cast rules")
    damage: int = Field(description="Damage its hits did")
    hit: list[int] = Field(description="Actor IDs of the players hit")
    players: list[BossReading] = Field(description="Players charged, and players with a measured number or distance")


class BossTally(BaseModel):
    """One player's figures for one mechanic over the night's ready pulls."""

    actor_id: int
    failures: int = Field(description="Failures charged to them before their pull was decided")
    failures_after_wipe: int = Field(description=f"Failures charged to them {_AFTER}")
    damage_taken: int = Field(description="The mechanic's damage to them before the pull was decided")
    damage_taken_after_wipe: int = Field(description=f"The mechanic's damage to them {_AFTER}")
    failed_damage: int = Field(description="Damage of the hits that are their failures, before the pull was decided")
    failed_damage_after_wipe: int = Field(description=f"Damage of the hits that are their failures, {_AFTER}")
    chances: int | None = Field(
        description="Occurrences they could have failed, before the pull was decided; null where the log can't say"
    )
    chances_after_wipe: int | None = Field(description=f"Occurrences they could have failed {_AFTER}")
    failed_chances: int | None = Field(description="Of `chances`, those they failed; null with it")
    failed_chances_after_wipe: int | None = Field(description="Of `chances_after_wipe`, those they failed")


class BossMechanic(BaseModel):
    mechanic_id: str
    name: str
    kind: str = Field(description="The encounter file's kind (avoidable, soak, dispel and so on)")
    rule: str = Field(description="The failure rule's type")
    basis: Literal["all", "failures_only"] = Field(
        description="`failures_only`: the log records an occurrence only when somebody got it wrong, so no `N of M`"
    )
    charges: bool = Field(description="Whether the rule charges a player")
    wipes_failed: int = Field(description="Wipes with a failure before the pull was decided")
    wipes_failed_after_wipe: int = Field(description="Other wipes, with failures only after it was decided")
    kills_failed: int = Field(description="Kills with a failure")
    occurrences_judged: int = Field(description="Clean and failed occurrences before their pull was decided")
    occurrences_judged_after_wipe: int = Field(description=f"Clean and failed occurrences {_AFTER}")
    occurrences_failed: int = Field(description="Failed occurrences before their pull was decided")
    occurrences_failed_after_wipe: int = Field(description=f"Failed occurrences {_AFTER}")
    summary: list[Sentence] = Field(
        description="How it went over the night's ready pulls, in words; empty when none is ready"
    )
    occurrences: list[BossOccurrence] = Field(description="By pull, then time")
    players: list[BossTally] = Field(description="Every player hit, charged or able to fail it, by actor ID")


class BossMechanics(BaseModel):
    """One encounter and difficulty of a report: every mechanic with a failure rule, over its pulls."""

    encounter_id: int
    encounter_name: str
    difficulty: int
    difficulty_name: DifficultyName | None
    pulls: list[BossPull] = Field(description="In time order; figures cover those whose `state` is `ready`")
    players: list[BossPlayer] = Field(description="The players of the ready pulls, by actor ID")
    mechanics: list[BossMechanic] = Field(
        description="In the encounter file's order; empty when the encounter has no file"
    )
