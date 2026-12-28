"""
encounter/scene/control.py

Crowd control, in two sections.

``control`` is on players who were turned against the raid. The game lets a player put crowd control on another only
while that one is hostile, so a crowd-control aura that one of the raid put on another of the pull's players marks
such a moment, on any boss. The auras are the utility cooldowns with a crowd-control role and the replay list's
``control`` entries.

``enemy_control`` is on enemies, from a table beside the events that only the replay reads (``store.replay_auras``), so
its rows have no evidence ref and a pull stored without the table reports a gap.

An application that ended in the millisecond it landed held nobody and is left out of both.

Each row says which cast caught the unit (``cast``): no row of the log ties two catches together, so one player's
catches with one spell name, within ``SAME_CAST_MS`` of the first of them, are one cast's. The two sections share the
numbering, since one cast can catch a turned player and an enemy.
"""

from __future__ import annotations

from typing import NamedTuple

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.units import first_instance
from khadbot.encounter.annotate import type_is
from khadbot.encounter.config_files import ReplayControlEffect
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.casts import UnitKey
from khadbot.encounter.scene.models import SceneGap, SceneSource, Unit

# Part of the scene's ETag: raise one when the same rows give another answer in its section.
CONTROL_VERSION = 2
ENEMY_CONTROL_VERSION = 2

SAME_CAST_MS = 700  # one player's catches with one spell this close to the first of them are one cast's

# The utility roles that hold an enemy; the others help an ally.
_CONTROL_ROLES: frozenset[str] = frozenset({"stun", "incapacitate", "knockback", "grip", "root", "slow"})

_CAST = (
    "Which cast caught them: catches with one number are one cast's, in `control` and `enemy_control` alike. Null when "
    "who held them isn't known"
)


class SceneControl(BaseModel):
    """One crowd-control aura on a player, for as long as it held."""

    event_ref: Ref = Field(description="Evidence ref of the aura's application")
    t_ms: int = Field(description="The same as `start_ms`")
    ability_id: int = Field(description="The aura")
    player_id: int = Field(description="Who was held")
    by: int | None = Field(description="The player who held them, a pet's owner for a pet; null if unknown")
    effect: ReplayControlEffect
    start_ms: int = Field(description="ms from fight start")
    end_ms: int = Field(description="ms from fight start: when the aura left, or the pull's end")
    cast: int | None = Field(description=_CAST)


class SceneEnemyControl(BaseModel):
    """One crowd-control aura on an enemy, for as long as it held. Its fields read as `SceneControl`'s."""

    unit: Unit = Field(description="Who was held")
    ability_id: int = Field(description="The aura")
    by: int | None = Field(
        description="The player who put it on first, a pet's or totem's owner for one of theirs; null if unknown"
    )
    effect: ReplayControlEffect | None = Field(description="Null when no spell list says what the aura does")
    start_ms: int = Field(description="ms from fight start")
    end_ms: int | None = Field(
        description="ms from fight start: when the aura left, or the enemy died; null when it was still on at the "
        "pull's end"
    )
    cast: int | None = Field(description=_CAST)


def _effects(src: SceneSource) -> dict[int, ReplayControlEffect]:
    """Each crowd-control aura ID and what it does."""
    out: dict[int, ReplayControlEffect] = {}
    for registry in src.cooldowns:
        for entry in registry.cooldowns:
            if entry.role in _CONTROL_ROLES:
                for spell in (entry.spell_id, *entry.cast_spell_ids, *entry.aura_spell_ids):
                    out[spell] = entry.role  # type: ignore[assignment]
    out.update({e.spell_id: e.effect for e in src.replay_utility.control})
    return out


def _on_players(src: SceneSource) -> tuple[list[SceneControl], list[SceneGap]]:
    """``build_control``'s rows before their casts are numbered."""
    effects = _effects(src)
    rows = (
        src.events.filter(
            type_is("applydebuff", "removedebuff")
            & pl.col("target_id").is_in(src.pull.friendly_player_ids)
            & pl.col("ability_id").is_in(list(effects))
        )
        .sort("seq")
        .select("seq", "t_ms", "type", "source_id", "source_friendly", "target_id", "ability_id")
    )
    open_: dict[tuple[int, int], tuple[int, int, int | None]] = {}  # (player, aura) -> (seq, start, by)
    spans: list[tuple[int, int, int, int, int, int | None]] = []  # (seq, start, end, player, aura, by)
    for seq, t, kind, source, friendly, target, aura in rows.iter_rows():
        key = (target, aura)
        if kind == "removedebuff":
            if key in open_:
                first, start, by = open_.pop(key)
                spans.append((first, start, t, target, aura, by))
        elif friendly and source != target and src.player_behind(source) != target:
            open_.setdefault(key, (seq, t, src.player_behind(source)))
    spans += [(seq, start, src.pull.duration_ms, p, aura, by) for (p, aura), (seq, start, by) in open_.items()]
    out = [
        SceneControl(
            event_ref=make_ref(src.pull.pull_key, "event", seq),
            t_ms=start,
            ability_id=aura,
            player_id=player,
            by=by,
            effect=effects[aura],
            start_ms=start,
            end_ms=end,
            cast=None,
        )
        for seq, start, end, player, aura, by in sorted(spans)
        if end > start
    ]
    cut = "Debuffs" in src.truncated
    return out, [SceneGap(section="control", reason="truncated", partial=bool(out))] if cut else []


# ---------------------------------------------------------------------------
# On enemies
# ---------------------------------------------------------------------------


def _effects_by_name(src: SceneSource) -> dict[str, ReplayControlEffect]:
    """What each spell name of the cooldown files does: an aura can have an ID of its own that they don't list."""
    entries = [e for registry in src.cooldowns for e in registry.cooldowns if e.role in _CONTROL_ROLES]
    return {e.name: e.role for e in entries}  # type: ignore[misc]


_Span = tuple[UnitKey, int]  # the unit and the aura


class _Held(NamedTuple):
    start: int
    by: int | None
    instance: int | None  # the unit's, as the row gave it
    givers: set[UnitKey]  # whose auras are still up


def _on_enemies(src: SceneSource) -> tuple[list[SceneEnemyControl], list[SceneGap]]:
    """``build_enemy_control``'s rows before their casts are numbered."""
    if src.control_auras is None:
        return [], [SceneGap(section="enemy_control", reason="not_recorded", partial=False)]
    by_id, by_name = _effects(src), _effects_by_name(src)
    rows = (
        src.control_auras.filter(pl.col("type").is_in(["applydebuff", "removedebuff"]))
        .sort("t_ms", maintain_order=True)
        .select("t_ms", "type", "ability_id", "source_id", "source_instance", "target_id", "target_instance")
        .rows()
    )
    held = {(target, first_instance(instance)) for *_, target, instance in rows}
    dead = src.events.filter(type_is("death") & pl.col("target_id").is_in([actor for actor, _ in held]))
    deaths = [
        (t, (target, first_instance(instance)))
        for t, target, instance in dead.sort("seq").select("t_ms", "target_id", "target_instance").iter_rows()
    ]
    found: list[tuple[int, int | None, _Span, _Held]] = []  # start, end, span and how it began
    open_: dict[_Span, _Held] = {}

    def close(span: _Span, end: int | None) -> None:
        first = open_.pop(span)
        if end is None or end > first.start:
            found.append((first.start, end, span, first))

    def bury(until: int) -> None:
        while deaths and deaths[0][0] < until:
            t, unit = deaths.pop(0)
            for span in [s for s in open_ if s[0] == unit]:
                close(span, t)

    for t, kind, aura, source, source_instance, target, instance in rows:
        bury(t)
        if not src.is_npc(target):
            continue  # a player turned against the raid is in ``control``
        span, giver = ((target, first_instance(instance)), aura), (source, first_instance(source_instance))
        if kind == "applydebuff":
            open_.setdefault(span, _Held(t, src.player_behind(source), instance, set())).givers.add(giver)
        elif span in open_:
            open_[span].givers.discard(giver)
            if not open_[span].givers:
                close(span, t)
    bury(src.pull.duration_ms + 1)
    for span in list(open_):
        close(span, None)
    out = [
        SceneEnemyControl(
            unit=src.unit(actor, first.instance),
            ability_id=aura,
            by=first.by,
            effect=by_id.get(aura) or by_name.get(src.abilities.get(aura, "")),
            start_ms=start,
            end_ms=end,
            cast=None,
        )
        for start, end, ((actor, _), aura), first in sorted(found, key=lambda f: (f[0], f[2]))
    ]
    return out, []


# ---------------------------------------------------------------------------
# Which cast caught whom
# ---------------------------------------------------------------------------


_Catch = tuple[int, int, str]  # (when, the player who held them, the spell's name)


def _catch(src: SceneSource, row: SceneControl | SceneEnemyControl) -> _Catch | None:
    """The row as a catch; None when who held the unit isn't known. An aura can share its spell's name, not its ID."""
    if row.by is None:
        return None
    return (row.start_ms, row.by, src.abilities.get(row.ability_id) or str(row.ability_id))


def _casts(src: SceneSource) -> dict[_Catch, int]:
    """The number of the cast behind each catch of the two sections, counted in the order the casts first caught."""
    rows: list[SceneControl | SceneEnemyControl] = [*src.shared(_on_players)[0], *src.shared(_on_enemies)[0]]
    out: dict[_Catch, int] = {}
    latest: dict[tuple[int, str], tuple[int, int]] = {}  # (player, spell) -> (their latest cast, its first catch)
    count = 0
    for catch in sorted({c for row in rows if (c := _catch(src, row)) is not None}):
        t, by, spell = catch
        opened = latest.get((by, spell))
        if opened is None or t - opened[1] > SAME_CAST_MS:
            opened = latest[(by, spell)] = (count, t)
            count += 1
        out[catch] = opened[0]
    return out


def _numbered[Row: (SceneControl, SceneEnemyControl)](src: SceneSource, rows: list[Row]) -> list[Row]:
    casts = src.shared(_casts)
    return [r.model_copy(update={"cast": casts.get(c) if (c := _catch(src, r)) else None}) for r in rows]


# ---------------------------------------------------------------------------
# The sections
# ---------------------------------------------------------------------------


def build_control(src: SceneSource) -> tuple[list[SceneControl], list[SceneGap]]:
    """The pull's crowd control on its players in the order applied, and the gap when debuff rows were cut short."""
    rows, gaps = src.shared(_on_players)
    return _numbered(src, rows), gaps


def build_enemy_control(src: SceneSource) -> tuple[list[SceneEnemyControl], list[SceneGap]]:
    """
    The raid's crowd control on enemies in the order applied, and the gap when the pull was stored without it. An aura
    put on again while it is up, by anyone, is one span: it ends when the last of them is gone.
    """
    rows, gaps = src.shared(_on_enemies)
    return _numbered(src, rows), gaps


__all__ = [
    "CONTROL_VERSION",
    "ENEMY_CONTROL_VERSION",
    "SceneControl",
    "SceneEnemyControl",
    "build_control",
    "build_enemy_control",
]
