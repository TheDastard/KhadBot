"""
api/schemas/positions.py

One pull's positions, health and encounter debuffs for the replay: ``GET /v1/reports/{code}/pulls/{fight}/positions``.

Positions are world yards (``encounter.analysis.positions.to_world``): WCL's map units never reach a client. Every
series is columnar (parallel arrays), because a long pull holds tens of thousands of samples.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from khadbot.encounter.analysis.debuff_ends import DebuffOutcome


class PositionActor(BaseModel):
    """A unit that has a track or, for a player, an encounter debuff."""

    id: int = Field(description="WCL actor ID")
    instance: int | None = Field(description="Instance number of an NPC that shares its actor ID; null otherwise")
    name: str
    kind: Literal["player", "npc"]
    class_name: str | None = Field(description="A player's class as WCL names it (Warrior, DeathKnight); null for NPCs")
    role: Literal["tank", "healer", "damage"] | None = Field(
        default=None,
        description="A player's role from their specialization in this pull (the game client's specialization "
        "table); null for NPCs, a player with no recorded build, or a specialization the registry doesn't list",
    )
    boss: bool = Field(
        default=False, description="True for an NPC the log names as the encounter's boss (WCL subType Boss)"
    )
    game_id: int | None = Field(
        default=None, description="An NPC's game ID, the key of `GET /v1/art/npcs`; null for players"
    )
    death_ms: list[int] = Field(
        default_factory=list,
        description="An NPC's recorded deaths, ms from fight start, ascending; empty for players (the timeline has "
        "theirs) and for an NPC with no recorded death",
    )
    gone_ms: int | None = Field(
        default=None,
        description="When an NPC that left the pull without dying was last heard of, ms from fight start. Null for "
        "players, for an NPC that died, and for one still heard of near the pull's end",
    )


class PositionTrack(BaseModel):
    """One unit's samples, oldest first, in parallel arrays."""

    actor_id: int
    instance: int | None
    t_ms: list[int] = Field(description="ms from fight start")
    x: list[float] = Field(description="World X, yards (north), one decimal")
    y: list[float] = Field(description="World Y, yards (west), one decimal")
    uimap_id: list[int] = Field(description="The UI map (floor) each sample is on; a sample on map 0 is never listed")


class HealthSeries(BaseModel):
    """One unit's health, oldest first, at most one point a second."""

    actor_id: int
    instance: int | None
    t_ms: list[int] = Field(description="ms from fight start")
    pct: list[float] = Field(description="Health after the event, percent, 0 to 100, one decimal")


class StackPoint(BaseModel):
    t_ms: int = Field(description="ms from fight start")
    n: int = Field(description="Stacks from this moment")


class DebuffInterval(BaseModel):
    """One application of an encounter debuff on a player, from its apply to its removal."""

    ability_id: int
    mechanic_id: str = Field(description="The encounter file's mechanic that lists the ability")
    start_ms: int = Field(description="ms from fight start; 0 when the debuff was already up at the pull")
    end_ms: int = Field(description="ms from fight start; the pull's end when it was never removed")
    stacks: list[StackPoint] = Field(description="The stack count at the apply and at each stack change")
    reapplied_ms: int | None = Field(
        description="ms from fight start: when a stack or a refresh first renewed it; null if none did. From then on its "
        "normal length no longer says when it ends"
    )
    outcome: DebuffOutcome = Field(
        description="How it ended, which isn't known before `end_ms`. `dispelled`; `carrier_died`; `pull_ended`; "
        "`reapplied` (put straight on again); `early`: gone before its normal length, and the log doesn't say why; "
        "`not_dispelled`: it ran its length though a dispel could have taken it off; `ran_out`: it ran its length; "
        "`unknown`: the length isn't known, or rows that could explain the end weren't loaded"
    )


class PlayerDebuffs(BaseModel):
    actor_id: int
    intervals: list[DebuffInterval] = Field(description="Start order")


class PullPositions(BaseModel):
    """Positions, health and encounter debuffs for one pull, in world yards."""

    pull_key: str
    positions_hash: str = Field(description="Hash of the pull's stored position table; the ETag carries it")
    uimap_ids: list[int] = Field(description="The floors the pull's samples are on, ascending")
    actors: list[PositionActor]
    tracks: list[PositionTrack] = Field(
        description="One per actor with samples, thinned to one sample per 200 ms at most (always the first on a new floor)"
    )
    health: list[HealthSeries]
    debuffs: list[PlayerDebuffs] = Field(
        description="Only debuffs on players whose ability a mechanic of the pull's encounter file lists"
    )
