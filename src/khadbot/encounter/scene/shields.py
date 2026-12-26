"""
encounter/scene/shields.py

The buffs on enemies the encounter file names for the replay (``mechanics.enemy_buffs``): shields, enrages and the
like, each from its apply to its removal.

Enemy buffs are a request of their own that older pulls lack. A pull has them when an NPC has a buff row or its fetch
manifest names the request; rows alone miss a pull where no enemy gained a buff. Without either the section reports
``not_recorded``, so that empty means none.
"""

from __future__ import annotations

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.annotate.burns import aura_spans
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource, Unit

SHIELDS_VERSION = 1  # part of the scene's ETag: raise it when the same rows give another answer

_SPEC = "Buffs-Enemies"


class SceneShield(BaseModel):
    """One buff on one enemy, from its apply to its removal."""

    event_ref: Ref = Field(description="Evidence ref of the apply; of the removal for a buff already up at the pull")
    unit: Unit
    ability_id: int = Field(description="The buff; its kind and label are in `mechanics.enemy_buffs`")
    mechanic_id: str
    start_ms: int = Field(description="ms from fight start; 0 when it was already up at the pull")
    end_ms: int | None = Field(description="ms from fight start; null when it was never removed")


def build_shields(src: SceneSource) -> tuple[list[SceneShield], list[SceneGap]]:
    """The pull's enemy buffs in start order."""
    npcs = {a for a in src.actors if src.is_npc(a)}
    rows = src.events.filter(
        (pl.col("data_type") == "Buffs") & ~pl.col("target_friendly") & pl.col("target_id").is_in(list(npcs))
    )
    recorded = _SPEC in src.fetched or rows.height > 0
    buffs = src.replay.enemy_buffs
    rows = rows.filter(pl.col("ability_id").is_in(list(buffs))).with_columns(pl.col("target_instance").fill_null(1))
    at = {
        seq: (kind, target, instance, ability)
        for seq, kind, target, instance, ability in rows.select(
            "seq", pl.col("type").cast(pl.Utf8), "target_id", "target_instance", "ability_id"
        ).iter_rows()
    }
    out: list[SceneShield] = []
    for span in aura_spans(rows, list(buffs), src.pull.duration_ms, npcs):
        _, target, instance, ability = at[span.seqs[0]]
        removed = at[span.seqs[-1]][0].startswith("remove")
        out.append(
            SceneShield(
                event_ref=make_ref(src.pull.pull_key, "event", span.seqs[0]),
                unit=src.unit(target, instance),
                ability_id=ability,
                mechanic_id=buffs[ability].mechanic_id,
                start_ms=span.start_ms,
                end_ms=span.end_ms if removed else None,
            )
        )
    gaps = src.cut_short("shields", (_SPEC,), out)
    if not gaps and not recorded:
        gaps = [SceneGap(section="shields", reason="not_recorded", partial=False)]
    return out, gaps


__all__ = ["SHIELDS_VERSION", "SceneShield", "build_shields"]
