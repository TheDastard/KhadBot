"""
encounter/scene/dispels.py

Every dispel of an aura on one of the pull's players, from the same rows the timeline's dispels come from
(``analysis/dispels.py``). The log writes one row per aura removed. Rows with the same dispelling actor and spell
within ``SAME_CAST_MS`` of the first are one cast's; when they are ``JOINED_FROM`` or more, they are one event.
"""

from __future__ import annotations

from typing import NamedTuple

from pydantic import BaseModel, Field

from khadbot.encounter.analysis.dispels import friendly_dispel_rows
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource

DISPELS_VERSION = 1  # part of the scene's ETag: raise it when the same rows give another answer

SAME_CAST_MS = 200  # one cast's rows share a millisecond but for a few, the widest by 70 ms
JOINED_FROM = 3  # a cast that removes this many auras is one event; fewer are one event each


class DispelRemoved(BaseModel):
    """One aura a dispel took off a player."""

    event_ref: Ref = Field(description="Evidence ref of this aura's removal")
    player_id: int
    aura_id: int
    mechanic_id: str | None = Field(description="The encounter file's mechanic that lists the aura")


class SceneDispel(BaseModel):
    """One cast's removal of one aura, or of three or more."""

    event_ref: Ref = Field(description="Evidence ref of the first aura removed")
    t_ms: int = Field(description="ms from fight start")
    ability_id: int = Field(description="The dispelling spell, as the log names it")
    by: int | None = Field(description="The player who dispelled, a pet's owner for a pet; null if unknown")
    removed: list[DispelRemoved] = Field(description="In log order; three or more, or exactly one")


class _Row(NamedTuple):
    seq: int
    t: int
    source: int | None
    target: int
    spell: int
    aura: int


def _rows(src: SceneSource) -> list[_Row]:
    rows = friendly_dispel_rows(src.events).select(
        "seq", "t_ms", "source_id", "target_id", "ability_id", "extra_ability_id"
    )
    return [_Row(*r) for r in rows.iter_rows() if src.is_player(r[3])]


def _casts(rows: list[_Row]) -> list[list[_Row]]:
    """``rows`` in events: one cast's rows together when they are ``JOINED_FROM`` or more, else one row each."""
    casts: list[list[_Row]] = []
    latest: dict[tuple[int | None, int], list[_Row]] = {}
    for row in rows:
        cast = latest.get((row.source, row.spell))
        if cast is None or row.t - cast[0].t > SAME_CAST_MS:
            latest[(row.source, row.spell)] = cast = []
            casts.append(cast)
        cast.append(row)
    events = [group for cast in casts for group in ([cast] if len(cast) >= JOINED_FROM else [[r] for r in cast])]
    return sorted(events, key=lambda group: group[0].seq)


def build_dispels(src: SceneSource) -> tuple[list[SceneDispel], list[SceneGap]]:
    """The pull's dispels in log order, and the gap when their rows were cut short."""

    def ref(row: _Row) -> Ref:
        return make_ref(src.pull.pull_key, "event", row.seq)

    out = [
        SceneDispel(
            event_ref=ref(cast[0]),
            t_ms=cast[0].t,
            ability_id=cast[0].spell,
            by=src.player_behind(cast[0].source),
            removed=[
                DispelRemoved(
                    event_ref=ref(r), player_id=r.target, aura_id=r.aura, mechanic_id=src.mechanic_of.get(r.aura)
                )
                for r in cast
            ],
        )
        for cast in _casts(_rows(src))
    ]
    cut = "Dispels" in src.truncated
    return out, [SceneGap(section="dispels", reason="truncated", partial=bool(out))] if cut else []


__all__ = ["DISPELS_VERSION", "DispelRemoved", "SceneDispel", "build_dispels"]
