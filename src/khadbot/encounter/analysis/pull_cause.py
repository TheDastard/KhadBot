"""
encounter/analysis/pull_cause.py

What ended a wipe: the source issue its collapse began with, or why none can be named. The rule is described, with
what it was tested on, in docs/encounter/analysis-rules.md ("What ended a pull").

The idea: take the players whose deaths lost the pull. For each, take the health they lost in their last ten seconds
and leave out what the same sources do to everyone all fight long. What is left says what killed the raid, and a
mechanic the raid failed counts for more than damage that was always coming.

``pull_cause`` first asks whether it was a loss at all, then runs ``_STEPS`` in order over one ``_Collapse``; the first
with an answer gives it. Each step is a function of its own and every number is in ``CauseLimits``, so a step can be
tightened or dropped alone.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Literal

from khadbot.encounter.analysis.cause_limits import DEFAULT_LIMITS, CauseLimits
from khadbot.encounter.analysis.health import SECOND_MS
from khadbot.encounter.analysis.pull_facts import MELEE, Death, Failure, PullFacts, Window, usual_damage
from khadbot.encounter.config_files import Mechanic

# ---------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------

CauseKind = Literal[
    "enrage",  # a boss enraged
    "off",  # the raid was pushed off the platform
    "failed",  # the raid failed a mechanic: no one player is charged
    "mistakes",  # players failed a mechanic
    "window",  # a damage window with fewer raid cooldowns up than it needs
    "heavy",  # damage nobody failed
    "spread",  # deaths added up one by one, most of all to one source
    "tanks",  # a tank died and melee hits did much of the rest
    "pair",  # two sources together
    "healing",  # health was down long before anyone died
]
NoCause = Literal[
    "short",  # over before it began
    "called",  # players died with no hit to explain it
    "stopped",  # it ended with few dead
    "mixed",  # several things at once, none of them enough
]


@dataclass(frozen=True)
class PullCause:
    """
    What ended a pull. ``kind`` names the cause and ``sources`` what it was, main one first; without one,
    ``reason`` says why nothing is claimed.
    """

    kind: CauseKind | None = None
    reason: NoCause | None = None
    sources: tuple[str, ...] = ()  # source keys (``PullFacts.sources``)
    t_ms: int | None = None  # when it began
    sure: bool = False  # "Lost to" rather than "Probably lost to"
    deaths: tuple[Death, ...] = ()  # the deaths that lost the pull
    hurt: tuple[Death, ...] = ()  # those the cause killed or badly hurt; for ``tanks``, that melee did
    # Other sources that killed or badly hurt players in it, the most harmful first.
    others: tuple[tuple[str, tuple[Death, ...]], ...] = ()
    healthy_ms: int | None = None  # when the living raid was last fine before them
    since_ms: int | None = None  # nothing older can have led to them
    failures: tuple[Failure, ...] = ()  # the cause's failures up to the last of those deaths
    window: Window | None = None  # its damage window that had too few raid cooldowns up
    tank: Death | None = None  # the tank whose death began it
    lost_ms: int | None = None  # when enough of the raid had died that the pull was lost
    score: float = 0.0


# ---------------------------------------------------------------------------
# The collapse
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Blame:
    """One source weighed as the cause."""

    source: str
    share: float  # its share of what killed the players, 0 to 1
    raid: tuple[Failure, ...]  # its failures charged to no one that can have started the collapse
    players: tuple[Failure, ...]  # and those charged to players
    score: float

    @property
    def failures(self) -> tuple[Failure, ...]:
        return self.raid + self.players


def _runs(deaths: Iterable[Death], gap_ms: int) -> list[list[Death]]:
    """Deaths split wherever more than ``gap_ms`` passes between two."""
    out: list[list[Death]] = []
    for d in deaths:
        if out and d.t_ms - out[-1][-1].t_ms <= gap_ms:
            out[-1].append(d)
        else:
            out.append([d])
    return out


class _Collapse:
    """The deaths that lost a pull and what each source had to do with them."""

    def __init__(self, facts: PullFacts, limits: CauseLimits, deaths: Sequence[Death], spread: bool, lost_ms: int):
        self.facts, self.limits = facts, limits
        self.deaths = tuple(deaths)
        self.spread = spread  # they never came together: deaths added up one by one
        self.lost_ms = lost_ms
        self.first_ms, self.last_ms = deaths[0].t_ms, deaths[-1].t_ms
        self.healthy_ms = self._last_healthy()
        self.since_ms = min(self.healthy_ms, self.first_ms) - limits.back_ms  # what can have started it is no older
        self.half_ms = deaths[(len(deaths) - 1) // 2].t_ms + limits.after_first_half_ms
        usual = usual_damage(facts, self.healthy_ms, limits.usual_span_ms)
        self.shares = [self._shares_of(d, usual) for d in deaths]
        self.share: Counter[str] = Counter()
        for shares in self.shares:
            for source, v in shares.items():
                self.share[source] += v / len(deaths)  # type: ignore[assignment]  # a Counter of shares, not counts
        self.blows = Counter(d.killer for d in deaths if d.killer is not None)

    def _last_healthy(self) -> int:
        second = min(self.first_ms // SECOND_MS, len(self.facts.seconds) - 1)
        while second > 0 and (self.facts.seconds[second].living_pct or 0) < self.limits.healthy_pct:
            second -= 1
        return second * SECOND_MS

    def _shares_of(self, death: Death, usual: dict[str, float]) -> dict[str, float]:
        """Each source's share of what killed the player, less what it always does."""
        over = {s: max(0.0, v - self.limits.usual_weight * usual.get(s, 0)) for s, v in death.fatal.items()}
        total = sum(over.values())
        return {s: v / total for s, v in over.items()} if total else {}

    # -- questions --------------------------------------------------------------

    def hurt_by(self, source: str) -> tuple[Death, ...]:
        """The deaths the source had a hand in."""
        return tuple(
            d
            for d, shares in zip(self.deaths, self.shares, strict=True)
            if shares.get(source, 0) >= self.limits.hand_share or d.killer == source
        )

    def enough(self, hurt: int) -> bool:
        return hurt >= max(self.limits.least_players, self.limits.hand_in * len(self.deaths))

    def failures(self, source: str, start_ms: int, end_ms: int) -> tuple[Failure, ...]:
        return tuple(f for f in self.facts.failures if f.source == source and start_ms <= f.t_ms <= end_ms)

    def nameable(self, source: str) -> bool:
        """Melee hits, and mechanics the encounter file calls minor, are never the cause themselves."""
        mechanic = self.facts.mechanics.get(source)
        return source != MELEE and not (mechanic is not None and mechanic.severity == "low")

    def _weigh(self, source: str) -> _Blame:
        lim = self.limits
        could = self.failures(source, self.since_ms, self.half_ms)
        steady = sum(f.raid for f in self.failures(source, 0, self.last_ms)) > lim.steady_failures
        raid = () if steady else tuple(f for f in could if f.raid)
        players = tuple(f for f in could if not f.raid)
        share = self.share[source]
        score = (share + self.blows[source] / len(self.deaths)) / 2 * (lim.failed_weight if raid or players else 1)
        return _Blame(source, share, raid, players, score)

    def _qualifies(self, b: _Blame) -> bool:
        lim = self.limits
        biggest = max((f.mean_pct for f in self.failures(b.source, self.since_ms, self.last_ms)), default=0)
        lethal = bool(b.failures) and self.blows[b.source] * 2 >= len(self.deaths) and biggest >= lim.lethal_pct
        least = lim.failed_share if b.failures else lim.source_share
        return (b.share >= least or lethal) and self.enough(len(self.hurt_by(b.source)))

    @cached_property
    def suspects(self) -> list[_Blame]:
        """The sources that could each be the cause alone, best first."""
        weighed = (self._weigh(s) for s in self.share if self.nameable(s))
        return sorted((b for b in weighed if self._qualifies(b)), key=lambda b: -b.score)

    def began(self, source: str, failures: Sequence[Failure] = ()) -> int:
        """When the source began the collapse: its first failure near the first death it had a hand in, else when the
        raid was last fine."""
        hurt = self.hurt_by(source)
        near = (hurt[0].t_ms if hurt else self.first_ms) - self.limits.back_ms
        times = [f.t_ms for f in failures if f.t_ms >= near] or [f.t_ms for f in failures]
        return times[0] if times else self.first_ms if self.spread else self.healthy_ms

    def others(self, sources: Sequence[str]) -> tuple[tuple[str, tuple[Death, ...]], ...]:
        rest = [(s, self.hurt_by(s)) for s, _ in self.share.most_common() if s not in sources and self.nameable(s)]
        return tuple((s, hurt) for s, hurt in rest if len(hurt) >= self.limits.least_players)

    def answer(self, kind: CauseKind, sources: Sequence[str], t_ms: int, hurt: Sequence[Death], **more) -> PullCause:
        return PullCause(
            kind=kind,
            sources=tuple(sources),
            t_ms=t_ms,
            deaths=self.deaths,
            hurt=tuple(hurt),
            others=self.others(sources),
            healthy_ms=self.healthy_ms,
            since_ms=self.since_ms,
            lost_ms=self.lost_ms,
            **more,
        )


# ---------------------------------------------------------------------------
# Was it a loss
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Loss:
    """A pull's deaths up to when it was lost."""

    lost: bool  # half the raid was dead at once
    lost_ms: int  # when they had, else the pull's end
    deaths: tuple[Death, ...]
    needed: float  # deaths a collapse takes

    @property
    def explained(self) -> list[Death]:
        return [d for d in self.deaths if not d.unexplained]


def _loss(facts: PullFacts, lim: CauseLimits) -> _Loss:
    count = math.ceil(lim.lost_share * len(facts.players))
    # Dead at the same time: a player who was brought back and died again is one of them once.
    lost_at = next((d.t_ms for d in facts.deaths if facts.dead_at(d.t_ms) >= count), None)
    lost_ms = lost_at if lost_at is not None else facts.duration_ms
    return _Loss(
        lost=lost_at is not None,
        lost_ms=lost_ms,
        deaths=tuple(d for d in facts.deaths if d.t_ms <= lost_ms + lim.tie_ms),
        needed=max(lim.least_players, lim.collapse_share * len(facts.players)),
    )


def _collapse(facts: PullFacts, lim: CauseLimits, loss: _Loss) -> _Collapse | None:
    """The biggest run of the deaths a hit explains, the later of two as big, or all of them when none is big enough.
    None when too few died to lose the pull."""
    deaths = loss.explained
    if len(loss.deaths) < loss.needed or not deaths:
        return None
    run = max(reversed(_runs(deaths, lim.gap_ms)), key=len)
    spread = len(run) < loss.needed
    return _Collapse(facts, lim, deaths if spread else run, spread, loss.lost_ms)


def _pushed_off(facts: PullFacts, lim: CauseLimits, loss: _Loss, collapse: _Collapse | None) -> PullCause | None:
    """
    The raid was pushed off the platform: most of the deaths that lost the pull happened off it, each just after the
    living had been moved as one faster than players run. Without such a push, players may have jumped.

    Not when the raid outright failed a mechanic that would be the cause itself. A mechanic the raid failed that hit
    most of the living as they were pushed is named as what threw them. A short pull is left out: the raid hasn't
    covered the platform yet, so its edge can't be told.
    """
    if facts.duration_ms < lim.short_ms:
        return None
    run = max(reversed(_runs(loss.deaths, lim.gap_ms)), key=len, default=[])
    off = [d for d in run if (d.raid_moved or 0) >= lim.push_yd_s]
    if len(off) < max(loss.needed, lim.off_share * len(run)):
        return None
    if collapse is not None and not collapse.spread and any(b.raid for b in collapse.suspects):
        return None
    first = off[0].t_ms
    threw = [
        f
        for f in facts.failures
        if f.raid
        and first - lim.push_before_ms <= f.t_ms <= first
        and len(f.hit) >= lim.lost_share * facts.alive_at(f.t_ms)
    ]
    return PullCause(
        kind="off",
        sources=tuple(dict.fromkeys(f.source for f in threw)),
        t_ms=threw[0].t_ms if threw else first,
        sure=True,
        deaths=tuple(run),
        hurt=tuple(off),
        failures=tuple(threw),
        lost_ms=loss.lost_ms,
    )


def _called(lim: CauseLimits, loss: _Loss) -> PullCause | None:
    """The last deaths have no hit to explain them, and too few others do: players jumped."""
    last = (_runs(loss.deaths, lim.gap_ms) or [[]])[-1]
    jumped = [d for d in last if d.unexplained]
    if len(jumped) < max(lim.least_players, lim.called_share * len(last)) or len(loss.explained) >= loss.needed:
        return None
    return PullCause(reason="called", t_ms=jumped[0].t_ms, deaths=tuple(last), hurt=tuple(jumped))


# ---------------------------------------------------------------------------
# The steps
# ---------------------------------------------------------------------------


def is_enrage(mechanic: Mechanic) -> bool:
    """
    Whether a mechanic is a boss's enrage: unavoidable, severe, and either a buff whose gain is a failure or, for the
    two files that give it no failure rule, named one by its ID.
    """
    if mechanic.kind != "unavoidable" or mechanic.severity != "high":
        return False
    rule = mechanic.failure.rule if mechanic.failure else None
    return rule == "enemy_aura_applied" or bool(re.search("enrage|berserk", mechanic.id))


def _enrage(c: _Collapse) -> PullCause | None:
    """A boss gained its enrage before the collapse, or the enrage did half the killing."""
    for m in (m for m in c.facts.mechanics.values() if is_enrage(m)):
        gains = c.facts.boss_gains.get(m.id, ())
        times = [g.t_ms for g in gains if c.since_ms <= g.t_ms <= c.first_ms + c.limits.enrage_late_ms]
        if not times and re.search("enrage|berserk", m.id) and c.blows[m.id] * 2 >= len(c.deaths):
            times = [d.t_ms for d in c.deaths if d.killer == m.id]
        if times:
            t = times[0] if len(times) * 2 >= len(c.deaths) else times[-1]
            return c.answer("enrage", [m.id], t, c.hurt_by(m.id), sure=True)
    return None


def _tank_died(c: _Collapse) -> PullCause | None:
    """A tank died, then melee hits did much of the killing; not when the raid outright failed a mechanic."""
    lim = c.limits
    if any(b.raid for b in c.suspects):
        return None
    until = c.lost_ms + lim.tie_ms
    for tank in c.facts.deaths:
        if tank.player_id not in c.facts.tanks or tank.unexplained:
            continue
        if not c.first_ms - lim.tank_gap_ms <= tank.t_ms <= min(c.last_ms, until):
            continue
        after = [
            (d, shares.get(MELEE, 0.0))
            for d, shares in zip(c.deaths, c.shares, strict=True)
            if d.t_ms > tank.t_ms and d.player_id not in c.facts.tanks
        ]
        meleed = [d for d, share in after if share >= lim.hand_share]
        if len(meleed) < max(lim.least_players, lim.melee_share * len(after)):
            continue
        melee = sum(share for _, share in after) / len(after)
        if c.suspects and melee < lim.melee_against_best * c.suspects[0].share:
            continue
        hits = {s: v for s, v in tank.last.items() if s != MELEE and v > 0}
        return c.answer("tanks", [max(hits, key=lambda s: hits[s])] if hits else [], tank.t_ms, meleed, tank=tank)
    return None


def _one_source(c: _Collapse) -> PullCause | None:
    """One source did enough alone. Its score is half its share of the fatal damage and half its share of the killing
    blows, and more if it was failed."""
    if not c.suspects:
        return None
    best = c.suspects[0]
    open_ = next(
        (w for w in c.facts.windows if w.source == best.source and not w.covered and c.since_ms <= w.t_ms <= c.last_ms),
        None,
    )
    kind: CauseKind
    if c.spread:
        kind, t = "spread", c.first_ms
    elif best.raid:
        kind, t = "failed", c.began(best.source, best.raid)
    elif best.players:
        kind, t = "mistakes", c.began(best.source, best.players)
    elif open_ is not None:
        kind, t = "window", open_.t_ms
    else:
        kind, t = "heavy", c.began(best.source)
    return c.answer(
        kind,
        [best.source],
        t,
        c.hurt_by(best.source),
        sure=best.score >= c.limits.sure_score,
        score=best.score,
        failures=c.failures(best.source, c.since_ms, c.last_ms),
        window=open_,
    )


def _two_together(c: _Collapse) -> PullCause | None:
    """Two sources did enough together, neither alone."""
    lim = c.limits
    two = [(s, v) for s, v in c.share.most_common() if c.nameable(s)][:2]
    if len(two) < 2 or two[0][1] + two[1][1] < lim.pair_share or two[1][1] < lim.failed_share:
        return None
    first, second = two[0][0], two[1][0]
    hurt = [
        d
        for d, shares in zip(c.deaths, c.shares, strict=True)
        if shares.get(first, 0) + shares.get(second, 0) >= lim.pair_hand_share
    ]
    if not c.enough(len(hurt)):
        return None
    return c.answer("pair", [first, second], c.began(first), hurt)


def _healing_behind(c: _Collapse) -> PullCause | None:
    """Health was down for a while before anyone died; names what it could not keep up with."""
    lim = c.limits
    top = [(s, v) for s, v in c.share.most_common() if s != MELEE][:2]
    if not top or c.first_ms - c.healthy_ms < lim.behind_ms or top[0][1] < lim.failed_share:
        return None
    return c.answer("healing", [s for s, _ in top], c.healthy_ms, ())


_STEPS: tuple[Callable[[_Collapse], PullCause | None], ...] = (
    _enrage,
    _tank_died,
    _one_source,
    _two_together,
    _healing_behind,
)


# What can be named on a pull shorter than ``short_ms``. In the opening seconds, damage nobody failed kills only a raid
# that wasn't fighting: a pull by accident, or one let go.
_SHORT_KINDS: frozenset[CauseKind] = frozenset({"enrage", "failed", "mistakes", "tanks"})


def pull_cause(facts: PullFacts, limits: CauseLimits = DEFAULT_LIMITS) -> PullCause:
    """What ended a wipe: the first step with an answer, or why there is none."""
    loss = _loss(facts, limits)
    short = facts.duration_ms < limits.short_ms
    if short and not loss.lost:
        return PullCause(reason="short", deaths=facts.deaths)
    collapse = _collapse(facts, limits, loss)
    if (cause := _pushed_off(facts, limits, loss, collapse) or _called(limits, loss)) is not None:
        return cause
    if collapse is None:
        return PullCause(reason="stopped", deaths=loss.deaths)
    cause = next((c for step in _STEPS if (c := step(collapse)) is not None), None)
    if cause is not None and not (short and cause.kind not in _SHORT_KINDS):
        return cause
    return PullCause(
        reason="short" if short else "mixed",
        deaths=collapse.deaths,
        others=collapse.others(()),
        healthy_ms=collapse.healthy_ms,
        since_ms=collapse.since_ms,
        lost_ms=collapse.lost_ms,
    )


__all__ = ["CauseKind", "NoCause", "PullCause", "is_enrage", "pull_cause"]
