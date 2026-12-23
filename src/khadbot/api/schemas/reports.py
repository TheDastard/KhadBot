"""
api/schemas/reports.py

Reports and their loaded pulls: ``GET /v1/reports`` and ``GET /v1/reports/{code}``.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from khadbot.api.schemas.common import Coverage, DifficultyName, Outcome
from khadbot.api.schemas.night_mechanics import NightState, PullCauseBrief, PullFirstDeath


class GroupInfo(BaseModel):
    """One encounter and difficulty within a report."""

    encounter_id: int
    encounter_name: str
    difficulty: int | None  # WCL difficulty code
    difficulty_name: DifficultyName | None
    pulls: int


class ReportInfo(BaseModel):
    code: str
    title: str | None  # from the cached report metadata, when present
    pulls: int
    groups: list[GroupInfo]  # in the order first pulled
    access_stale: bool = Field(
        default=False,
        description="True when your access to the report has not been checked with Warcraft Logs within its "
        "re-check age: opening it checks again, and it leaves the list if you can no longer read it",
    )


class ReportList(BaseModel):
    reports: list[ReportInfo]
    truncated: bool
    total: int


class PullSummary(BaseModel):
    """
    One pull in a report group. Its fields are in the record its ``ref`` (a ``pull`` ref) resolves to, apart from
    ``first_death``, which has its own ref, and ``cause``, which the pull's story words.
    """

    fight: int
    ordinal: int  # 1-based among every pull of the encounter and difficulty in the report (as the lookup numbers it)
    label: str  # "P<ordinal>": a display label only; URLs use ``fight``
    outcome: Outcome
    duration_ms: int
    boss_pct: float | None  # fight progress, 0-100
    boss_hp_pct: float | None  # boss health, 0-100
    phase_reached: str | None
    deaths: int
    deaths_before_cutoff: int
    coverage: Coverage
    anomalies: list[str]
    ref: str
    first_death: PullFirstDeath | None = Field(description="The earliest death; null when nobody died")
    cause: PullCauseBrief | None = Field(
        description="What ended the pull, as its story says; null unless `cause_state` is `ready`. A wipe with no clear "
        "cause is `ready` and says so in `short`"
    )
    cause_state: NightState = Field(
        description="`ready`: `cause` is current; `pending`: not worked out yet; `stale`: worked out under rules, an "
        "encounter file or registries that have since changed"
    )


class ReportGroup(BaseModel):
    encounter_id: int
    encounter_name: str
    difficulty: int | None
    difficulty_name: DifficultyName | None
    pulls: list[PullSummary]  # time order
    truncated: bool
    total: int


class ReportDetail(BaseModel):
    code: str
    title: str | None
    groups: list[ReportGroup]  # in the order first pulled
    truncated: bool
    total: int
