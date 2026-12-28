"""
encounter/scene/dispels.py

Every dispel of an aura on one of the pull's players, from the same rows the timeline's dispels come from
(``analysis/dispels.py``), each with how long the aura had been on (``analysis/debuff_ends.py``). The log writes one row
per aura removed, and one per copy when a player had it twice, which counts once. Rows with the same dispelling actor
and spell within ``SAME_CAST_MS`` of the first are one cast's; when they are ``JOINED_FROM`` or more, they are one event.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from khadbot.encounter.analysis.debuff_ends import (
    SAME_CAST_MS,
    DispelRow,
    applied_ms,
    dispel_rows,
    dispelled_spans,
)
from khadbot.encounter.analysis.debuffs import debuff_spans
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource

DISPELS_VERSION = 2  # part of the scene's ETag: raise it when the same rows give another answer

JOINED_FROM = 3  # a cast that removes this many auras is one event; fewer are one event each


class DispelRemoved(BaseModel):
    """One aura a dispel took off a player."""

    event_ref: Ref = Field(description="Evidence ref of this aura's removal")
    player_id: int
    aura_id: int
    mechanic_id: str | None = Field(description="The encounter file's mechanic that lists the aura")
    on_ms: int | None = Field(
        description="How long the player had had it at the dispel's `t_ms`, in ms; null when the log doesn't show the "
        "debuff going on or off, as when a buff was purged off a player turned against the raid"
    )


class SceneDispel(BaseModel):
    """One cast's removal of one aura, or of three or more."""

    event_ref: Ref = Field(description="Evidence ref of the first aura removed")
    t_ms: int = Field(description="ms from fight start")
    ability_id: int = Field(description="The dispelling spell, as the log names it")
    by: int | None = Field(description="The player who dispelled, a pet's owner for a pet; null if unknown")
    removed: list[DispelRemoved] = Field(description="In log order; three or more, or exactly one")


def _applied(src: SceneSource, rows: list[DispelRow]) -> dict[int, int | None]:
    """When each aura went on, by its dispel's ``seq``, for those the log shows going on and off."""
    spans = debuff_spans(src.events, src.pull.friendly_player_ids, {r.aura for r in rows}, src.pull.duration_ms)
    return {seq: applied_ms(span) for seq, span in dispelled_spans(rows, spans).items()}


def _casts(rows: list[DispelRow]) -> list[list[DispelRow]]:
    """``rows`` in events: one cast's rows together when they are ``JOINED_FROM`` or more, else one row each."""
    casts: list[list[DispelRow]] = []
    latest: dict[tuple[int | None, int], list[DispelRow]] = {}
    for row in rows:
        cast = latest.get((row.source, row.spell))
        if cast is None or row.t_ms - cast[0].t_ms > SAME_CAST_MS:
            latest[(row.source, row.spell)] = cast = []
            casts.append(cast)
        cast.append(row)
    events = [group for cast in casts for group in ([cast] if len(cast) >= JOINED_FROM else [[r] for r in cast])]
    return sorted(events, key=lambda group: group[0].seq)


def build_dispels(src: SceneSource) -> tuple[list[SceneDispel], list[SceneGap]]:
    """The pull's dispels in log order, and the gap when their rows were cut short."""

    def ref(row: DispelRow) -> Ref:
        return make_ref(src.pull.pull_key, "event", row.seq)

    rows = [r for r in dispel_rows(src.events) if src.is_player(r.target)]
    applied = _applied(src, rows)

    def on_ms(row: DispelRow, t_ms: int) -> int | None:
        on = applied.get(row.seq)
        return None if on is None else max(0, t_ms - on)

    out = [
        SceneDispel(
            event_ref=ref(cast[0]),
            t_ms=cast[0].t_ms,
            ability_id=cast[0].spell,
            by=src.player_behind(cast[0].source),
            removed=[
                DispelRemoved(
                    event_ref=ref(r),
                    player_id=r.target,
                    aura_id=r.aura,
                    mechanic_id=src.mechanic_of.get(r.aura),
                    on_ms=on_ms(r, cast[0].t_ms),
                )
                for r in cast
            ],
        )
        for cast in _casts(rows)
    ]
    cut = "Dispels" in src.truncated
    return out, [SceneGap(section="dispels", reason="truncated", partial=bool(out))] if cut else []


__all__ = ["DISPELS_VERSION", "DispelRemoved", "SceneDispel", "build_dispels"]
