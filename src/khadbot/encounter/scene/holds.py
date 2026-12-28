"""
encounter/scene/holds.py

Who each boss was attacking, from the pull's aggro spans (``analysis.aggro``): a melee swing names its target and a
taunt hands the boss over. A hold says who had it, and whether it began with a tank swap. A swap is normal: nothing
here calls one a mistake.

- Bosses are the report's ``boss`` actors. A span on anything but one of the pull's players (a pet, a totem) is left
  out, as is one with no length.
- A span doesn't end at its holder's death, only at the boss's next swing or taunt, or when the boss goes quiet.
- A swap is a hold that takes the boss from another player's, listed hold that ran to within ``SWAP_GAP_MS`` of it.
  After a longer quiet the boss only picks somebody. Both rows are in by the hold's start, so it is known then.
"""

from __future__ import annotations

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.aggro import bands_of
from khadbot.encounter.annotate import aggro_events
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource, Unit

HOLDS_VERSION = 2  # part of the scene's ETag: raise it when the same rows give another answer

SWAP_GAP_MS = 2000


class SceneHold(BaseModel):
    """One span of a boss attacking one player."""

    event_ref: Ref = Field(description="Evidence ref of the swing or taunt that began it")
    boss: Unit
    player_id: int = Field(description="Actor ID of the player the boss was attacking")
    start_ms: int = Field(description="ms from fight start")
    end_ms: int = Field(description="ms from fight start")
    swapped_from: int | None = Field(
        description="Actor ID of the player the boss left for this one: a tank swap, which is normal and never a "
        "mistake. A hold is one when the boss's last listed hold was another player's and ran to within 2 s of this "
        "one's start; null otherwise"
    )


def aggro_rows(src: SceneSource) -> pl.DataFrame:
    """The pull's ``aggro_events``, instances as WCL logged them."""
    return aggro_events(src.events)


def build_holds(src: SceneSource) -> tuple[list[SceneHold], list[SceneGap]]:
    """The pull's holds in start order."""
    bosses = {a.actor_id for a in src.actors.values() if a.kind == "boss"}
    # A boss's rows carry its instance number only sometimes, so a missing one is read as 1: one unit, one holder.
    rows = [
        (seq, t, npc, 1 if instance is None and npc in bosses else instance, player, kind)
        for seq, t, npc, instance, player, kind in src.shared(aggro_rows).iter_rows()
    ]
    began: dict[tuple[int, int, int | None, int], int] = {}
    for seq, t, npc, instance, player, _ in rows:
        began.setdefault((t, npc, instance, player), seq)
    out: list[SceneHold] = []
    last: dict[Unit, SceneHold] = {}
    for band in bands_of(rows, src.pull.duration_ms):
        if band.npc_id in bosses and src.is_player(band.player_id) and band.end_ms > band.start_ms:
            seq = began[(band.start_ms, band.npc_id, band.npc_instance, band.player_id)]
            boss = src.unit(band.npc_id, band.npc_instance)
            before = last.get(boss)
            swap = (
                before is not None
                and before.player_id != band.player_id
                and band.start_ms - before.end_ms <= SWAP_GAP_MS
            )
            last[boss] = SceneHold(
                event_ref=make_ref(src.pull.pull_key, "event", seq),
                boss=boss,
                player_id=band.player_id,
                start_ms=band.start_ms,
                end_ms=band.end_ms,
                swapped_from=before.player_id if before is not None and swap else None,
            )
            out.append(last[boss])
    return out, src.cut_short("holds", ("Threat",), out)


__all__ = ["HOLDS_VERSION", "SceneHold", "build_holds"]
