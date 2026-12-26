"""
encounter/scene/stack_bursts.py

Each time a debuff's stacks reached a limit that bursts (``replay.debuffs[].stack_limit``, outcome ``bursts``): the
player, when, and the hit.

A burst is a hit of the limit's ``burst_id`` on a player whose stacks went at the same moment. The same ID without that is
something else, such as a tick, and is left out. It hits the player who burst and nobody else, so several players bursting
together are several rows; what hits the raid at once is in ``bursts``.
"""

from __future__ import annotations

from collections import defaultdict

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.debuffs import DebuffSpan, debuff_spans
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource

STACK_BURSTS_VERSION = 1  # part of the scene's ETag: raise it when the same rows give another answer

TOGETHER_MS = 100  # the hit, the stacks going and the death it causes are this close; 3 ms at most when measured


class SceneStackBurst(BaseModel):
    """One player's stacks bursting."""

    event_ref: Ref = Field(description="Evidence ref of the hit")
    t_ms: int = Field(description="ms from fight start")
    player_id: int = Field(description="Actor ID of the player who burst, the only one it hit")
    ability_id: int = Field(description="The burst's damage")
    debuff_id: int = Field(description="The debuff whose stacks burst")
    mechanic_id: str = Field(description="The debuff's mechanic")
    stacks: int = Field(description="The stacks held as it burst")
    damage: int = Field(
        description="Damage of the hit, with what shields absorbed; what went past the player's health isn't in it"
    )
    killed: bool = Field(description="The log credits the player's death to it")


def _falls(span: DebuffSpan) -> list[tuple[int, int]]:
    """When a span's stacks went down or off, and the count held before."""
    steps = span.stacks
    falls = [(b.t_ms, a.n) for a, b in zip(steps, steps[1:], strict=False) if b.n < a.n]
    if span.end_seq is not None:  # it was removed, not cut off by the end of the pull
        falls.append((span.end_ms, steps[-1].n))
    return falls


def build_stack_bursts(src: SceneSource) -> tuple[list[SceneStackBurst], list[SceneGap]]:
    """The pull's stack bursts, in log order."""
    limits = {
        i: (d, d.stack_limit.burst_id)
        for i, d in src.replay.debuffs.items()
        if d.stack_limit is not None and d.stack_limit.burst_id is not None
    }
    if not limits:
        return [], src.cut_short("stack_bursts", ("Debuffs", "DamageTaken"), [])
    players = src.pull.friendly_player_ids
    kind = pl.col("type")
    rows = src.events.filter(
        kind.is_in(["damage", "death"])
        & pl.col("ability_id").is_in([burst for _, burst in limits.values()])
        & pl.col("target_id").is_in(players)
    ).sort("seq")
    hits: dict[tuple[int, int], list[tuple[int, int, int]]] = defaultdict(list)  # (seq, time, damage)
    deaths: dict[tuple[int, int], list[int]] = defaultdict(list)
    for seq, t, row, player, ability, amount, absorbed in rows.select(
        "seq", "t_ms", kind, "target_id", "ability_id", "amount", "absorbed"
    ).iter_rows():
        if row == "death":
            deaths[player, ability].append(t)
        else:
            hits[player, ability].append((seq, t, (amount or 0) + (absorbed or 0)))

    found: list[tuple[int, SceneStackBurst]] = []
    for span in debuff_spans(src.events, players, limits, src.pull.duration_ms):
        debuff, burst = limits[span.ability_id]
        key = (span.player_id, burst)
        for at, held in _falls(span):
            close = [h for h in hits[key] if abs(h[1] - at) <= TOGETHER_MS]
            if not close:
                continue
            seq, t, damage = min(close, key=lambda h: abs(h[1] - at))
            row = SceneStackBurst(
                event_ref=make_ref(src.pull.pull_key, "event", seq),
                t_ms=t,
                player_id=span.player_id,
                ability_id=burst,
                debuff_id=span.ability_id,
                mechanic_id=debuff.mechanic_id,
                stacks=held,
                damage=damage,
                killed=any(0 <= d - t <= TOGETHER_MS for d in deaths[key]),
            )
            found.append((seq, row))
    return [row for _, row in sorted(found, key=lambda f: f[0])], src.cut_short(
        "stack_bursts", ("Debuffs", "DamageTaken"), found
    )


__all__ = ["STACK_BURSTS_VERSION", "SceneStackBurst", "build_stack_bursts"]
