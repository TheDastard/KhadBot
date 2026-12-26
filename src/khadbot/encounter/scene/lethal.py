"""
encounter/scene/lethal.py

Each stack count a player held near the one that kills or bursts (``replay.debuffs[].stack_limit``), with which of the two
it is. A debuff without a limit gives nothing. The bursts themselves are ``stack_bursts``.

A count is near from the larger of 2 and a fifth of the limit below it (``shown_from``), so a small stack warns two
ahead and a large one a fifth ahead.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from khadbot.encounter.analysis.debuffs import Stack, debuff_spans
from khadbot.encounter.config_files import ReplayLimitOutcome
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource

LETHAL_VERSION = 2  # part of the scene's ETag: raise it when the same rows give another answer


class SceneLethal(BaseModel):
    """One stack count near the debuff's limit, for as long as a player held it."""

    event_ref: Ref = Field(description="Evidence ref of the row that set the count")
    player_id: int = Field(description="Actor ID of the player")
    ability_id: int = Field(description="The debuff")
    mechanic_id: str
    stacks: int
    limit: int = Field(description="The count a player can't hold: the stack that would make it brings the outcome")
    outcome: ReplayLimitOutcome = Field(
        description="What that stack does. `kills` the player; `bursts`: it takes the stacks and hits the player, who "
        "can live, so it isn't lethal"
    )
    verified: bool = Field(description="A person has checked the limit")
    start_ms: int = Field(description="ms from fight start")
    end_ms: int = Field(description="ms from fight start; equal to `start_ms` when it was gone at once")


def shown_from(limit: int) -> int:
    """The lowest count worth a warning when the limit is ``limit`` stacks."""
    return max(1, limit - max(2, limit // 5))


def _settled(stacks: list[Stack]) -> list[Stack]:
    """The last count of each moment: several stacks can be gained in one."""
    return [s for i, s in enumerate(stacks) if i + 1 == len(stacks) or stacks[i + 1].t_ms != s.t_ms]


def build_lethal(src: SceneSource) -> tuple[list[SceneLethal], list[SceneGap]]:
    """The pull's counts near a limit, by player, then time."""
    limits = {i: d for i, d in src.replay.debuffs.items() if d.stack_limit is not None}
    out: list[SceneLethal] = []
    for span in debuff_spans(src.events, src.pull.friendly_player_ids, limits, src.pull.duration_ms):
        debuff = limits[span.ability_id]
        at = debuff.stack_limit
        assert at is not None  # filtered above
        steps = _settled(span.stacks)
        for i, step in enumerate(steps):
            if step.n >= shown_from(at.stacks):
                out.append(
                    SceneLethal(
                        event_ref=make_ref(src.pull.pull_key, "event", step.seq),
                        player_id=span.player_id,
                        ability_id=span.ability_id,
                        mechanic_id=debuff.mechanic_id,
                        stacks=step.n,
                        limit=at.stacks,
                        outcome=at.outcome,
                        verified=at.verified,
                        start_ms=step.t_ms,
                        end_ms=steps[i + 1].t_ms if i + 1 < len(steps) else span.end_ms,
                    )
                )
    return out, src.cut_short("lethal", ("Debuffs",), out)


__all__ = ["LETHAL_VERSION", "SceneLethal", "build_lethal", "shown_from"]
