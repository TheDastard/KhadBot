"""
encounter/analysis/cooldowns.py

Cooldown casts (defensive, offensive and utility) and damage-window coverage (defensive only), plus the aura
intervals coverage (and death records) use.

Aura activity comes from Buffs rows per (target, spell): an ``applybuff`` opens an interval, stacks, refreshes and
further applies extend it, and a ``removebuff`` closes it. The log often leaves the remove out, so an aura with a
registry duration ends at its last refresh plus that duration (``aura_intervals``); without one it lasts until the
pull ends. A first remove with no apply (aura up before the pull) starts at 0.
A cooldown whose aura has its own spell ID (registry ``aura_spell_ids``) gets intervals under its cast ID.

WarcraftLogs logs some casts on another player twice: once on the target and, a few milliseconds later, once on the
caster (Power Infusion). ``_casts`` drops that echo, so each use counts once and keeps the row that names its target.
A pet's cast (Primal Rage) is its owner's.

A raid-wide offensive (Bloodlust and its kin) cast while the raid is Sated gives its buff to no one: the game logs the
cast and nothing else. ``_casts`` drops such a cast, so it is no use anywhere (digest, availability, timeline). A
second lust that reaches only players who missed the first (a battle-rezzed player) reached someone and stays. The
rule needs the offensive Buffs data: a pull with no offensive aura row at all was fetched without it (the recorded
fixtures' pinned filters), and keeps every cast.

``cast_spans`` gives the pull timeline what ``CooldownUse`` leaves out (who a cast landed on and when its effect
ended). It is computed at request time and never feeds the digest or the analyst.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import NamedTuple

import polars as pl

from khadbot.encounter.annotate import Annotated, is_hit, type_is
from khadbot.encounter.config_files import (
    CooldownCategory,
    CooldownEntry,
    CooldownRegistry,
    CooldownTarget,
    EncounterFile,
    UtilityRole,
)
from khadbot.encounter.models import Actor, CooldownUse, LateCooldown, WindowCoverage, make_ref

# A defensive raid cooldown started this long after a window's first hit still counts as late, even when the
# window's hits end sooner (a one-hit window).
LATE_GRACE_MS = 5_000
# A cast's aura is an interval of its spell that starts at the cast row or up to this long after it. The game logs
# the applybuff within a few milliseconds of the cast; a second covers spell travel and a totem's first pulse,
# and stays well under any cooldown's recast time.
AURA_MATCH_MS = 1_000
# A cast row on its own caster this soon after a row of the same spell by the same caster on another target is that
# cast's echo, not a use. Power Infusion's echo lands 0 to 60 ms after its target row in the recordings; a second is
# well under any cooldown's recast time. A self-cast logs one row, so it is never taken for an echo.
ECHO_MS = 1_000
# A raid-wide offensive whose buff reached fewer than this share of the pull's players is a partial lust: most of the
# raid was Sated, and the timeline says how many it reached.
PARTIAL_REACH = 0.5
# A logged aura end lands within a few tens of milliseconds of its last apply, stack or refresh plus its duration
# (Divine Hymn's 15 s buff in the recordings: 15.00 to 15.04 s). A second keeps a late remove from reading as an
# unlogged end, and stays well under any aura's duration.
AURA_END_GRACE_MS = 1_000


class AuraInterval(NamedTuple):
    target_id: int
    spell_id: int
    start_ms: int
    end_ms: int

    def active_at(self, t_ms: int) -> bool:
        return self.start_ms <= t_ms <= self.end_ms


def aura_intervals(
    frame: pl.DataFrame,
    spell_ids: Mapping[int, int] | Iterable[int],
    end_ms: int,
    durations_ms: Mapping[int, int] | None = None,
) -> list[AuraInterval]:
    """
    Buff intervals for ``spell_ids`` on friendly targets, in start order. Buffs on enemies (the enemy Buffs data) never
    count, even under a cooldown's aura ID.

    ``spell_ids`` is a list of aura IDs, or a mapping from aura ID to the spell ID the interval is reported
    under (``CooldownRegistry.aura_ids``). Rows pair by target and the aura ID on the row.

    An interval runs from an ``applybuff`` to its ``removebuff``. Another apply, a stack or a refresh while it is
    open extends it, so overlapping uses on one player make one interval. The log often leaves an aura's end out, so
    with the aura's duration in ``durations_ms`` (``CooldownRegistry.aura_durations_ms``) an open interval whose next
    row comes later than its last apply, stack or refresh plus the duration (and ``AURA_END_GRACE_MS``) ended
    unlogged then; a remove that arrives after that inferred end moves the end to the remove, since a logged end
    wins. An interval still open at the pull's end ends there, or sooner by its duration. Without a duration an
    interval stays open until a remove or the pull's end. A remove with nothing open is an aura up before the pull
    when it is the first row of that aura on that target. Later, the log left the apply out: with a duration the aura
    started that long before the remove (never before the previous end), and without one, or at the same time as the
    previous end (the log repeats some rows), the remove adds nothing.
    """
    report_as = dict(spell_ids) if isinstance(spell_ids, Mapping) else {i: i for i in spell_ids}
    if not report_as:
        return []
    durations = durations_ms or {}
    rows = (
        frame.filter(
            type_is("applybuff", "applybuffstack", "refreshbuff", "removebuff")
            & pl.col("target_friendly")
            & pl.col("ability_id").is_in(list(report_as))
        )
        .sort("seq")
        .select("t_ms", pl.col("type").cast(pl.Utf8), "target_id", "ability_id")
        .rows()
    )
    open_at: dict[tuple[int, int], list[int]] = {}  # (target, aura) -> [start, last apply, stack or refresh]
    inferred: dict[tuple[int, int], int] = {}  # (target, aura) -> index in out of its interval with an inferred end
    out: list[AuraInterval] = []
    last_end: dict[tuple[int, int], int] = {}  # (target, aura) seen so far -> its latest remove, -1 before one
    for t, typ, target, spell in rows:
        key = (target, spell)
        span = open_at.get(key)
        duration = durations.get(spell)
        if span is not None and duration is not None and t > span[1] + duration + AURA_END_GRACE_MS:
            inferred[key] = len(out)
            out.append(AuraInterval(target, report_as[spell], span[0], span[1] + duration))
            del open_at[key]
            span = None
        if typ == "removebuff":
            if span is not None:
                out.append(AuraInterval(target, report_as[spell], span[0], t))
                del open_at[key]
            elif key in inferred:
                i = inferred[key]
                out[i] = out[i]._replace(end_ms=t)
            elif key not in last_end:
                out.append(AuraInterval(target, report_as[spell], 0, t))  # up before the pull
            elif duration is not None and t > last_end[key]:
                # An apply the log left out: the aura started at most its duration before its remove.
                out.append(AuraInterval(target, report_as[spell], max(last_end[key], t - duration, 0), t))
            # else a repeat of a remove already counted, or no way to tell when the aura started
            inferred.pop(key, None)
            last_end[key] = max(last_end.get(key, 0), t)
        elif span is not None:
            span[1] = t
        else:
            open_at[key] = [t, t]
            inferred.pop(key, None)
            last_end.setdefault(key, -1)
    for (target, spell), (start, last) in open_at.items():
        duration = durations.get(spell)
        stop = end_ms if duration is None else min(last + duration, end_ms)
        out.append(AuraInterval(target, report_as[spell], start, stop))
    return sorted(out, key=lambda i: (i.start_ms, i.target_id, i.spell_id))


class _Cast(NamedTuple):
    ref: str
    entry: CooldownEntry
    category: CooldownCategory
    t_ms: int
    source_id: int
    target_id: int | None
    phase_id: str | None


def _raid_offensive_reach(a: Annotated, registries: Sequence[CooldownRegistry]) -> dict[int, list[AuraInterval]] | None:
    """
    The aura intervals of each raid-wide offensive, by spell ID; None when the pull has no offensive aura row at all,
    so its offensive Buffs data was never fetched and no cast can be judged.
    """
    offensive = [r for r in registries if r.category == "offensive"]
    if not offensive:
        return None
    every = {aura: spell for r in offensive for aura, spell in r.aura_ids().items()}
    rows = a.frame.filter(
        type_is("applybuff", "applybuffstack", "refreshbuff", "removebuff")
        & pl.col("target_friendly")
        & pl.col("ability_id").is_in(list(every))
    )
    if rows.is_empty():
        return None
    raid = {aura: spell for r in offensive for aura, spell in r.aura_ids(["raid"]).items()}
    durations = {aura: ms for r in offensive for aura, ms in r.aura_durations_ms(["raid"]).items()}
    out: dict[int, list[AuraInterval]] = {}
    for i in aura_intervals(rows, raid, a.pull.duration_ms, durations):
        out.setdefault(i.spell_id, []).append(i)
    return out


def _reached(intervals: Sequence[AuraInterval], t_ms: int) -> set[int]:
    """The players whose interval of a cast's aura starts at the cast or up to ``AURA_MATCH_MS`` after it."""
    return {i.target_id for i in intervals if t_ms <= i.start_ms <= t_ms + AURA_MATCH_MS}


def _casts(a: Annotated, registries: Sequence[CooldownRegistry], actors: Sequence[Actor]) -> list[_Cast]:
    """
    Friendly cast rows of the registries' entries in ``seq`` order, each with its ref (numbered per spell), without
    echoes (a row whose target is its caster, up to ``ECHO_MS`` after a kept row of the same spell by the same
    caster on another target) and without raid-wide offensives whose buff reached no one (``_raid_offensive_reach``).
    A pet's row is its owner's cast.
    """
    entries = {cast: (c, r.category) for r in registries for cast, c in r.cast_ids().items()}
    owners = {x.actor_id: x.owner_id for x in actors if x.kind == "pet" and x.owner_id is not None}
    reach = _raid_offensive_reach(a, registries)
    rows = (
        a.frame.filter(type_is("cast") & pl.col("source_friendly") & pl.col("ability_id").is_in(list(entries)))
        .sort("seq")
        .select("t_ms", "ability_id", "source_id", "target_id", "phase_id")
        .rows()
    )
    counts: dict[int, int] = {}
    on_other: dict[tuple[int, int], int] = {}  # (spell, caster) -> time of its last kept row on another target
    out = []
    for t, logged, source, target, phase in rows:
        entry, category = entries[logged]
        source = owners.get(source, source)
        if (
            reach is not None
            and category == "offensive"
            and entry.target == "raid"
            and not _reached(reach.get(entry.spell_id, []), t)
        ):
            continue  # cast while the raid was Sated: its buff reached no one
        key = (entry.spell_id, source)
        if target == source and key in on_other and t - on_other[key] <= ECHO_MS:
            continue
        if target is not None and target >= 0 and target != source:
            on_other[key] = t
        counts[entry.spell_id] = counts.get(entry.spell_id, 0) + 1
        ref = make_ref(a.pull.pull_key, "cd", entry.spell_id, counts[entry.spell_id])
        out.append(_Cast(ref, entry, category, t, source, target, phase))
    return out


def cooldown_uses(a: Annotated, registries: Sequence[CooldownRegistry], actors: list[Actor]) -> list[CooldownUse]:
    """
    Friendly casts of the spells in ``registries`` (one per cooldown category), in time order; refs are numbered
    per spell. A cast logged under one of an entry's ``cast_spell_ids`` is a use of that entry's ``spell_id``. Each
    use names the category of the file its spell is in; the files share no spell ID.
    """
    names = {x.actor_id: x.name for x in actors}
    return [
        CooldownUse(
            ref=c.ref,
            spell_id=c.entry.spell_id,
            spell_name=c.entry.name,
            category=c.category,
            caster=names.get(c.source_id, f"actor-{c.source_id}"),
            t_ms=c.t_ms,
            phase_id=c.phase_id,
        )
        for c in _casts(a, registries, actors)
    ]


class CastSpan(NamedTuple):
    """What the timeline draws for one cast beyond its ``CooldownUse``."""

    target: CooldownTarget  # the registry entry's
    role: UtilityRole | None  # the utility entry's, else None
    end_ms: int | None  # when the effect ended; None when neither an aura nor the registry says
    recipient: str | None  # the player an external (or a resurrect) was cast on
    reached: int | None = None  # a partial lust's players (``PARTIAL_REACH``), else None
    caster_id: int | None = None  # who cast it (a pet's owner)
    # The last moment the log lets one say a personal or external was up. Not always ``end_ms``, which falls back to the
    # registry's duration whenever no aura starts at the cast; None when that can't be said, and for every other target.
    up_to_ms: int | None = None


def cast_spans(a: Annotated, registries: Sequence[CooldownRegistry], actors: list[Actor]) -> dict[str, CastSpan]:
    """
    The span of every cast ``cooldown_uses`` returns, by its ref.

    ``end_ms`` comes from the cast's aura: an interval of its spell (the entry's ``aura_ids``) starting at the cast or
    up to ``AURA_MATCH_MS`` after it, on the caster for ``personal`` cooldowns, on the cast's target for ``external``
    ones and the latest end among every such interval otherwise. With no aura it is the cast plus the registry's
    ``duration_s`` (capped at the pull's end), else None. ``recipient`` is the cast row's target player for
    ``external`` cooldowns and ``resurrect`` utilities, None when the row names no target. ``reached`` is how many
    players a raid-wide offensive's buff reached, given only when that is under ``PARTIAL_REACH`` of the pull's
    players (a lust that reached only those who missed the first, such as a battle-rezzed player).

    ``up_to_ms`` also finds an aura already on the holder at the cast: the log may write the apply just before the cast
    row, and an absorb cast again while it is up has no apply of its own. It is that aura's end, so a barrier used up
    sooner isn't called up later. Only a spell with no aura on the whole pull is taken to last ``end_ms``; for any other
    cast with no aura it is None.
    """
    names = {x.actor_id: x.name for x in actors}
    auras = {aura: spell for r in registries for aura, spell in r.aura_ids().items()}
    durations = {aura: ms for r in registries for aura, ms in r.aura_durations_ms().items()}
    by_spell: dict[int, list[AuraInterval]] = {}
    for i in aura_intervals(a.frame, auras, a.pull.duration_ms, durations):
        by_spell.setdefault(i.spell_id, []).append(i)

    out = {}
    raid_size = len(a.pull.friendly_player_ids)
    for c in _casts(a, registries, actors):
        entry = c.entry
        target = c.target_id if c.target_id is not None and c.target_id >= 0 else None
        on = {"personal": c.source_id, "external": target}.get(entry.target)
        started = [
            i
            for i in by_spell.get(entry.spell_id, [])
            if c.t_ms <= i.start_ms <= c.t_ms + AURA_MATCH_MS and (on is None or i.target_id == on)
        ]
        if entry.target == "external" and target is None:
            started = []  # whose aura it was is unknown
        if started:
            end_ms: int | None = max(i.end_ms for i in started)
        elif entry.duration_s is not None:
            end_ms = min(c.t_ms + round(entry.duration_s * 1000), a.pull.duration_ms)
        else:
            end_ms = None
        named = entry.target == "external" or entry.role == "resurrect"
        recipient = names.get(target, f"actor-{target}") if named and target is not None else None
        reached = None
        if c.category == "offensive" and entry.target == "raid" and started:
            n = len({i.target_id for i in started})
            reached = n if n < raid_size * PARTIAL_REACH else None
        up_to_ms = None
        if entry.target in ("personal", "external") and end_ms is not None:
            spell = by_spell.get(entry.spell_id, [])
            held = [
                i.end_ms
                for i in spell
                if on is not None and i.target_id == on and i.start_ms <= c.t_ms + AURA_MATCH_MS and i.end_ms >= c.t_ms
            ]
            up_to_ms = max(held) if held else None if spell else end_ms
        out[c.ref] = CastSpan(entry.target, entry.role, end_ms, recipient, reached, c.source_id, up_to_ms)
    return out


def _raid_intervals(a: Annotated, defensive: CooldownRegistry) -> list[AuraInterval]:
    """
    When each raid defensive was active: its aura's intervals, or, for one with no aura row on the whole pull, each
    cast plus the registry's ``duration_s``, on its caster. The log shows none for a few on any
    stored pull (Darkness, Invoke Chi-Ji; Healing Tide Totem's aura was never fetched, and its totem does the
    healing); the others with a duration log one on every stored pull they were cast on.
    """
    intervals = aura_intervals(
        a.frame, defensive.aura_ids(["raid"]), a.pull.duration_ms, defensive.aura_durations_ms(["raid"])
    )
    logged = {i.spell_id for i in intervals}
    for c in _casts(a, [defensive], ()):
        if c.entry.target == "raid" and c.entry.duration_s is not None and c.entry.spell_id not in logged:
            end = min(c.t_ms + round(c.entry.duration_s * 1000), a.pull.duration_ms)
            intervals.append(AuraInterval(c.source_id, c.entry.spell_id, c.t_ms, end))
    return intervals


def window_coverage(a: Annotated, enc: EncounterFile | None, defensive: CooldownRegistry) -> list[WindowCoverage]:
    """
    One row per damage-window occurrence, from its first hit (``t_ms``) to its last (``end_ms``): which defensive
    raid cooldowns were active at its first hit.

    Only ``target: raid`` defensive cooldowns count. A damage window is raid-wide damage, and an external on
    one player does not cover it; offensive cooldowns never do. ``covered`` judges the first hit only against
    the window's ``expected_defensive_cooldowns``. A defensive raid cooldown whose effect (``_raid_intervals``)
    started after the first hit, up to the occurrence's last hit or ``LATE_GRACE_MS`` after the first
    hit (whichever is later), is listed as late with how late it started: used earlier, it would have
    covered the first hit.
    """
    if enc is None or not enc.damage_windows:
        return []
    intervals = _raid_intervals(a, defensive)
    spans = (
        a.frame.filter(is_hit() & pl.col("window_id").is_not_null())
        .group_by("window_id", "window_occurrence")
        .agg(pl.col("t_ms").min().alias("first"), pl.col("t_ms").max().alias("last"))
    )
    hits = {(w, n): (first, last) for w, n, first, last in spans.rows()}
    out = []
    for window in enc.damage_windows:
        occurrences = sorted(n for (w, n) in hits if w == window.id)
        for n in occurrences:
            t, last = hits[(window.id, n)]
            active = sorted({i.spell_id for i in intervals if i.active_at(t)})
            late_until = max(last, t + LATE_GRACE_MS)
            late_start: dict[int, int] = {}
            for i in intervals:
                if t < i.start_ms <= late_until and i.spell_id not in active:
                    late_start[i.spell_id] = min(late_start.get(i.spell_id, i.start_ms), i.start_ms)
            out.append(
                WindowCoverage(
                    ref=make_ref(a.pull.pull_key, "win", window.id, n),
                    window_id=window.id,
                    occurrence=n,
                    t_ms=t,
                    end_ms=last,
                    defensive_cooldowns_active=active,
                    covered=len(active) >= window.expected_defensive_cooldowns,
                    expected_defensive_cooldowns=window.expected_defensive_cooldowns,
                    defensive_cooldowns_late=[
                        LateCooldown(spell_id=spell, late_ms=start - t)
                        for spell, start in sorted(late_start.items(), key=lambda kv: (kv[1], kv[0]))
                    ],
                )
            )
    return out
