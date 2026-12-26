"""
encounter/scene/casts.py

Every enemy cast with a cast time, from its start to how it ended. Ingest asks WCL for enemy casts of the encounter
file's abilities only, so an ability the file didn't list when the pull was loaded isn't here.

- A cast is a ``begincast`` row. A ``cast`` row with no start is an instant or a tick and has no bar, so it is left out.
- A unit casts one spell at a time: only rows up to its next start can end a cast. The earliest of its finish (the
  ``cast`` row of the same ability), an interrupt and the caster's death is how it ended, except that a finish after a
  logged death stands: some NPCs have a death row and act on.
- ``begincast`` never names a target. The finishing row does, or another ``cast`` row of the same spell beside it.
- The figures behind the windows below are in ``docs/encounter/replay-scene.md``.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from statistics import median_low
from typing import Literal, NamedTuple

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.units import first_instance
from khadbot.encounter.annotate import is_hit, type_is
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource, Unit

CASTS_VERSION = 2  # part of the scene's ETag: raise it when the same rows give another answer

LENGTH_SPREAD_MS = 500  # finishes of one spell further apart than this give no usual length
LENGTH_SLACK_MS = 500  # how far past its usual length a cast can still be running
TARGET_WINDOW_MS = 60  # another cast row of the spell this close to the finish belongs to the same cast
HIT_BEFORE_MS = 50  # damage can be logged just before the finish
HIT_AFTER_MS = 700  # later damage is mostly ticks

Ended = Literal["finished", "kicked", "caster_died", "pull_ended", "not_logged"]

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class CastKick(BaseModel):
    """The interrupt that stopped a cast or its channel."""

    t_ms: int = Field(description="ms from fight start")
    player_id: int | None = Field(description="The player who interrupted, a pet's owner for a pet; null if unknown")
    ability_id: int | None = Field(description="The interrupting spell")


class SceneCast(BaseModel):
    """One enemy cast with a cast time."""

    event_ref: Ref = Field(description="Evidence ref of the cast's start")
    caster: Unit
    ability_id: int
    mechanic_id: str | None = Field(description="The encounter file's mechanic that lists the ability")
    must_kick: bool = Field(
        description="The encounter file counts it as a failure when nothing interrupts it (`not_interrupted`)"
    )
    start_ms: int = Field(description="ms from fight start")
    end_ms: int | None = Field(
        description="ms from fight start. For `not_logged`, the last moment it can have been casting (its usual length, "
        "cut at the caster's next cast); null when that isn't known either"
    )
    ended: Ended = Field(
        description="`finished`; `kicked` (interrupted before it finished); `caster_died`; `pull_ended` (still casting "
        "when the pull ended); `not_logged` (the log has no ending)"
    )
    length_ms: int | None = Field(
        description="How long the cast takes when nothing stops it: its own length when it finished, else the middle "
        "one of the spell's finished casts in this pull. Null when none finished or their lengths differ too much"
    )
    target: Unit | None = Field(
        description="Who it was aimed at, from the rows of its finish; null when they name nobody or several, and for "
        "a cast that didn't finish (the log never names the target of a start)"
    )
    hit: list[int] = Field(description="Actor IDs of the players a finished cast damaged, ascending")
    kick: CastKick | None = Field(
        description="The interrupt, also of a `finished` cast whose channel was interrupted after it; null if none"
    )


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------

UnitKey = tuple[int, int]  # (actor ID, instance), a missing instance read as 1


class CastRow(NamedTuple):
    seq: int
    t: int
    kind: str
    instance: int | None
    ability: int
    target: int | None
    target_instance: int | None


class _Interrupt(NamedTuple):
    t: int
    by: int | None
    spell: int | None
    stopped: int | None  # the ability it interrupted


class _Hit(NamedTuple):
    t: int
    ability: int
    player: int


@dataclass(frozen=True)
class _Start:
    """A cast's start with what ended it: the rows after it, up to the same unit's next start."""

    caster: UnitKey
    row: CastRow
    next_ms: int | None  # the unit's next start
    finish: CastRow | None
    kick: _Interrupt | None
    death_ms: int | None


def enemy_casts(src: SceneSource) -> dict[UnitKey, list[CastRow]]:
    """Each NPC unit's ``begincast`` and ``cast`` rows, in log order."""
    rows = (
        src.events.filter(
            type_is("begincast", "cast")
            & (pl.col("data_type") == "Casts")
            & ~pl.col("source_friendly")
            & pl.col("source_id").is_not_null()
            & pl.col("ability_id").is_not_null()
        )
        .sort("seq")
        .select("source_id", "seq", "t_ms", "type", "source_instance", "ability_id", "target_id", "target_instance")
    )
    out: dict[UnitKey, list[CastRow]] = defaultdict(list)
    for actor, *rest in rows.iter_rows():
        if src.is_npc(actor):
            row = CastRow(*rest)
            out[(actor, first_instance(row.instance))].append(row)
    return out


def _interrupts(src: SceneSource) -> dict[UnitKey, list[_Interrupt]]:
    rows = src.events.filter(type_is("interrupt") & pl.col("target_id").is_not_null()).sort("seq")
    out: dict[UnitKey, list[_Interrupt]] = defaultdict(list)
    for actor, instance, *rest in rows.select(
        "target_id", "target_instance", "t_ms", "source_id", "ability_id", "extra_ability_id"
    ).iter_rows():
        out[(actor, first_instance(instance))].append(_Interrupt(*rest))
    return out


def _deaths(src: SceneSource) -> dict[UnitKey, list[int]]:
    rows = src.events.filter(type_is("death") & pl.col("target_id").is_not_null()).sort("seq")
    out: dict[UnitKey, list[int]] = defaultdict(list)
    for actor, instance, t in rows.select("target_id", "target_instance", "t_ms").iter_rows():
        out[(actor, first_instance(instance))].append(t)
    return out


def _hits(src: SceneSource, casters: set[UnitKey], spells: set[int]) -> dict[UnitKey, list[_Hit]]:
    """The hits of ``spells`` each of ``casters`` landed on the pull's players, in time order."""
    rows = src.events.filter(
        is_hit()
        & pl.col("source_id").is_in(list({actor for actor, _ in casters}))
        & pl.col("target_id").is_in(src.pull.friendly_player_ids)
        & pl.col("ability_id").is_in(list(spells))  # most of a boss's hits are of no spell it finishes casting
    ).sort("t_ms", "seq")
    out: dict[UnitKey, list[_Hit]] = defaultdict(list)
    for actor, instance, *rest in rows.select(
        "source_id", "source_instance", "t_ms", "ability_id", "target_id"
    ).iter_rows():
        out[(actor, first_instance(instance))].append(_Hit(*rest))
    return out


# ---------------------------------------------------------------------------
# Endings
# ---------------------------------------------------------------------------


def _starts(
    casts: Mapping[UnitKey, list[CastRow]],
    interrupts: Mapping[UnitKey, list[_Interrupt]],
    deaths: Mapping[UnitKey, list[int]],
) -> list[_Start]:
    """Every start with the finish, interrupt and death that follow it before the unit's next start."""
    out: list[_Start] = []
    for caster, rows in casts.items():
        begins = [i for i, r in enumerate(rows) if r.kind == "begincast"]
        for i, following in pairwise([*begins, len(rows)]):
            row = rows[i]
            next_ms = rows[following].t if following < len(rows) else None
            out.append(
                _Start(
                    caster=caster,
                    row=row,
                    next_ms=next_ms,
                    finish=next((r for r in rows[i + 1 : following] if r.ability == row.ability), None),
                    kick=next(
                        (
                            k
                            for k in interrupts.get(caster, ())
                            if k.stopped == row.ability and row.t < k.t and (next_ms is None or k.t <= next_ms)
                        ),
                        None,
                    ),
                    death_ms=next(
                        (t for t in deaths.get(caster, ()) if row.t <= t and (next_ms is None or t <= next_ms)), None
                    ),
                )
            )
    return sorted(out, key=lambda s: s.row.seq)


def _finished(s: _Start) -> bool:
    """Whether it finished before any interrupt. A death before the finish doesn't count: the dead finish nothing."""
    return s.finish is not None and (s.kick is None or s.finish.t <= s.kick.t)


def _usual_lengths(starts: Sequence[_Start]) -> dict[int, int]:
    """Each ability's usual length: the median of its finished casts, unless they are too far apart to have one."""
    lengths: dict[int, list[int]] = defaultdict(list)
    for s in starts:
        if s.finish is not None and _finished(s):
            lengths[s.row.ability].append(s.finish.t - s.row.t)
    return {a: median_low(v) for a, v in lengths.items() if max(v) - min(v) <= LENGTH_SPREAD_MS}


def _ending(s: _Start, usual: int | None, pull_ms: int) -> tuple[Ended, int | None]:
    """How a cast ended and when. A death well past the cast's usual length came after an ending the log left out."""
    if s.finish is not None and _finished(s):
        return "finished", s.finish.t
    in_time = s.death_ms is not None and (usual is None or s.death_ms <= s.row.t + usual + LENGTH_SLACK_MS)
    if s.kick is not None and not (in_time and s.death_ms is not None and s.death_ms < s.kick.t):
        return "kicked", s.kick.t
    if in_time:
        return "caster_died", s.death_ms
    full = None if usual is None else s.row.t + usual
    if s.next_ms is None and full is not None and full >= pull_ms:
        return "pull_ended", pull_ms
    return "not_logged", min((t for t in (full, s.next_ms) if t is not None), default=None)


# ---------------------------------------------------------------------------
# Who it was aimed at and who it hit
# ---------------------------------------------------------------------------


def finish_target(src: SceneSource, caster: UnitKey, finish: CastRow, rows: Sequence[CastRow]) -> Unit | None:
    """
    The finishing row's target, a player or another NPC. When it has none, the one player named by the caster's other
    ``cast`` rows of the spell beside the finish; None when they name several. ``rows`` are the caster's ``enemy_casts``.
    """
    actor = finish.target
    if actor is not None and src.is_player(actor):
        return Unit(actor_id=actor, instance=None)
    if actor is not None and src.is_npc(actor) and (actor, first_instance(finish.target_instance)) != caster:
        return src.unit(actor, finish.target_instance)
    beside = {
        r.target
        for r in rows
        if r.kind == "cast"
        and r.target is not None
        and abs(r.t - finish.t) <= TARGET_WINDOW_MS
        and src.is_player(r.target)
        and src.same_spell(r.ability, finish.ability)
    }
    return Unit(actor_id=beside.pop(), instance=None) if len(beside) == 1 else None


def _players_hit(src: SceneSource, finish: CastRow, hits: Sequence[_Hit]) -> list[int]:
    lo = bisect_left(hits, finish.t - HIT_BEFORE_MS, key=lambda h: h.t)
    hi = bisect_right(hits, finish.t + HIT_AFTER_MS, key=lambda h: h.t)
    return sorted({h.player for h in hits[lo:hi] if src.same_spell(h.ability, finish.ability)})


# ---------------------------------------------------------------------------
# The section
# ---------------------------------------------------------------------------


def build_casts(src: SceneSource) -> tuple[list[SceneCast], list[SceneGap]]:
    """The pull's enemy casts in log order, and the gap when their rows or the interrupts' were cut short."""
    casts = src.shared(enemy_casts)
    starts = _starts(casts, _interrupts(src), _deaths(src))
    usual = _usual_lengths(starts)
    finished = {s.row.ability for s in starts if s.finish is not None}
    hits = _hits(src, {s.caster for s in starts}, src.spell_ids(finished))
    out: list[SceneCast] = []
    for s in starts:
        length = usual.get(s.row.ability)
        ended, end_ms = _ending(s, length, src.pull.duration_ms)
        finish = s.finish if ended == "finished" else None
        if finish is not None:
            length = finish.t - s.row.t
        elif length is not None and end_ms is not None and end_ms - s.row.t > length + LENGTH_SLACK_MS:
            length = None  # it ran longer than the usual length, so that isn't this cast's
        out.append(
            SceneCast(
                event_ref=make_ref(src.pull.pull_key, "event", s.row.seq),
                caster=src.unit(s.caster[0], s.row.instance),
                ability_id=s.row.ability,
                mechanic_id=src.mechanic_of.get(s.row.ability),
                must_kick=src.must_kick(s.row.ability, s.row.t if end_ms is None else end_ms),
                start_ms=s.row.t,
                end_ms=end_ms,
                ended=ended,
                length_ms=length,
                target=finish_target(src, s.caster, finish, casts[s.caster]) if finish is not None else None,
                hit=_players_hit(src, finish, hits.get(s.caster, [])) if finish is not None else [],
                kick=CastKick(t_ms=s.kick.t, player_id=src.player_behind(s.kick.by), ability_id=s.kick.spell)
                if s.kick is not None and ended in ("finished", "kicked")
                else None,
            )
        )
    cut = bool(src.truncated & {"Casts-Enemies", "Interrupts"})
    return out, [SceneGap(section="casts", reason="truncated", partial=bool(out))] if cut else []


__all__ = [
    "CASTS_VERSION",
    "CastKick",
    "CastRow",
    "Ended",
    "SceneCast",
    "UnitKey",
    "build_casts",
    "enemy_casts",
    "finish_target",
]
