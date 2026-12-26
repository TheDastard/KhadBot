"""
encounter/scene/kicks.py

The pull's kick list: every interrupt of an enemy, and every completed cast of a must-kick ability that has no cast bar.
An ability is must-kick under a ``not_interrupted`` rule; the casts with a bar say so themselves
(``SceneCast.must_kick``), so those that got through are read there.

- A ``kicked`` row is an ``interrupt`` row, one each: they also cover channels and instant casts, which have no start
  and so no bar, and two players who interrupted at once.
- A ``got_through`` row is a ``cast`` row of a must-kick ability that no bar finished, with no interrupt of the ability
  on that unit before its next cast of it.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Literal

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.units import first_instance
from khadbot.encounter.annotate import type_is
from khadbot.encounter.annotate.failures import INTERRUPT_TOLERANCE_MS
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.casts import SceneCast
from khadbot.encounter.scene.models import SceneGap, SceneSource, Unit

KICKS_VERSION = 1  # part of the scene's ETag: raise it when the same rows give another answer

_Key = tuple[int, int, int]  # (actor ID, instance, ability ID), a missing instance read as 1


class SceneKick(BaseModel):
    """One interrupt of an enemy, or a must-kick cast without a cast bar that got through."""

    event_ref: Ref = Field(description="Evidence ref of the interrupt's row, or of the cast's when it got through")
    t_ms: int = Field(description="ms from fight start")
    caster: Unit
    ability_id: int = Field(description="The enemy ability that was interrupted, or that got through")
    outcome: Literal["kicked", "got_through"]
    player_id: int | None = Field(
        description="The player who interrupted, a pet's owner for a pet; null if unknown or nobody did"
    )
    kick_ability_id: int | None = Field(description="The interrupting spell; null when it got through")
    must_kick: bool = Field(description="The encounter file counts the ability as a failure when it isn't interrupted")


def _interrupts(src: SceneSource) -> pl.DataFrame:
    """The ``interrupt`` rows that stopped an enemy, in log order."""
    return src.events.filter(
        type_is("interrupt")
        & ~pl.col("target_friendly")
        & pl.col("target_id").is_not_null()
        & pl.col("extra_ability_id").is_not_null()
    ).sort("seq")


def _kicked(src: SceneSource, rows: pl.DataFrame) -> list[tuple[int, SceneKick]]:
    out: list[tuple[int, SceneKick]] = []
    for seq, t, source, target, instance, spell, stopped in rows.select(
        "seq", "t_ms", "source_id", "target_id", "target_instance", "ability_id", "extra_ability_id"
    ).iter_rows():
        if src.is_npc(target):
            kick = SceneKick(
                event_ref=make_ref(src.pull.pull_key, "event", seq),
                t_ms=t,
                caster=src.unit(target, instance),
                ability_id=stopped,
                outcome="kicked",
                player_id=src.player_behind(source),
                kick_ability_id=spell,
                must_kick=src.must_kick(stopped, t),
            )
            out.append((seq, kick))
    return out


def _got_through(src: SceneSource, casts: list[SceneCast], interrupts: pl.DataFrame) -> list[tuple[int, SceneKick]]:
    if not src.kick_rules:
        return []
    barred = {
        (c.end_ms, c.caster.actor_id, first_instance(c.caster.instance), c.ability_id)
        for c in casts
        if c.ended == "finished"
    }
    stops: dict[_Key, list[int]] = defaultdict(list)
    for t, target, instance, stopped in interrupts.select(
        "t_ms", "target_id", "target_instance", "extra_ability_id"
    ).iter_rows():
        stops[(target, first_instance(instance), stopped)].append(t)
    rows = src.events.filter(
        type_is("cast", "begincast")
        & (pl.col("data_type") == "Casts")
        & ~pl.col("source_friendly")
        & pl.col("ability_id").is_in(list(src.kick_rules))
    ).sort("seq")
    by_unit: dict[_Key, list[tuple[int, int, str, int | None]]] = defaultdict(list)
    for seq, t, kind, actor, instance, ability in rows.select(
        "seq", "t_ms", pl.col("type").cast(pl.Utf8), "source_id", "source_instance", "ability_id"
    ).iter_rows():
        by_unit[(actor, first_instance(instance), ability)].append((seq, t, kind, instance))
    out: list[tuple[int, SceneKick]] = []
    for (actor, number, ability), mine in by_unit.items():
        if not src.is_npc(actor):
            continue
        for i, (seq, t, kind, instance) in enumerate(mine):
            if kind != "cast" or (t, actor, number, ability) in barred or not src.must_kick(ability, t):
                continue
            until = mine[i + 1][1] if i + 1 < len(mine) else src.pull.duration_ms
            if any(t - INTERRUPT_TOLERANCE_MS <= k <= until for k in stops.get((actor, number, ability), ())):
                continue
            kick = SceneKick(
                event_ref=make_ref(src.pull.pull_key, "event", seq),
                t_ms=t,
                caster=src.unit(actor, instance),
                ability_id=ability,
                outcome="got_through",
                player_id=None,
                kick_ability_id=None,
                must_kick=True,
            )
            out.append((seq, kick))
    return out


def build_kicks(src: SceneSource, casts: list[SceneCast]) -> tuple[list[SceneKick], list[SceneGap]]:
    """The pull's kick list in log order; ``casts`` are the scene's, which already show a finished cast's ending."""
    interrupts = _interrupts(src)
    found = _kicked(src, interrupts) + _got_through(src, casts, interrupts)
    out = [kick for _, kick in sorted(found, key=lambda f: f[0])]
    return out, src.cut_short("kicks", ("Interrupts", "Casts-Enemies"), out)


__all__ = ["KICKS_VERSION", "SceneKick", "build_kicks"]
