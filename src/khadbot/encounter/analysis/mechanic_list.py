"""
encounter/analysis/mechanic_list.py

Which of a pull's mechanic failures stand out, and which are only counted (docs/encounter/mechanic-lists.md).

``mechanic_list`` sorts what the log holds under one ``MechanicLimits``; it changes no record. Every failure from before
the pull was decided ends up in it once, standing out for a reason or under the limits, so what a page leaves out can
always be counted. Failures are judged a player at a time: what one player failed in one occurrence is one ``Charged``.

What killed someone, and what counts as the raid's, are the death verdicts' answers (``death_verdicts``), so a mechanic
can't be deadly on one page and minor on another.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from khadbot.encounter.analysis.cause_limits import (
    DEFAULT_DEATH_LIMITS,
    DEFAULT_MECHANIC_LIMITS,
    DeathLimits,
    MechanicLimits,
)
from khadbot.encounter.analysis.death_verdicts import Judgement, Share, is_mass, passed
from khadbot.encounter.analysis.occurrences import MechanicOccurrence, basis, has_chances
from khadbot.encounter.analysis.pull_facts import PullFacts
from khadbot.encounter.config_files import EncounterFile, FailureRule, Mechanic, RuleName
from khadbot.encounter.models import MechanicStat, Ref

# ``killed``: it killed someone, or did much of the damage that did. ``raid``: charged to no one, or to many at once.
# ``job``: the mechanic keeps going wrong, whoever it falls on. ``repeat``: one player keeps failing it.
Reason = Literal["killed", "raid", "job", "repeat"]

# ``listed``: a failure stands out, or the pull's story names the mechanic. ``under``: every failure is under the limits.
# ``clean``: it came up, the log would show a failure, and there was none. ``none_logged``: no failure, under a rule whose
# clean occurrences leave no trace. ``unsettled``: the pull ended while it was still going. ``absent``: it never came up
# before the pull was decided. ``no_rule``: it has no failure rule.
MechanicGroup = Literal["listed", "under", "clean", "none_logged", "unsettled", "absent", "no_rule"]

# Rules whose failure is a job left undone. The log charges whoever it happened to, a different player each time, so no
# player repeats it however often it goes wrong.
JOB_RULES: frozenset[RuleName] = frozenset(
    {"debuff_duration_gt", "debuff_duration_lt", "aura_removed_by", "hits_on_non_tank", "hits_on_non_target"}
)


# ---------------------------------------------------------------------------
# What is listed
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Charged:
    """What one player, or no one (``actor_id`` None), is charged with in one occurrence."""

    occurrence: int  # ``MechanicOccurrence.n``
    actor_id: int | None
    failures: int  # before the pull was decided
    after: int  # and after it
    reason: Reason | None  # why it stands out; None when it is under the limits, or came after the pull was decided


@dataclass(frozen=True)
class Killed:
    """A death the mechanic's failures caused or did much of the damage for, as the death's verdict has it."""

    ref: Ref
    t_ms: int
    actor_id: int
    share: float  # of the damage that killed them, 0 to 1
    blow: bool  # it struck the killing blow
    after: bool  # they died once the pull was decided, so their death isn't judged


@dataclass(frozen=True)
class PlayerFailures:
    """One player's failures of one mechanic before the pull was decided."""

    actor_id: int
    failures: int
    occurrences: int  # how many occurrences they failed
    chances: int | None  # how many they could have failed; None where the log can't say
    stand_out: int  # of ``failures``
    failed_damage: int  # damage of the hits that are those failures


@dataclass(frozen=True)
class ListedMechanic:
    mechanic: Mechanic
    group: MechanicGroup
    named: bool  # the pull's story names it as the cause or as something to change
    occurrences: tuple[MechanicOccurrence, ...] = ()  # those the rule judged or a failure is in
    charged: tuple[Charged, ...] = ()
    kills: tuple[Killed, ...] = ()
    players: tuple[PlayerFailures, ...] = ()  # those charged before the pull was decided, most failures first
    hits: int = 0
    damage: int = 0

    @property
    def failures(self) -> int:
        """Failures from before the pull was decided."""
        return sum(c.failures for c in self.charged)

    @property
    def stand_out(self) -> int:
        return sum(c.failures for c in self.charged if c.reason is not None)

    @property
    def under(self) -> int:
        return self.failures - self.stand_out

    @property
    def after(self) -> int:
        return sum(c.after for c in self.charged)

    @property
    def judged(self) -> int:
        """Occurrences settled, clean or failed, before the pull was decided."""
        return sum(o.outcome in ("clean", "failed") and not o.after_wipe for o in self.occurrences)

    @property
    def failed(self) -> int:
        return sum(o.outcome == "failed" and not o.after_wipe for o in self.occurrences)

    @property
    def reasons(self) -> frozenset[Reason]:
        return frozenset(c.reason for c in self.charged if c.reason is not None and c.failures)

    def under_players(self) -> set[int]:
        """Who the failures under the limits are charged to."""
        return {c.actor_id for c in self.charged if c.reason is None and c.failures and c.actor_id is not None}


# ---------------------------------------------------------------------------
# One mechanic
# ---------------------------------------------------------------------------


def _kills(
    facts: PullFacts, judged: Sequence[Judgement], judged_to_ms: int | None, limits: DeathLimits
) -> dict[str, list[tuple[Killed, Share]]]:
    """Each mechanic's deaths: those its failures did enough of to decide a verdict, or struck the killing blow of."""
    out: dict[str, list[tuple[Killed, Share]]] = defaultdict(list)
    for d, j in zip(facts.deaths, judged, strict=True):
        after = judged_to_ms is not None and d.t_ms > judged_to_ms
        for s in j.shares:
            blow = s.blow_pct is not None
            if s.charges and (blow or passed(s, limits)):
                out[s.source].append((Killed(d.ref, d.t_ms, d.player_id, s.share, blow, after), s))
    return out


def _seq(ref: Ref) -> int:
    return int(ref.rsplit(":", 1)[1])


class _One:
    """One mechanic's failures, sorted."""

    def __init__(
        self,
        rule: FailureRule,
        occurrences: Sequence[MechanicOccurrence],
        kills: Sequence[tuple[Killed, Share]],
        facts: PullFacts,
        limits: MechanicLimits,
        deaths: DeathLimits,
    ) -> None:
        self.rule, self.occurrences, self.facts, self.limits, self.deaths = rule, occurrences, facts, limits, deaths
        self.rows = sorted((x for o in occurrences for x in o.failure_rows), key=lambda x: (x.t_ms, x.seq))
        self.deadly: set[tuple[int, int | None]] = set()  # (occurrence, player) whose failures killed someone
        self.kills = tuple(k for k, share in kills if self._caused(share))
        settled = [o for o in occurrences if o.outcome in ("clean", "failed") and not o.after_wipe]
        self.judged = len(settled)
        self.failed = sum(o.outcome == "failed" for o in settled)
        self.failed_by: Counter[int] = Counter()
        self.chances: Counter[int] = Counter()
        self.failures: Counter[int] = Counter()
        self.failed_damage: Counter[int] = Counter()
        for o in occurrences:
            settles = o.outcome in ("clean", "failed")
            for p in o.players:
                before = p.failures - p.failures_after
                self.failures[p.actor_id] += before
                self.failed_damage[p.actor_id] += p.failed_damage - p.failed_damage_after
                self.failed_by[p.actor_id] += before > 0
                # Their own failure dates a chance they failed; the occurrence's dates one they got right.
                late = p.failures_after == p.failures if p.failures else o.after_wipe
                self.chances[p.actor_id] += settles and p.could and not late

    def _caused(self, share: Share) -> bool:
        """
        Mark the failures behind a death as deadly, a player's failures in one occurrence together; False when all of
        them came after the pull was decided.
        """
        of = {x.seq: (o.n, x.blamed_id, x.after) for o in self.occurrences for x in o.failure_rows}
        before = False
        for c in share.charges:
            # A failed stack is charged by any later stack's row; the failure itself is its occurrence's.
            found = of.get(_seq(c.ref)) or (of.get(c.cluster) if c.cluster is not None else None)
            if found is not None and not found[2]:
                self.deadly.add(found[:2])
                before = True
        return before

    def _many(self, t_ms: int) -> bool:
        """Whether the players charged around ``t_ms`` were so many at once that it was the raid's."""
        near = [x for x in self.rows if abs(x.t_ms - t_ms) <= self.deaths.mass_ms]
        players = {x.blamed_id for x in near if x.blamed_id is not None}
        return is_mass(len(players), self.facts.alive_at(near[0].t_ms - 1), self.deaths)

    def _keeps_failing(self, player: int) -> bool:
        times = self.failed_by[player]
        of = self.chances[player] if has_chances(self.rule) else self.judged
        often = times >= self.limits.often_failures
        return often or (times >= self.limits.own_failures and times > self.limits.own_share * of)

    def _goes_wrong(self) -> bool:
        return self.failed >= self.limits.job_failures and self.failed > self.limits.job_share * self.judged

    def _reason(self, n: int, player: int | None, times: Collection[int]) -> Reason | None:
        if (n, player) in self.deadly:
            return "killed"
        if player is None or any(self._many(t) for t in times):
            return "raid"
        if self.rule.rule in JOB_RULES:
            return "job" if self._goes_wrong() else None
        return "repeat" if self._keeps_failing(player) else None

    def charged(self) -> tuple[Charged, ...]:
        out = []
        for o in self.occurrences:
            rows = defaultdict(list)
            for x in o.failure_rows:
                rows[x.blamed_id].append(x)
            for player, mine in sorted(rows.items(), key=lambda kv: (kv[0] is None, kv[0] or 0)):
                before = [x.t_ms for x in mine if not x.after]
                reason = self._reason(o.n, player, set(before)) if before else None
                out.append(Charged(o.n, player, len(before), len(mine) - len(before), reason))
        return tuple(out)

    def players(self, charged: Sequence[Charged]) -> tuple[PlayerFailures, ...]:
        stand_out: Counter[int] = Counter()
        for c in charged:
            if c.actor_id is not None and c.reason is not None:
                stand_out[c.actor_id] += c.failures
        rate = has_chances(self.rule)
        found = [
            PlayerFailures(
                p, n, self.failed_by[p], self.chances[p] if rate else None, stand_out[p], self.failed_damage[p]
            )
            for p, n in self.failures.items()
            if n
        ]
        return tuple(sorted(found, key=lambda p: (-p.stand_out, -p.failures, p.actor_id)))


def _group(m: ListedMechanic) -> MechanicGroup:
    assert m.mechanic.failure is not None
    if m.stand_out or (m.named and m.failures):
        return "listed"
    if m.failures:
        return "under"
    if basis(m.mechanic.failure) == "failures_only":
        return "none_logged"
    if m.judged:
        return "clean"
    return "unsettled" if any(o.outcome == "unresolved" for o in m.occurrences) else "absent"


# ---------------------------------------------------------------------------
# A pull
# ---------------------------------------------------------------------------


def _order(m: ListedMechanic, cause: Sequence[str]) -> tuple:
    """Ended the pull, killed someone, the raid's, kept going wrong, kept being failed; then by how much."""
    rank = {"killed": 1, "raid": 2, "job": 3, "repeat": 4}
    first = 0 if m.mechanic.id in cause and m.failures else min((rank[x] for x in m.reasons), default=5)
    judged = [k for k in m.kills if not k.after]
    return (m.group != "listed", first, -sum(k.blow for k in judged), -len(judged), -m.stand_out, -m.failures)


def mechanic_list(
    enc: EncounterFile,
    occurrences: Sequence[MechanicOccurrence],
    facts: PullFacts,
    judged: Sequence[Judgement],
    *,
    judged_to_ms: int | None = None,
    cause: Sequence[str] = (),
    changes: Collection[str] = (),
    stats: Sequence[MechanicStat] = (),
    limits: MechanicLimits = DEFAULT_MECHANIC_LIMITS,
    deaths: DeathLimits = DEFAULT_DEATH_LIMITS,
) -> tuple[ListedMechanic, ...]:
    """
    Every mechanic of the pull that came up or has a failure rule: the listed ones in the order to read them, then the
    rest by failures.

    Args:
        enc: The pull's encounter file.
        occurrences: ``mechanic_occurrences``' answer.
        facts: The pull's facts, for its deaths and who was alive.
        judged: A judgement for each of ``facts.deaths``, by the same ``deaths`` limits.
        judged_to_ms: The last moment a death is judged (``death_verdicts.Groups``); None when all are.
        cause: The mechanics the pull's story names as what ended it, the main one first.
        changes: The mechanics it names as something to change. Both kinds are listed if they were failed at all.
        stats: The pull's mechanic records, for hits and damage.
        limits: When a charged failure stands out.
        deaths: What counts as having killed someone, and as the raid's.
    """
    by_mechanic: Mapping[str, list[MechanicOccurrence]] = defaultdict(list)
    for o in occurrences:
        if o.part == "judged" and o.outcome != "not_judged":
            by_mechanic[o.mechanic_id].append(o)
    kills = _kills(facts, judged, judged_to_ms, deaths)
    known = {s.mechanic_id: s for s in stats}
    out = []
    for m in enc.mechanics:
        stat = known.get(m.id)
        hits, damage = (stat.hits, stat.damage_taken) if stat else (0, 0)
        named = m.id in cause or m.id in changes
        if m.failure is None:
            if hits:
                out.append(ListedMechanic(m, "no_rule", named, hits=hits, damage=damage))
            continue
        found = by_mechanic[m.id]
        one = _One(m.failure, found, kills.get(m.id, ()), facts, limits, deaths)
        charged = one.charged()
        listed = ListedMechanic(
            mechanic=m,
            group="under",
            named=named,
            occurrences=tuple(found),
            charged=charged,
            kills=one.kills,
            players=one.players(charged),
            hits=hits,
            damage=damage,
        )
        out.append(replace(listed, group=_group(listed)))
    return tuple(sorted(out, key=lambda x: _order(x, cause)))


__all__ = [
    "JOB_RULES",
    "Charged",
    "Killed",
    "ListedMechanic",
    "MechanicGroup",
    "PlayerFailures",
    "Reason",
    "mechanic_list",
]
