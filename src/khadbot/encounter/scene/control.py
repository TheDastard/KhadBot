"""
encounter/scene/control.py

Crowd control on players who were turned against the raid. The game lets a player put crowd control on another only
while that one is hostile, so a crowd-control aura that one of the raid put on another of the pull's players marks
such a moment, on any boss. The auras are the utility cooldowns with a crowd-control role and the replay list's
``control`` entries. An application that ended in the millisecond it landed held nobody and is left out.
"""

from __future__ import annotations

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.annotate import type_is
from khadbot.encounter.config_files import ReplayControlEffect
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource

CONTROL_VERSION = 1  # part of the scene's ETag: raise it when the same rows give another answer

# The utility roles that hold an enemy; the others help an ally.
_CONTROL_ROLES: frozenset[str] = frozenset({"stun", "incapacitate", "knockback", "grip", "root", "slow"})


class SceneControl(BaseModel):
    """One crowd-control aura on a player, for as long as it held."""

    event_ref: Ref = Field(description="Evidence ref of the aura's application")
    t_ms: int = Field(description="The same as `start_ms`")
    ability_id: int = Field(description="The aura")
    player_id: int = Field(description="Who was held")
    by: int | None = Field(description="The player who held them, a pet's owner for a pet; null if unknown")
    effect: ReplayControlEffect
    start_ms: int = Field(description="ms from fight start")
    end_ms: int = Field(description="ms from fight start: when the aura left, or the pull's end")


def _effects(src: SceneSource) -> dict[int, ReplayControlEffect]:
    """Each crowd-control aura ID and what it does."""
    out: dict[int, ReplayControlEffect] = {}
    for registry in src.cooldowns:
        for entry in registry.cooldowns:
            if entry.role in _CONTROL_ROLES:
                for spell in (entry.spell_id, *entry.cast_spell_ids, *entry.aura_spell_ids):
                    out[spell] = entry.role  # type: ignore[assignment]
    out.update({e.spell_id: e.effect for e in src.replay_utility.control})
    return out


def build_control(src: SceneSource) -> tuple[list[SceneControl], list[SceneGap]]:
    """The pull's crowd control on its players in the order applied, and the gap when debuff rows were cut short."""
    effects = _effects(src)
    rows = (
        src.events.filter(
            type_is("applydebuff", "removedebuff")
            & pl.col("target_id").is_in(src.pull.friendly_player_ids)
            & pl.col("ability_id").is_in(list(effects))
        )
        .sort("seq")
        .select("seq", "t_ms", "type", "source_id", "source_friendly", "target_id", "ability_id")
    )
    open_: dict[tuple[int, int], tuple[int, int, int | None]] = {}  # (player, aura) -> (seq, start, by)
    spans: list[tuple[int, int, int, int, int, int | None]] = []  # (seq, start, end, player, aura, by)
    for seq, t, kind, source, friendly, target, aura in rows.iter_rows():
        key = (target, aura)
        if kind == "removedebuff":
            if key in open_:
                first, start, by = open_.pop(key)
                spans.append((first, start, t, target, aura, by))
        elif friendly and source != target and src.player_behind(source) != target:
            open_.setdefault(key, (seq, t, src.player_behind(source)))
    spans += [(seq, start, src.pull.duration_ms, p, aura, by) for (p, aura), (seq, start, by) in open_.items()]
    out = [
        SceneControl(
            event_ref=make_ref(src.pull.pull_key, "event", seq),
            t_ms=start,
            ability_id=aura,
            player_id=player,
            by=by,
            effect=effects[aura],
            start_ms=start,
            end_ms=end,
        )
        for seq, start, end, player, aura, by in sorted(spans)
        if end > start
    ]
    cut = "Debuffs" in src.truncated
    return out, [SceneGap(section="control", reason="truncated", partial=bool(out))] if cut else []


__all__ = ["CONTROL_VERSION", "SceneControl", "build_control"]
