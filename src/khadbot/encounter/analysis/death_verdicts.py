"""
encounter/analysis/death_verdicts.py

Whether each death of a pull could have been avoided: one word, and the measurements behind it. The rule is in
docs/encounter/analysis-rules.md ("Death verdicts").

``death_facts`` gathers what a verdict reads about each death from the events; ``judge`` is a function of those facts
and one ``DeathLimits``, so another limit can be asked about without touching a record. ``grouped`` splits the deaths
at the pull's collapse, from the same ``PullCause`` the story tells.

The idea: walk back from a death through the hits the player took until they add up to a full health bar. That is the
damage that killed them. A failure that did enough of it decides the word; only when none did does it matter what the
player could have pressed. A verdict names a player as at fault only for a failure its rule charged to them.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import polars as pl

from khadbot.encounter.analysis.availability import Availability, charges_left
from khadbot.encounter.analysis.cause_limits import DEFAULT_DEATH_LIMITS, DEFAULT_LIMITS, DeathLimits
from khadbot.encounter.analysis.pull_cause import PullCause, is_enrage
from khadbot.encounter.analysis.pull_facts import Death, Gathered, PullFacts, Window
from khadbot.encounter.annotate import type_is
from khadbot.encounter.config_files import RuleName
from khadbot.encounter.models import KnownBy, Ref, make_ref

if TYPE_CHECKING:
    from khadbot.encounter.digest import PullRecords

# ---------------------------------------------------------------------------
# What a verdict reads
# ---------------------------------------------------------------------------

Charged = Literal["self", "other", "nobody"]
ReadyState = Literal["ready", "maybe", "proc"]


@dataclass(frozen=True)
class BarHit:
    """A hit of the last health bar, ``pct`` of full health; the earliest is cut to what the bar had left."""

    t_ms: int
    source: str | None
    pct: float
    cluster: int | None = None  # the occurrence it is in
    failed: bool = False  # the hit itself is a failure charged to the player


@dataclass(frozen=True)
class Charge:
    """A failure before a death that can have done some of its damage."""

    source: str
    t_ms: int
    ref: Ref
    charged: Charged
    players: int = 0  # charged at the same moment, this player included; 0 when nobody is
    living: int = 0  # alive just before that moment
    cluster: int | None = None  # the occurrence it is in, for the rules that judge hits


@dataclass(frozen=True)
class Personal:
    """A personal defensive the player had ready, or that may have been."""

    spell_id: int
    name: str
    # ``maybe``: between its shortest and longest recovery. ``proc``: on cooldown, unless a proc shortened it.
    state: ReadyState
    known_by: KnownBy
    short: bool  # a cooldown so short that it is ready at most deaths (``CooldownEntry.short``)
    used: bool = False  # used in the last ``used_ms`` and ready again, so nobody can say they left it unused


@dataclass(frozen=True)
class External:
    """A defensive for another player that was ready. How many had it, never who."""

    spell_id: int
    name: str
    players: int


@dataclass(frozen=True)
class DeathFacts:
    ref: Ref
    life: int  # 1 for the player's first death of the pull
    bar: tuple[BarHit, ...] = ()
    blow_pct: float | None = None  # the killing blow with its overkill; None when no hit was one
    below_ms: int | None = None  # how long they had been below ``low_pct``; None with no reading in this life
    # The killer's hits that landed together at the end: how many, their damage, and the health before them.
    blows: int = 0
    blows_amount: int = 0
    before_pct: float | None = None
    charges: tuple[Charge, ...] = ()
    personals: tuple[Personal, ...] = ()
    externals: tuple[External, ...] = ()
    asked: bool = True  # False when the log doesn't show them alive ``press_ms`` before: too short a life to press in
    born_ms: int = 0  # when this life began, as the log first shows it; what came before did nothing to it


def _state(av: Availability, player: int, spell_id: int, at: int) -> ReadyState | None:
    """Whether the player had the spell back just before ``at``; None when they certainly hadn't."""
    if av.ready(player, spell_id, at) is not None:
        return "ready"
    rec = av.recovery(player, spell_id)
    uses = av.uses_before(player, spell_id, at)
    if rec is None or not uses:
        return None
    # One still up as the pull began was used at most its duration before; with none known, it may long be back.
    lasts = av.spells[spell_id].entry.duration_s
    times = [u.t_ms for u in uses if u.cast is not None]
    if len(times) < len(uses) and lasts is not None:
        times.insert(0, -round(lasts * 1000))
    if charges_left(times, at, rec.max_charges, rec.shortest_ms) > 0:
        return "maybe"
    return None if rec.certainty == "exact" else "proc"


def _personals(av: Availability, player: int, died: int, after: int, limits: DeathLimits) -> tuple[Personal, ...]:
    out = []
    for s in av.spell_ids("defensive", ("personal",)):
        known = av.known_by(player, s)
        if known is None:
            continue
        used = bool(av.used_in(player, s, max(after, died - limits.used_ms), died))
        states = [_state(av, player, s, died - limits.press_ms)]
        if used:  # perhaps after that moment, and its last charge
            states.append(_state(av, player, s, died))
        if state := next((x for x in (None, "proc", "maybe", "ready") if x in states), None):
            entry = av.spells[s].entry
            out.append(Personal(s, entry.name, state, known, entry.short, used))
    return tuple(out)


def _externals(av: Availability, died: int, limits: DeathLimits) -> tuple[External, ...]:
    def ready(player: int, spell_id: int) -> bool:
        if av.ready(player, spell_id, died - limits.press_ms) is None:
            return False
        used = av.used_in(player, spell_id, died - limits.used_ms, died)
        return not used or av.ready(player, spell_id, died) is not None

    out = []
    for s in av.spell_ids("defensive", ("external",)):
        if n := sum(ready(p, s) for p in av.players):
            out.append(External(s, av.spells[s].entry.name, n))
    return tuple(out)


# What a failure did to the player, by its rule. ``hit``: the hits that failed. ``occurrence``: that occurrence's hits,
# from the one that failed on; a later occurrence nobody failed is not its doing. ``after``: every later hit of the
# mechanic, since what failed is an aura left on someone or a cast that went off.
Caused = Literal["hit", "occurrence", "after"]
CAUSED: dict[RuleName, Caused] = {
    "any_hit": "hit",
    "hit_amount_gt": "hit",
    "hits_per_cluster_gt": "occurrence",
    "hit_while_aura": "occurrence",
    "hit_without_aura": "occurrence",
    "hits_on_non_tank": "occurrence",
    "hits_on_non_target": "occurrence",
    "soak_count_lt": "occurrence",
    "per_cluster": "occurrence",
    "aura_applied": "after",
    "aura_applied_within": "after",
    "aura_removed_by": "after",
    "debuff_duration_gt": "after",
    "debuff_duration_lt": "after",
    "debuff_stacks_gt": "after",
    "enemy_aura_applied": "after",
    "not_interrupted": "after",
    "cast_completed": "after",
}
# Failures logged as an aura is applied, and only once it has lasted the rule's ``ms``.
_LASTED: frozenset[RuleName] = frozenset({"debuff_duration_gt", "enemy_aura_applied"})
# Failures that are an aura ending. One that ends as its carrier dies is what their death did, not what killed them.
_ENDED: frozenset[RuleName] = frozenset({"aura_removed_by", "debuff_duration_lt"})


@dataclass(frozen=True)
class _Row:
    """One failure row."""

    t_ms: int  # when it failed
    source: str
    blamed: int | None
    ref: Ref
    cluster: int | None = None
    about: int | None = None  # the only player a failure charged to nobody can have hurt; None when that is anyone


def _failure_rows(r: PullRecords) -> list[_Row]:
    """
    The pull's failures, by when they failed. ``debuff_stacks_gt`` marks only the first row past its limit in an
    occurrence, whoever carries it, so there each player's rows past it are here, ``about`` them.
    """
    a = r.annotated
    rules = {m.id: m.failure for m in (r.enc.mechanics if r.enc else ()) if m.failure is not None}
    named = a.frame.filter(pl.col("mechanic_id").is_in(list(rules))).with_columns(pl.col("is_failure").fill_null(False))
    stacks = [m for m in (r.enc.mechanics if r.enc else ()) if m.failure and m.failure.rule == "debuff_stacks_gt"]
    failed = named.filter(pl.col("is_failure") & ~pl.col("mechanic_id").is_in([m.id for m in stacks])).sort("seq")
    out = []
    for seq, t, m, b, c in failed.select("seq", "t_ms", "mechanic_id", "blamed_id", "cluster_id").rows():
        lasted = (rules[m].ms or 0) if rules[m].rule in _LASTED else 0
        out.append(_Row(t + lasted, m, b, make_ref(a.pull.pull_key, "event", seq), cluster=c))
    for m in stacks:
        assert m.failure is not None
        past = named.filter(
            (pl.col("mechanic_id") == m.id)
            & type_is("applydebuff", "applydebuffstack")
            & pl.col("target_friendly")
            & (pl.col("stack") > (m.failure.value or 0))
        )
        last, counts, occurrence = None, False, 0
        for seq, t, target, fails in past.sort("seq").select("seq", "t_ms", "target_id", "is_failure").rows():
            if fails or last is None or t - last > m.cluster_window_ms:
                counts = fails  # a rule's ``phases`` leave some occurrences out
                occurrence = seq
            last = t
            if counts:
                out.append(
                    _Row(t, m.id, None, make_ref(a.pull.pull_key, "event", seq), cluster=occurrence, about=target)
                )
    return sorted(out, key=lambda x: x.t_ms)


def _charges(facts: PullFacts, rows: Sequence[_Row], d: Death, after: int, limits: DeathLimits) -> tuple[Charge, ...]:
    """
    The failures shortly before a death that can have hurt the player who died: those charged to them, those charged
    to nobody, and those of a rule that charges one player for what it does to all. Under any other rule a charge to
    another player says they were hit, which did nothing to this one.
    """
    out: list[Charge] = []
    first = max(after - 1, d.t_ms - max(limits.own_ms, limits.raid_ms) - 1)
    for x in rows[bisect_right(rows, first, key=_when) : bisect_right(rows, d.t_ms + limits.late_ms, key=_when)]:
        mine = x.blamed == d.player_id
        mechanic = facts.mechanics.get(x.source)
        rule = mechanic.failure.rule if mechanic is not None and mechanic.failure is not None else None
        if x.t_ms < d.t_ms - (limits.own_ms if mine else limits.raid_ms) or x.about not in (None, d.player_id):
            continue
        if rule in _ENDED and (x.blamed is None or x.t_ms >= d.t_ms):
            continue
        if x.blamed is not None and not mine and rule != "per_cluster":
            continue
        if x.about is not None and any((c.source, c.cluster) == (x.source, x.cluster) for c in out):
            continue  # one failure, however many stacks followed
        near = rows[
            bisect_left(rows, x.t_ms - limits.mass_ms, key=_when) : bisect_right(
                rows, x.t_ms + limits.mass_ms, key=_when
            )
        ]
        together = [y for y in near if y.source == x.source]
        out.append(
            Charge(
                x.source,
                x.t_ms,
                x.ref,
                "self" if mine else "nobody" if x.blamed is None else "other",
                players=len({y.blamed for y in together if y.blamed is not None}),
                living=facts.alive_at(together[0].t_ms - 1),
                cluster=x.cluster,
            )
        )
    return tuple(out)


def _when(x: _Row) -> int:
    return x.t_ms


def _last(rows: pl.DataFrame, player: str, deaths: Sequence[Death], ms: int, columns: Sequence[str]) -> dict:
    """``rows`` of each player who died (their ID in the column ``player``) in the ``ms`` before a death of theirs."""
    near = pl.any_horizontal(
        (pl.col(player) == d.player_id) & pl.col("t_ms").is_between(d.t_ms - ms, d.t_ms) for d in deaths
    )
    out: dict[int, list[tuple]] = defaultdict(list)
    for p, *row in rows.filter(near).select(player, "t_ms", *columns).rows():
        out[p].append(tuple(row))
    return out


def _below_ms(readings: pl.DataFrame, recent: Sequence[tuple[int, float]], d: Death, after: int, low: float):
    """
    How long the player had been below ``low`` percent health as they died: from the first reading below it after the
    last one that wasn't, 0 when the last wasn't. None with no reading in this life. ``recent`` are the latest
    ``readings`` of it, enough when one of them is fine.
    """
    if not any(pct >= low for _, pct in recent):
        life = readings.filter((pl.col("actor_id") == d.player_id) & pl.col("t_ms").is_between(after, d.t_ms))
        recent = life.select("t_ms", "pct").rows()
    if not recent:
        return None
    since = d.t_ms
    for t, pct in reversed(recent):
        if pct >= low:
            break
        since = t
    return d.t_ms - since


def _born(gathered: Gathered, d: Death, died: int) -> int:
    """When a life after a death at ``died`` began: the first cast of theirs, resurrect or hit on them since."""
    hit = gathered.hits.filter((pl.col("target_id") == d.player_id) & pl.col("t_ms").is_between(died + 1, d.t_ms))
    seen = [t for t in (hit["t_ms"].min(), gathered.lives.back_at(d.player_id, died)) if isinstance(t, int)]
    return min([*seen, d.t_ms])


def death_facts(
    r: PullRecords,
    facts: PullFacts,
    gathered: Gathered,
    av: Availability,
    limits: DeathLimits = DEFAULT_DEATH_LIMITS,
) -> tuple[DeathFacts, ...]:
    """What a verdict reads about each of ``facts.deaths``, in their order. Reads the annotated frame."""
    if not facts.deaths:
        return ()
    hits = _last(
        gathered.hits,
        "target_id",
        facts.deaths,
        limits.bar_ms,
        ["source", "pct", "amount", "full", "cluster_id", "blamed_id"],
    )
    readings = _last(gathered.readings, "actor_id", facts.deaths, limits.bar_ms, ["pct"])
    failures = _failure_rows(r)

    out = []
    lives: dict[int, list[int]] = defaultdict(list)
    for d, record in zip(facts.deaths, r.deaths, strict=True):
        earlier = lives[d.player_id]
        after = earlier[-1] + 1 if earlier else 0
        born = _born(gathered, d, earlier[-1]) if earlier else 0
        earlier.append(d.t_ms)
        mine = [h for h in hits[d.player_id] if after <= h[0] <= d.t_ms]
        bar: list[BarHit] = []
        left = 100.0
        for t, source, pct, _, _, cluster, blamed in reversed(mine):
            if left <= 0 or t < d.t_ms - limits.bar_ms:  # the player's other deaths can reach further back
                break
            bar.append(BarHit(t, source, min(pct, left), cluster, failed=blamed == d.player_id))
            left -= bar[-1].pct
        read = [x for x in readings[d.player_id] if after <= x[0] <= d.t_ms]
        blows = [h for h in mine if h[1] == d.killer and h[0] >= d.t_ms - limits.together_ms] if d.killer else []
        killed = bool(mine) and d.killer is not None and mine[-1][1] == d.killer
        at = d.t_ms - limits.press_ms
        asked = at >= after and av.alive_at(d.player_id, at)
        out.append(
            DeathFacts(
                ref=d.ref,
                life=len(earlier),
                born_ms=born,
                bar=tuple(reversed(bar)),
                blow_pct=(mine[-1][3] + (record.overkill or 0)) / mine[-1][4] * 100 if killed else None,
                below_ms=_below_ms(gathered.readings, read, d, after, limits.low_pct),
                blows=len(blows),
                blows_amount=sum(h[3] for h in blows),
                before_pct=next((pct for t, pct in reversed(read) if t < blows[0][0]), None) if blows else None,
                charges=_charges(facts, failures, d, after, limits),
                asked=asked,
                personals=_personals(av, d.player_id, d.t_ms, after, limits) if asked else (),
                externals=_externals(av, d.t_ms, limits),
            )
        )
    return tuple(out)


# ---------------------------------------------------------------------------
# The verdict
# ---------------------------------------------------------------------------

Verdict = Literal["avoidable", "raid", "survivable", "check", "none"]


@dataclass(frozen=True)
class Share:
    """
    What one mechanic's failures of the player's own, or of the raid's, or one damage window short of raid cooldowns,
    did of the damage that killed the player.
    """

    source: str
    share: float  # 0 to 1
    charge: Charge | None = None  # of ``charges``, the one that did most
    window: Window | None = None
    mass: bool = False  # charged to so many at once that it is the raid's
    blow_pct: float | None = None  # when it struck the killing blow: that blow with its overkill
    charges: tuple[Charge, ...] = ()  # the mechanic's failures that did the damage, in time order

    @property
    def own(self) -> bool:
        """A failure of the player's own, and not one the raid shares."""
        return self.charge is not None and self.charge.charged == "self" and not self.mass

    def weight(self, least: float) -> float:
        """The share, or the killing blow's size when that alone is at least ``least`` of a full health bar."""
        blow = (self.blow_pct or 0) / 100
        return max(self.share, min(1.0, blow)) if blow >= least else self.share


@dataclass(frozen=True)
class Judgement:
    verdict: Verdict
    shares: tuple[Share, ...]  # every one that could count, largest first
    main: Share | None = None  # the one that decided the word
    enrage: bool = False  # a boss's enrage killed them
    planned: Window | None = None  # the known damage window that killed them
    had_time: bool | None = None  # None: no health reading says
    deciding: tuple[Personal, ...] = ()  # the personals that decided the word


def _since(d: Death, f: DeathFacts, limits: DeathLimits) -> int:
    """The earliest a damage window can have hit to count for a death."""
    return max(f.born_ms, d.t_ms - limits.bar_ms)


def _latest(hit: BarHit, charges: Sequence[Charge], caused: Caused) -> Charge | None:
    """Which of a mechanic's failures, in time order, did ``hit``: the latest that can have."""
    if caused == "hit" and not hit.failed:
        return None
    for c in reversed(charges):
        if c.t_ms <= hit.t_ms + 1 and (caused == "after" or c.cluster == hit.cluster):
            return c
    return None


def is_mass(players: int, living: int, limits: DeathLimits = DEFAULT_DEATH_LIMITS) -> bool:
    """Whether a failure charged to ``players`` of the ``living`` at one moment is the raid's, not each player's own."""
    return players >= limits.mass_players and players >= limits.mass_share * living


def passed(s: Share, limits: DeathLimits = DEFAULT_DEATH_LIMITS) -> bool:
    """Whether a share is large enough to decide a verdict."""
    least = limits.own_share if s.own else limits.raid_share
    return s.weight(least) >= least


def _failures(d: Death, f: DeathFacts, facts: PullFacts, limits: DeathLimits, total: float) -> list[Share]:
    """Each mechanic's shares: the failures that are the player's own, and those that are the raid's."""

    def raids(c: Charge) -> bool:
        return c.charged == "self" and is_mass(c.players, c.living, limits)

    of: dict[str, list[Charge]] = defaultdict(list)
    for c in sorted(f.charges, key=lambda c: (c.t_ms, c.charged == "self")):  # at one moment, their own comes first
        of[c.source].append(c)
    out = []
    for source, charges in of.items():
        mechanic = facts.mechanics.get(source)
        caused = CAUSED[mechanic.failure.rule] if mechanic is not None and mechanic.failure is not None else "after"
        did: dict[Ref, float] = defaultdict(float)
        struck = None
        for h in f.bar:
            if h.source == source and (by := _latest(h, charges, caused)) is not None:
                did[by.ref] += h.pct
        last = f.bar[-1] if f.bar else None
        if f.blow_pct is not None and last is not None and last.source == source == d.killer:
            struck = _latest(last, charges, caused)
            if struck is None and caused == "after":  # the aura or cast it came with can be logged just after it
                struck = next((c for c in charges if 0 < c.t_ms - last.t_ms <= limits.late_ms), None)
        for own in (True, False):
            group = [c for c in charges if (c.charged == "self" and not raids(c)) == own]
            if not group:
                continue
            guilty = tuple(c for c in group if did[c.ref] or c is struck) or (group[0],)
            main = max(guilty, key=lambda c: did[c.ref])
            share = sum(did[c.ref] for c in guilty) / total
            blow = f.blow_pct if struck in group else None
            out.append(Share(source, share, main, mass=raids(main), blow_pct=blow, charges=guilty))
    return out


def _shares(d: Death, f: DeathFacts, facts: PullFacts, limits: DeathLimits) -> list[Share]:
    total = sum(h.pct for h in f.bar) or 1.0
    out = _failures(d, f, facts, limits, total)
    since = _since(d, f, limits)
    windows: dict[str, list[Window]] = defaultdict(list)
    for w in facts.windows:
        if since <= w.t_ms <= d.t_ms:
            windows[w.source].append(w)
    for source, hit in windows.items():
        # A hit is the latest window's before it.
        for w, later in zip(hit, [*hit[1:], None], strict=True):
            until = later.t_ms - 1 if later is not None else d.t_ms + 1
            done = sum(h.pct for h in f.bar if h.source == source and w.t_ms - 1 <= h.t_ms < until)
            if not w.covered:
                out.append(Share(source, done / total, window=w))
    return out


def judge(d: Death, f: DeathFacts, facts: PullFacts, limits: DeathLimits = DEFAULT_DEATH_LIMITS) -> Judgement:
    """One death's verdict: the first of the rule's words that fits."""
    own_least, raid_least = limits.own_share, limits.raid_share

    def weight(s: Share) -> float:
        return s.weight(own_least if s.own else raid_least)

    shares = tuple(sorted(_shares(d, f, facts, limits), key=lambda s: -weight(s)))
    windows = [w for w in facts.windows if w.source == d.killer and _since(d, f, limits) <= w.t_ms <= d.t_ms]
    planned = windows[-1] if windows else None
    had_time = None if f.below_ms is None else f.below_ms >= limits.time_ms

    def answer(verdict: Verdict, main: Share | None = None, **more) -> Judgement:
        return Judgement(verdict, shares, main, planned=planned, had_time=had_time, **more)

    if d.unexplained or not f.bar:
        return answer("none")
    mechanic = facts.mechanics.get(d.killer or "")
    if mechanic is not None and is_enrage(mechanic):
        return answer("raid", enrage=True)
    own = next((s for s in shares if s.own and weight(s) >= own_least), None)
    raid = next((s for s in shares if not s.own and weight(s) >= raid_least), None)
    if own is not None and (raid is None or weight(raid) < weight(own)):
        return answer("avoidable", own)
    if raid is not None:
        return answer("raid", raid)
    if had_time or planned is not None:
        long = [p for p in f.personals if not p.short and not p.used]
        if ready := tuple(p for p in long if p.state == "ready"):
            return answer("survivable", deciding=ready)
        if maybe := tuple(p for p in long if p.state == "maybe"):
            return answer("check", deciding=maybe)
    return answer("none")


# ---------------------------------------------------------------------------
# Groups
# ---------------------------------------------------------------------------

DeathGroup = Literal["before", "collapse", "after"]


@dataclass(frozen=True)
class Groups:
    group: dict[Ref, DeathGroup]
    # The last moment at which a death is judged; None when every death is. Later ones came once the pull was decided.
    judged_to_ms: int | None = None


def grouped(facts: PullFacts, cause: PullCause, *, kill: bool, tie_ms: int = DEFAULT_LIMITS.tie_ms) -> Groups:
    """
    The pull's deaths before, in and after the collapse that ``cause`` found. A kill, a pull that ended with few dead
    and a reset have no collapse, so every death is ``before``; a called wipe has none either, but its deaths from the
    call on are ``after``.
    """
    if kill or not cause.deaths or cause.reason == "stopped" or (cause.reason == "short" and cause.lost_ms is None):
        return Groups({d.ref: "before" for d in facts.deaths})
    if cause.reason == "called" and cause.t_ms is not None:
        called = cause.t_ms
        return Groups({d.ref: "before" if d.t_ms < called else "after" for d in facts.deaths}, called - 1)
    began = min(d.t_ms for d in (*cause.deaths, *([cause.tank] if cause.tank else [])))
    ended = max(d.t_ms for d in cause.deaths)
    group: dict[Ref, DeathGroup] = {
        d.ref: "before" if d.t_ms < began else "collapse" if d.t_ms <= ended else "after" for d in facts.deaths
    }
    return Groups(group, max(ended, (cause.lost_ms or 0) + tie_ms))


__all__ = [
    "BarHit",
    "Charge",
    "Charged",
    "DeathFacts",
    "DeathGroup",
    "External",
    "Groups",
    "Judgement",
    "Personal",
    "ReadyState",
    "Share",
    "Verdict",
    "death_facts",
    "grouped",
    "is_mass",
    "judge",
    "passed",
]
