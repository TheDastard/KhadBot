"""
encounter/scene/drops.py

Where a debuff that leaves something behind ended on its carrier. Which debuffs do, and what sets it off, is the
encounter file's ``replay`` block (``then.effect: drop`` and ``then.when``), and how it ended is ``analysis.debuff_ends``.

- A dispelled one is a drop when ``when`` has ``dispel``.
- One its carrier's death ended gives none: the log can't show whether it dropped. Nor does one the pull's end did.
- Any other removal, one before the debuff's normal length included, is a drop when ``when`` has ``expiry``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from khadbot.encounter.analysis.debuff_ends import debuff_ends
from khadbot.encounter.analysis.debuffs import DebuffSpan, debuff_spans
from khadbot.encounter.annotate.failures import BLAME_POSITION_MAX_AGE_MS
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource, Spot
from khadbot.encounter.scene.places import samples_at, spot

DROPS_VERSION = 1  # part of the scene's ETag: raise it when the same rows give another answer


class SceneDrop(BaseModel):
    """One debuff that ended and left something behind."""

    event_ref: Ref = Field(description="Evidence ref of the debuff's removal")
    t_ms: int = Field(description="ms from fight start")
    player_id: int = Field(description="Actor ID of the player who carried it")
    ability_id: int = Field(description="The debuff; its `drop` is in `mechanics.debuffs`")
    mechanic_id: str
    by: Literal["expiry", "dispel"] = Field(description="What ended it: `expiry` is any removal no dispel explains")
    at: Spot | None = Field(description="Where the carrier stood; null when the log placed them too long before")


def build_drops(src: SceneSource) -> tuple[list[SceneDrop], list[SceneGap]]:
    """The pull's drops by player, then time."""
    rules = {i: d for i, d in src.replay.debuffs.items() if d.then is not None and d.then.effect == "drop"}
    found: list[tuple[DebuffSpan, int, Literal["expiry", "dispel"]]] = []  # the span, its removal's seq and by what
    if rules:
        spans = debuff_spans(src.events, src.pull.friendly_player_ids, rules, src.pull.duration_ms)
        # Only what the log shows ending it is read, so rows that weren't loaded change nothing here.
        ends = debuff_ends(src.events, spans, rules, src.pull.duration_ms, recorded=True)
        for span, end in zip(spans, ends, strict=True):
            if span.end_seq is None or end.outcome in ("carrier_died", "pull_ended"):
                continue
            by: Literal["expiry", "dispel"] = "dispel" if end.outcome == "dispelled" else "expiry"
            then = rules[span.ability_id].then
            assert then is not None  # filtered above
            if by in then.when:
                found.append((span, span.end_seq, by))
    places = samples_at(src, {(span.player_id, span.end_ms) for span, _, _ in found}, BLAME_POSITION_MAX_AGE_MS)
    out = [
        SceneDrop(
            event_ref=make_ref(src.pull.pull_key, "event", seq),
            t_ms=span.end_ms,
            player_id=span.player_id,
            ability_id=span.ability_id,
            mechanic_id=rules[span.ability_id].mechanic_id,
            by=by,
            at=spot(places.get((span.player_id, span.end_ms))),
        )
        for span, seq, by in found
    ]
    return out, src.cut_short("drops", ("Debuffs", "Dispels", "Deaths"), out)


__all__ = ["DROPS_VERSION", "SceneDrop", "build_drops"]
