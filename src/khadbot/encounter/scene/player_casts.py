"""
encounter/scene/player_casts.py

One player's casts with their targets, for the replay's followed player. Only rows of the Casts data type by that
player are read, so no aura of theirs can be in it (WEB-57). A pet's casts are not the player's.

- A ``begincast`` row starts a cast bar; the next ``cast`` row of the same ability before the player's next start
  finishes it. Loading doesn't fetch interrupts on players, so a cast stopped that way reads as not finished.
- An empowered spell logs ``empowerstart``, a ``cast`` row in the same millisecond, and ``empowerend`` at release.
- Every other ``cast`` row is an instant, as the log calls it, procs included. Rows of one ability in one millisecond
  are one cast.
"""

from __future__ import annotations

from typing import Literal, NamedTuple

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.units import first_instance
from khadbot.encounter.annotate import type_is
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneSource, Unit, UnplacedUnit

PLAYER_CASTS_VERSION = 1  # part of the route's ETag: raise it when the same rows give another answer

PlayerEnded = Literal["instant", "finished", "not_finished"]

_STARTS = ("begincast", "empowerstart")


class PlayerCast(BaseModel):
    """One of the player's casts."""

    event_ref: Ref = Field(description="Evidence ref of the cast's start, or of the instant")
    t_ms: int = Field(description="When it started, ms from fight start")
    ability_id: int
    end_ms: int | None = Field(
        description="When a cast with a cast time ended, ms from fight start. For `not_finished`, the player's next "
        "cast start or death, the last moment it can have been casting; null without either, and for an instant"
    )
    ended: PlayerEnded = Field(
        description="`instant` (no cast time); `finished`; `not_finished` (the log has no ending: cancelled, moved, "
        "interrupted or died)"
    )
    target: Unit | None = Field(
        description="The other unit it was cast on; null for none, for the player themself and for a cast that didn't "
        "finish"
    )


class PlayerCasts(BaseModel):
    """One player's casts in a pull, in log order. Times are ms from fight start; units match the positions'."""

    pull_key: str
    player_id: int
    unplaced_units: list[UnplacedUnit] = Field(
        description="The NPCs targeted that the log never places, so the positions don't list them"
    )
    truncated: bool = Field(description="Loading stopped before the end of the log's casts, so later ones are missing")
    casts: list[PlayerCast]


class _Row(NamedTuple):
    seq: int
    t: int
    kind: str
    ability: int
    target: int | None
    target_instance: int | None


def _rows(src: SceneSource, player: int) -> list[_Row]:
    rows = (
        src.events.filter(
            type_is("begincast", "cast", "empowerstart", "empowerend")
            & (pl.col("data_type") == "Casts")
            & (pl.col("source_id") == player)
            & pl.col("ability_id").is_not_null()
        )
        .sort("seq")
        .select("seq", "t_ms", "type", "ability_id", "target_id", "target_instance")
    )
    return [_Row(*r) for r in rows.iter_rows()]


def _target(src: SceneSource, player: int, row: _Row) -> Unit | None:
    if row.target is None or row.target == player:
        return None
    if src.is_player(row.target):
        return Unit(actor_id=row.target, instance=None)
    return src.unit(row.target, row.target_instance) if src.is_npc(row.target) else None


def _casts(src: SceneSource, player: int) -> list[PlayerCast]:
    rows = _rows(src, player)
    deaths = src.events.filter(type_is("death") & (pl.col("target_id") == player)).sort("seq")["t_ms"].to_list()
    starts = [i for i, r in enumerate(rows) if r.kind in _STARTS]
    finishes: set[int] = set()  # indexes of the ``cast`` rows that end a cast bar
    bars: dict[int, tuple[PlayerEnded, int | None, _Row | None]] = {}  # start index -> (how, when, the finishing row)
    for n, i in enumerate(starts):
        start = rows[i]
        following = starts[n + 1] if n + 1 < len(starts) else len(rows)
        next_ms = rows[following].t if following < len(rows) else None
        span = range(i + 1, following)
        cast = next((j for j in span if rows[j].kind == "cast" and rows[j].ability == start.ability), None)
        released = None
        if start.kind == "empowerstart":
            released = next(
                (j for j in span if rows[j].kind == "empowerend" and rows[j].ability == start.ability), None
            )
        if cast is not None:
            finishes.add(cast)
        ending = released if start.kind == "empowerstart" else cast
        if ending is not None:
            bars[i] = ("finished", rows[ending].t, rows[cast] if cast is not None else None)
        else:
            death = next((t for t in deaths if t >= start.t), None)
            bars[i] = ("not_finished", min((t for t in (next_ms, death) if t is not None), default=None), None)

    out: list[PlayerCast] = []
    instants: dict[tuple[int, int], int] = {}  # (ability, ms) -> its place in ``out``
    for i, row in enumerate(rows):
        if i in bars:
            ended, end_ms, finish = bars[i]
            target = _target(src, player, finish) if finish is not None else None
        elif row.kind == "cast" and i not in finishes:
            ended, end_ms, target = "instant", None, _target(src, player, row)
            seen = instants.get((row.ability, row.t))
            if seen is not None:
                if out[seen].target is None and target is not None:
                    out[seen] = out[seen].model_copy(
                        update={"event_ref": make_ref(src.pull.pull_key, "event", row.seq), "target": target}
                    )
                continue
            instants[(row.ability, row.t)] = len(out)
        else:
            continue
        out.append(
            PlayerCast(
                event_ref=make_ref(src.pull.pull_key, "event", row.seq),
                t_ms=row.t,
                ability_id=row.ability,
                end_ms=end_ms,
                ended=ended,
                target=target,
            )
        )
    return out


def build_player_casts(src: SceneSource, player: int) -> PlayerCasts:
    """``player``'s casts; ``player`` is one of the pull's players."""
    casts = _casts(src, player)
    named = {
        (c.target.actor_id, first_instance(c.target.instance)): c.target
        for c in casts
        if c.target is not None and src.is_npc(c.target.actor_id)
    }
    unplaced = [
        UnplacedUnit(
            actor_id=u.actor_id,
            instance=u.instance,
            name=src.actors[u.actor_id].name,
            game_id=src.actors[u.actor_id].game_id,
        )
        for _, u in sorted(named.items())
        if (u.actor_id, u.instance) not in src.placed
    ]
    return PlayerCasts(
        pull_key=src.pull.pull_key,
        player_id=player,
        unplaced_units=unplaced,
        truncated="Casts" in src.truncated,
        casts=casts,
    )


__all__ = ["PLAYER_CASTS_VERSION", "PlayerCast", "PlayerCasts", "PlayerEnded", "build_player_casts"]
