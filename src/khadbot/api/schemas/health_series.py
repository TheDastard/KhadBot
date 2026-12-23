"""
api/schemas/health_series.py

The players' health in one pull: ``GET /v1/reports/{code}/pulls/{fight}/health``. (``schemas/health.py`` is the
server's own health.)
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, RootModel


class RaidHealth(BaseModel):
    """The raid's health for each second of the pull, in parallel arrays: index 0 is the first second."""

    kind: Literal["raid"]
    pull_key: str
    players: int = Field(description="Players in the pull")
    avg_pct: list[float | None] = Field(
        description="Average health, percent, from each player's lowest reading in the second; the dead count as 0. A "
        "living player with no reading keeps their last one; one with none yet is left out, and null means no "
        "player's health is known"
    )
    alive: list[int] = Field(description="Players alive at the end of the second")


class HealthReadings(BaseModel):
    """One player's every reading in a window, oldest first, in parallel arrays."""

    kind: Literal["readings"]
    pull_key: str
    actor_id: int
    name: str
    t_ms: list[int] = Field(description="ms from fight start")
    pct: list[float] = Field(description="Health after the hit or heal, percent, 0 to 100, one decimal")
    refs: list[str] = Field(description="The event ref of each reading's row")


class PlayerHealthLow(BaseModel):
    """One player's lowest health in a window."""

    actor_id: int
    name: str
    pct: float | None = Field(
        description="Percent, 0 to 100; 0 when dead. Null when the log shows no health for them yet"
    )
    t_ms: int | None = Field(
        description="When, ms from fight start: the death for one who died in the window; before the window when they "
        "had no reading in it, so this is their last one; null for a player dead throughout"
    )
    ref: str | None = Field(description="The event ref of that reading's or death's row")
    dead: bool = Field(description="Died in the window, or was dead throughout it")


class HealthLows(BaseModel):
    """Every player's lowest health in a window, lowest first, unknown last."""

    kind: Literal["lows"]
    pull_key: str
    t_from_ms: int
    t_to_ms: int
    players: list[PlayerHealthLow]


PullHealthUnion = Annotated[RaidHealth | HealthReadings | HealthLows, Field(discriminator="kind")]


class PullHealth(RootModel[PullHealthUnion]):
    """One of the three reads of a pull's health; ``kind`` says which."""
