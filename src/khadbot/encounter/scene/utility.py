"""
encounter/scene/utility.py

Raid and ally utility worth announcing: each cast of a cooldown file's raid or external cooldown, and of the replay
list's ``announce`` entries. Personal cooldowns, enemy-side utility and an ally spell cast on the caster are left
out. A spell in the replay list's ``grips`` is in the ``grips`` section instead.
"""

from __future__ import annotations

from typing import Literal

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.annotate import type_is
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource, Unit

UTILITY_VERSION = 1  # part of the scene's ETag: raise it when the same rows give another answer

_Reach = Literal["raid", "ally"]


class SceneUtility(BaseModel):
    """One cast of a raid or ally utility spell."""

    event_ref: Ref = Field(description="Evidence ref of the cast")
    t_ms: int = Field(description="ms from fight start")
    ability_id: int
    by: int = Field(description="Actor ID of the player who cast it, a pet's owner for a pet")
    target: Unit | None = Field(description="The other player an ally spell was cast on; null for a raid spell")


def _announced(src: SceneSource) -> dict[int, _Reach]:
    """Each cast ID worth announcing, and whether it is for the raid or one ally."""
    out: dict[int, _Reach] = {}
    for registry in src.cooldowns:
        for cast_id, entry in registry.cast_ids().items():
            if entry.target == "raid":
                out[cast_id] = "raid"
            elif entry.target == "external":
                out[cast_id] = "ally"
    out.update({e.spell_id: e.target for e in src.replay_utility.announce})
    for grip in src.replay_utility.grips:
        out.pop(grip.spell_id, None)
    return out


def build_utility(src: SceneSource) -> tuple[list[SceneUtility], list[SceneGap]]:
    """The pull's utility casts in log order, and the gap when the casts were cut short."""
    reach = _announced(src)
    rows = (
        src.events.filter(
            type_is("cast")
            & (pl.col("data_type") == "Casts")
            & pl.col("ability_id").is_in(list(reach))
            & pl.col("source_id").is_not_null()
        )
        .sort("seq")
        .select("seq", "t_ms", "ability_id", "source_id", "target_id")
    )
    out: list[SceneUtility] = []
    for seq, t, ability, source, target in rows.iter_rows():
        by = src.player_behind(source)
        if by is None:
            continue
        ally: Unit | None = None
        if reach[ability] == "ally":
            if not src.is_player(target) or target == by:
                continue
            ally = Unit(actor_id=target, instance=None)
        out.append(
            SceneUtility(
                event_ref=make_ref(src.pull.pull_key, "event", seq), t_ms=t, ability_id=ability, by=by, target=ally
            )
        )
    cut = "Casts" in src.truncated
    return out, [SceneGap(section="utility", reason="truncated", partial=bool(out))] if cut else []


__all__ = ["UTILITY_VERSION", "SceneUtility", "build_utility"]
