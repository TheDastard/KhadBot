"""
encounter/scene/kicks.py

The pull's kick list: one row per enemy cast that must be kicked or was interrupted, with how it ended and who
interrupted it. An ability is must-kick under a ``not_interrupted`` rule. The browser only lists and draws the rows.

- A cast with a cast bar is one row when it is must-kick or was interrupted (``SceneCast.kick``), its outcome read from
  how it ended. An interrupt after its finish stopped the channel, so it is ``kicked``; one the log gives no ending for
  is ``open``, never ``went_off``.
- Interrupts also cover channels and instant casts, which have no start and so no bar: each gets a row of its own.
- Two who interrupted one cast are both on its row: an interrupt at most ``TOGETHER_MS`` after a row's first, on the
  same unit and ability, stopped the same cast. A player is on a row once, with their first interrupt (a pet is its
  owner).
- A ``cast`` row of a must-kick ability that no bar finished, with no interrupt of the ability on that unit before its
  next cast of it, is a ``went_off`` row without a bar.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Literal, NamedTuple

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.units import first_instance
from khadbot.encounter.annotate import type_is
from khadbot.encounter.annotate.failures import INTERRUPT_TOLERANCE_MS
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.casts import SceneCast
from khadbot.encounter.scene.models import SceneGap, SceneSource, Unit

KICKS_VERSION = 2  # part of the scene's ETag: raise it when the same rows give another answer

TOGETHER_MS = 100  # an interrupt this soon after a row's first stopped the same cast

Outcome = Literal["kicked", "went_off", "caster_died", "open"]

_Key = tuple[int, int, int]  # (actor ID, instance, ability ID), a missing instance read as 1


class Kicker(BaseModel):
    """One interrupt of a row's cast."""

    event_ref: Ref = Field(description="Evidence ref of the interrupt's row")
    t_ms: int = Field(description="ms from fight start; not before this may the player be named")
    player_id: int | None = Field(description="The player who interrupted, a pet's owner for a pet; null if unknown")
    ability_id: int | None = Field(description="The interrupting spell")


class SceneKick(BaseModel):
    """One enemy cast, channel or instant that must be kicked or was interrupted."""

    event_ref: Ref = Field(
        description="Evidence ref of the cast's start when it has a cast bar, the same as in `casts`; else of the first "
        "interrupt's row, or of the cast's when nothing interrupted it"
    )
    caster: Unit
    ability_id: int = Field(description="The enemy ability")
    must_kick: bool = Field(description="The encounter file counts the ability as a failure when it isn't interrupted")
    start_ms: int = Field(description="ms from fight start: the cast's start, or the moment itself without a cast bar")
    end_ms: int | None = Field(
        description="ms from fight start; the outcome isn't known before it: the first interrupt, the finish or the "
        "caster's death. For `open`, the last moment it can have been casting, null when that isn't known"
    )
    length_ms: int | None = Field(description="The cast's `length_ms` in `casts`; null without a cast bar")
    outcome: Outcome = Field(
        description="`kicked`; `went_off` (nothing interrupted it); `caster_died`; `open` (the log has no ending)"
    )
    kickers: list[Kicker] = Field(
        description="Who interrupted it, in log order, each player once; empty unless `kicked`"
    )


class _Interrupt(NamedTuple):
    seq: int
    t: int
    player: int | None
    spell: int | None
    key: _Key
    instance: int | None
    of_enemy: bool  # the unit it stopped was hostile


def _interrupts(src: SceneSource) -> list[_Interrupt]:
    """The ``interrupt`` rows that stopped an NPC, in log order."""
    rows = src.events.filter(
        type_is("interrupt") & pl.col("target_id").is_not_null() & pl.col("extra_ability_id").is_not_null()
    ).sort("seq")
    return [
        _Interrupt(
            seq,
            t,
            src.player_behind(source),
            spell,
            (target, first_instance(instance), stopped),
            instance,
            not friendly,
        )
        for seq, t, source, target, instance, spell, stopped, friendly in rows.select(
            "seq",
            "t_ms",
            "source_id",
            "target_id",
            "target_instance",
            "ability_id",
            "extra_ability_id",
            "target_friendly",
        ).iter_rows()
        if src.is_npc(target)
    ]


def _kicker(src: SceneSource, i: _Interrupt) -> Kicker:
    return Kicker(
        event_ref=make_ref(src.pull.pull_key, "event", i.seq), t_ms=i.t, player_id=i.player, ability_id=i.spell
    )


def _barred(src: SceneSource, casts: list[SceneCast], interrupts: list[_Interrupt]) -> list[SceneKick]:
    """
    A row for each cast with a bar that is must-kick or was interrupted, holding the interrupt its ``kick`` names. That
    one is taken out of ``interrupts``.
    """
    left: dict[tuple[_Key, int, int | None, int | None], list[_Interrupt]] = defaultdict(list)
    for i in interrupts:
        left[(i.key, i.t, i.player, i.spell)].append(i)
    out: list[SceneKick] = []
    for c in casts:
        if not (c.must_kick or c.kick is not None):
            continue
        kickers: list[Kicker] = []
        end_ms, outcome = c.end_ms, _outcome(c)
        if c.kick is not None:
            end_ms = c.kick.t_ms
            key = (c.caster.actor_id, first_instance(c.caster.instance), c.ability_id)
            mine = left.get((key, c.kick.t_ms, c.kick.player_id, c.kick.ability_id))
            if mine:
                claimed = mine.pop(0)
                interrupts.remove(claimed)
                kickers = [_kicker(src, claimed)]
        out.append(
            SceneKick(
                event_ref=c.event_ref,
                caster=c.caster,
                ability_id=c.ability_id,
                must_kick=c.must_kick,
                start_ms=c.start_ms,
                end_ms=end_ms,
                length_ms=c.length_ms,
                outcome=outcome,
                kickers=kickers,
            )
        )
    return out


def _outcome(cast: SceneCast) -> Outcome:
    if cast.kick is not None:
        return "kicked"
    if cast.ended == "finished":
        return "went_off"
    return "caster_died" if cast.ended == "caster_died" else "open"


def _barless(
    event_ref: Ref,
    t: int,
    caster: Unit,
    ability: int,
    outcome: Outcome,
    must_kick: bool,
    kickers: list[Kicker],
) -> SceneKick:
    return SceneKick(
        event_ref=event_ref,
        caster=caster,
        ability_id=ability,
        must_kick=must_kick,
        start_ms=t,
        end_ms=t,
        length_ms=None,
        outcome=outcome,
        kickers=kickers,
    )


def _join(src: SceneSource, rows: list[SceneKick], interrupts: list[_Interrupt]) -> None:
    """
    Puts each interrupt of an enemy that no cast's ``kick`` names on the row it also stopped, or on a row of its own,
    which is added to ``rows``.
    """
    stopped: dict[_Key, list[SceneKick]] = defaultdict(list)
    for row in rows:
        if row.kickers:
            stopped[(row.caster.actor_id, first_instance(row.caster.instance), row.ability_id)].append(row)
    for i in interrupts:
        if not i.of_enemy:
            continue
        near = [r for r in stopped[i.key] if 0 <= i.t - r.kickers[0].t_ms <= TOGETHER_MS]
        if near:
            row = max(near, key=lambda r: r.kickers[0].t_ms)
            if i.player is None or all(k.player_id != i.player for k in row.kickers):
                row.kickers.append(_kicker(src, i))
            continue
        actor, _, ability = i.key
        kicker = _kicker(src, i)
        row = _barless(
            kicker.event_ref,
            i.t,
            src.unit(actor, i.instance),
            ability,
            "kicked",
            src.must_kick(ability, i.t),
            [kicker],
        )
        rows.append(row)
        stopped[i.key].append(row)


def _got_through(src: SceneSource, casts: list[SceneCast], interrupts: list[_Interrupt]) -> list[SceneKick]:
    """The must-kick casts without a bar that nothing interrupted."""
    if not src.kick_rules:
        return []
    barred = {
        (c.end_ms, c.caster.actor_id, first_instance(c.caster.instance), c.ability_id)
        for c in casts
        if c.ended == "finished"
    }
    stops: dict[_Key, list[int]] = defaultdict(list)
    for i in interrupts:
        if i.of_enemy:
            stops[i.key].append(i.t)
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
    out: list[SceneKick] = []
    for (actor, number, ability), mine in by_unit.items():
        if not src.is_npc(actor):
            continue
        for n, (seq, t, kind, instance) in enumerate(mine):
            if kind != "cast" or (t, actor, number, ability) in barred or not src.must_kick(ability, t):
                continue
            until = mine[n + 1][1] if n + 1 < len(mine) else src.pull.duration_ms
            if any(t - INTERRUPT_TOLERANCE_MS <= k <= until for k in stops.get((actor, number, ability), ())):
                continue
            ref = make_ref(src.pull.pull_key, "event", seq)
            out.append(_barless(ref, t, src.unit(actor, instance), ability, "went_off", True, []))
    return out


def build_kicks(src: SceneSource, casts: list[SceneCast]) -> tuple[list[SceneKick], list[SceneGap]]:
    """The pull's kick list in log order; ``casts`` are the scene's, which say how each cast with a bar ended."""
    interrupts = _interrupts(src)
    got_through = _got_through(src, casts, interrupts)
    out = _barred(src, casts, interrupts)
    _join(src, out, interrupts)
    out += got_through
    out.sort(key=lambda r: (r.start_ms, int(r.event_ref.rsplit(":", 1)[1])))
    return out, src.cut_short("kicks", ("Interrupts", "Casts-Enemies"), out)


__all__ = ["KICKS_VERSION", "Kicker", "SceneKick", "build_kicks"]
