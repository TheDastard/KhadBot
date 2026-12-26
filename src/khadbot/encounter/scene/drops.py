"""
encounter/scene/drops.py

Where a debuff that leaves something behind ended on its carrier. Which debuffs do, and what sets it off, is the
encounter file's ``replay`` block (``then.effect: drop`` and ``then.when``).

- A removal within ``DISPEL_MATCH_MS`` of a dispel of that aura was dispelled: a drop when ``when`` has ``dispel``.
- A removal within ``AURA_REMOVED_BY_MS`` of the carrier's death gives none: the log can't show whether it dropped.
- Any other removal, one before the debuff's normal length included, is a drop when ``when`` has ``expiry``.
- A debuff still on when the pull ended gives none.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Literal

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.debuffs import DebuffSpan, debuff_spans
from khadbot.encounter.analysis.dispels import friendly_dispel_rows
from khadbot.encounter.annotate import type_is
from khadbot.encounter.annotate.failures import AURA_REMOVED_BY_MS, BLAME_POSITION_MAX_AGE_MS
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource, Spot
from khadbot.encounter.scene.places import samples_at, spot

DROPS_VERSION = 1  # part of the scene's ETag: raise it when the same rows give another answer

DISPEL_MATCH_MS = 100  # a dispel and the removal it causes are logged this close together


class SceneDrop(BaseModel):
    """One debuff that ended and left something behind."""

    event_ref: Ref = Field(description="Evidence ref of the debuff's removal")
    t_ms: int = Field(description="ms from fight start")
    player_id: int = Field(description="Actor ID of the player who carried it")
    ability_id: int = Field(description="The debuff; its `drop` is in `mechanics.debuffs`")
    mechanic_id: str
    by: Literal["expiry", "dispel"] = Field(description="What ended it: `expiry` is any removal no dispel explains")
    at: Spot | None = Field(description="Where the carrier stood; null when the log placed them too long before")


def _times(src: SceneSource, rows: pl.DataFrame, *keys: str) -> dict[tuple[int, ...], list[int]]:
    out: dict[tuple[int, ...], list[int]] = defaultdict(list)
    for t, *key in rows.select("t_ms", *keys).iter_rows():
        out[tuple(key)].append(t)
    return out


def build_drops(src: SceneSource) -> tuple[list[SceneDrop], list[SceneGap]]:
    """The pull's drops by player, then time."""
    rules = {i: d for i, d in src.replay.debuffs.items() if d.then is not None and d.then.effect == "drop"}
    found: list[tuple[DebuffSpan, int, Literal["expiry", "dispel"]]] = []  # the span, its removal's seq and by what
    if rules:
        players = src.pull.friendly_player_ids
        spans: list[DebuffSpan] = debuff_spans(src.events, players, rules, src.pull.duration_ms)
        dispelled = _times(
            src,
            friendly_dispel_rows(src.events).filter(pl.col("extra_ability_id").is_in(list(rules))),
            "target_id",
            "extra_ability_id",
        )
        died = _times(
            src,
            src.events.filter(type_is("death") & (pl.col("data_type") == "Deaths")),
            "target_id",
        )
        for span in spans:
            if span.end_seq is None:
                continue
            end, player, ability = span.end_ms, span.player_id, span.ability_id
            rule = rules[ability]
            assert rule.then is not None  # filtered above
            by: Literal["expiry", "dispel"] = "expiry"
            if any(abs(end - t) <= DISPEL_MATCH_MS for t in dispelled.get((player, ability), ())):
                by = "dispel"
            elif any(abs(end - t) <= AURA_REMOVED_BY_MS for t in died.get((player,), ())):
                continue
            if by in rule.then.when:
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
