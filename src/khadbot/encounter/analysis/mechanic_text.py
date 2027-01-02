"""
encounter/analysis/mechanic_text.py

Words a pull's mechanic list (``mechanic_list``) and defines the models it is served as. Sentences are parts with the
refs they rest on, like the pull's story (``story_text``), and every number in one is also a field beside it.

Four things are never said: that a mechanic went well when its log can't show a clean occurrence, that a player is at
fault where the rule charges no one, "of N" where the log can't say how many there were, and how many failures stand out
without how many don't.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.cause_limits import DEFAULT_MECHANIC_LIMITS, MechanicLimits
from khadbot.encounter.analysis.debuff_waits import Wait, dispelled_by
from khadbot.encounter.analysis.friendly_damage import classified_hits
from khadbot.encounter.analysis.mechanic_list import (
    Charged,
    Killed,
    ListedMechanic,
    MechanicGroup,
    Reason,
)
from khadbot.encounter.analysis.occurrences import MechanicOccurrence, basis, charges
from khadbot.encounter.analysis.story_text import (
    Piece,
    PullStory,
    Sentence,
    StoryPart,
    count,
    listed,
    player,
    say,
)
from khadbot.encounter.config_files import FailureRule, FriendlyDamageRegistry, RuleName
from khadbot.encounter.models import Ref, make_ref

if TYPE_CHECKING:
    from khadbot.encounter.digest import PullRecords

_NAMES = 3  # players or mechanics named before the rest are counted

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class MechanicReading(BaseModel):
    """One player in one occurrence, or no one (``actor_id`` null) for failures charged to nobody."""

    actor_id: int | None
    failures: int = Field(description="Failures charged to them before the pull was decided")
    failures_after_wipe: int = Field(description="Failures charged to them after it was decided; not in `failures`")
    reason: Reason | None = Field(
        description="Why those failures stand out: `killed` someone, or did enough of the damage that did; `raid`: "
        "charged to no one, or to many players at once; `job`: the mechanic went wrong again and again; `repeat`: the "
        "player failed it again and again. Null when they are under the limits, came after the pull was decided, or "
        "there are none"
    )
    hit: bool = Field(description="The mechanic hit them in this occurrence")
    measured: float | None = Field(
        description="The number the rule judged them by: hit size before absorbs, highest stacks, or the debuff's or "
        "gap's ms; null when the rule has none"
    )
    dispelled_by: int | None = Field(
        description="Under `debuff_duration_gt`, the player who dispelled the measured debuff, a pet's owner for a pet; "
        "null when the log has no dispel for it, and under other rules"
    )
    dist_yd: float | None = Field(description="The distance the rule used, in yards; null when it used none")


class MechanicTime(BaseModel):
    """One time the mechanic's rule was put to the raid."""

    n: int = Field(description="1-based in time order among the pull's occurrences of this mechanic")
    ref: Ref = Field(description="The `event` ref of its first row")
    t_ms: int = Field(description="ms from fight start")
    end_ms: int = Field(description="ms from fight start of its last row; for casts, when the last was settled")
    outcome: Literal["clean", "failed", "unresolved"] = Field(
        description="`unresolved`: the pull ended while a cast could still finish, so neither clean nor failed"
    )
    after_wipe: bool = Field(description="Its failure, or a clean one's settling, came after the pull was decided")
    measured: float | None = Field(
        description="Players soaking, casts completed, or ms an enemy kept the aura; null for other rules"
    )
    started: int | None = Field(description="Casts begun, for cast rules")
    damage: int = Field(description="Damage its hits did")
    players: list[MechanicReading] = Field(
        description="Everyone charged, and players hit or with a measured number or distance"
    )


class MechanicDeath(BaseModel):
    """A death the mechanic's failures struck the killing blow of, or did much of the damage for."""

    ref: Ref
    t_ms: int = Field(description="ms from fight start")
    actor_id: int
    share: float = Field(description="Its share of the damage that killed them, 0 to 1, as the death's verdict has it")
    blow: bool = Field(description="It struck the killing blow; without it, it only helped")
    after_wipe: bool = Field(description="They died once the pull was decided")


class MechanicPlayer(BaseModel):
    """One player's failures of the mechanic before the pull was decided."""

    actor_id: int
    failures: int
    occurrences: int = Field(description="How many of its occurrences they failed")
    chances: int | None = Field(description="How many they could have failed; null where the log can't say")
    stand_out: int = Field(description="Of `failures`, those that stand out")
    failed_damage: int = Field(description="Damage of the hits that are those failures; 0 where a failure is no hit")


class PullPlayer(BaseModel):
    """One player who was in the pull."""

    actor_id: int
    name: str
    class_name: str | None
    role: Literal["tank", "healer", "damage"] | None = Field(
        description="From the specialization the pull stored; without one, `tank` for who took the boss's swings, "
        "then `healer` for who cast a raid or external defensive in this pull that only healing specializations can "
        "have, else null: not known"
    )


class RuleLimit(BaseModel):
    """The number the encounter file's failure rule judges an occurrence by."""

    value: int | None = Field(description="A count (hits, soakers, stacks) or a hit size; null when the rule has none")
    ms: int | None = Field(description="A length of time, ms; null when the rule has none")


class PullMechanic(BaseModel):
    mechanic_id: str
    name: str
    group: MechanicGroup = Field(
        description="`listed`: a failure stands out, or the pull's story names it. `under`: it was failed, always "
        "under the limits. `clean`: it came up and nobody failed it. `none_logged`: no failure, but the log shows "
        "this one only when it is failed, so it isn't called clean. `unsettled`: the pull ended while it was still "
        "going. `absent`: it never came up before the pull was decided. `no_rule`: it has no failure rule"
    )
    ended: bool = Field(description="The pull's story names it as what ended the pull")
    rule: RuleName | None = Field(description="The failure rule's type; null without one")
    limit: RuleLimit | None = Field(description="What the rule judges an occurrence by; null without a rule")
    basis: Literal["all", "failures_only"] | None = Field(
        description="`failures_only`: the log records an occurrence only when somebody got it wrong, so no `N of M`"
    )
    charges: bool = Field(description="Whether the rule charges a player")
    why_no_one: str | None = Field(description="Why no player can be charged; null when the rule charges one")
    failures: int = Field(description="Failures before the pull was decided")
    stand_out: int = Field(description="Of `failures`, those that stand out")
    under: int = Field(description="Of `failures`, those under the limits; the two add up")
    under_players: int = Field(description="How many players the failures under the limits are charged to")
    after_wipe: int = Field(description="Failures after the pull was decided; not in `failures`")
    judged: int = Field(description="Clean and failed occurrences before the pull was decided")
    failed: int = Field(description="Of `judged`, the failed ones")
    hits: int = Field(description="Its hits on players, the whole pull")
    damage: int = Field(description="Its damage to players, the whole pull")
    text: list[Sentence] = Field(description="What it did, for a listed mechanic")
    deaths: list[MechanicDeath]
    players: list[MechanicPlayer] = Field(description="Players charged, those whose failures stand out first")
    occurrences: list[MechanicTime] = Field(description="In time order")


class AbilityTaken(BaseModel):
    """What one enemy ability did to the players before the pull was decided."""

    ability_id: int
    name: str | None
    damage: int
    hits: int
    players: int = Field(description="Players it hit")
    killing_blows: int


class AbilitiesTaken(BaseModel):
    """The damage players took, by ability: all that can be said of a boss with no encounter file."""

    abilities: list[AbilityTaken] = Field(description="Most damage first")
    own_damage: int = Field(description="Damage players and their pets did to players, which is not in the list")


class MechanicCounts(BaseModel):
    """The pull's failures. `failures` is `stand_out` plus `under`; `after_wipe` is apart."""

    failures: int = Field(description="Before the pull was decided")
    stand_out: int
    under: int
    after_wipe: int
    killed: int
    raid: int
    job: int
    repeat: int


class PullMechanics(BaseModel):
    """A pull's mechanics: which failures stand out, and how many more there were."""

    pull_key: str
    outcome: Literal["wipe", "kill"]
    has_encounter_file: bool = Field(
        description="Without one nothing is known to be a failure, so there are only `abilities`"
    )
    headline: Sentence
    summary: Sentence = Field(description="How many failures there were, how many stand out and how many don't")
    largest_under: Sentence | None = Field(
        description="The mechanic with most failures under the limits; null when there are none"
    )
    limits: MechanicLimits = Field(description="The numbers the failures were sorted by")
    limits_text: list[str] = Field(description="What makes a failure stand out, in words")
    counts: MechanicCounts
    mechanics: list[PullMechanic] = Field(description="The listed ones in the order to read them, then the rest")
    taken: AbilitiesTaken | None = Field(description="Damage by ability, only without an encounter file")
    players: list[PullPlayer] = Field(description="Everyone who was in the pull, by actor ID")


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------

_WHY_NO_ONE: dict[RuleName, str] = {
    "soak_count_lt": "The log shows who stood in it, not who should have.",
    "cast_completed": "The log shows the cast finishing, not who should have stopped it.",
    "not_interrupted": "The log shows the cast finishing, not who should have interrupted it.",
    "debuff_stacks_gt": "The log shows who carried it, not who should have taken it from them.",
    "enemy_aura_applied": "The log shows the enemy gaining it, not who should have prevented it.",
    "per_cluster": "It is the raid's to handle, so its rule charges no one player.",
}

# What one failure charged to no one is called, by its rule.
_WENT_WRONG: dict[RuleName, str] = {
    "cast_completed": "It finished casting",
    "not_interrupted": "It was not interrupted",
    "soak_count_lt": "Too few players soaked it",
    "debuff_stacks_gt": "It stacked too high",
    "enemy_aura_applied": "It went up on an enemy",
}

# The cast rules, whose one occurrence can be a set of casts begun together, and what each of their failures is.
_CASTS: dict[RuleName, str] = {"cast_completed": "finished", "not_interrupted": "went uninterrupted"}

# Causes that say the mechanic itself lost the pull. Under the others it is only the largest part of what did.
_ENDED_IT = frozenset({"enrage", "failed", "mistakes", "window", "heavy", "pair"})


def times(n: int) -> StoryPart:
    text = {1: "once", 2: "twice"}.get(n, f"{n} times")
    return StoryPart(text=text, kind="count", value=n)


def limits_text(limits: MechanicLimits) -> list[str]:
    """What makes a failure stand out, in plain words."""
    return [
        "It killed someone, or did much of the damage that did.",
        "It is charged to no one, or to many players at once.",
        f"One player failed the mechanic at least {limits.often_failures} times, or at least {limits.own_failures} "
        f"times and on more than {limits.own_share:.0%} of their chances. Where the log can't show their chances, it is "
        f"more than {limits.own_share:.0%} of the times anyone failed it.",
        "It is a job left undone, such as a late dispel or a hit that was the tank's to take, and the mechanic went "
        f"wrong at least {limits.job_failures} times and more than {limits.job_share:.0%} of the time.",
    ]


def _unsettled(m: ListedMechanic) -> int:
    """Occurrences still open when the pull ended, before it was decided."""
    return sum(o.outcome == "unresolved" and not o.after_wipe for o in m.occurrences)


def _in_sets(m: ListedMechanic) -> bool:
    """Whether the mechanic is judged on casts that begin together, so one time it came up can be several casts."""
    rule = m.mechanic.failure
    return rule is not None and rule.rule in _CASTS and any((o.started or 0) > 1 for o in m.occurrences)


class _Words:
    def __init__(self, r: PullRecords, mechanics: Sequence[ListedMechanic], story: PullStory, limits: MechanicLimits):
        self.r, self.mechanics, self.story, self.limits = r, mechanics, story, limits
        self.key = r.pull.pull_key
        self.pull_ref = make_ref(self.key, "pull")
        self.names = {a.actor_id: a.name for a in r.actors}
        self.cause = [s.id for s in story.sources if s.kind == "mechanic"]

    # -- pieces -----------------------------------------------------------------

    def ref(self, m: ListedMechanic) -> Ref:
        return make_ref(self.key, "mech", m.mechanic.id)

    @staticmethod
    def named(m: ListedMechanic) -> StoryPart:
        return StoryPart(text=m.mechanic.name, kind="mechanic", id=m.mechanic.id)

    def people(self, ids: Sequence[int]) -> list[str | StoryPart]:
        return listed([player(i, self.names.get(i, f"actor-{i}")) for i in dict.fromkeys(ids)], _NAMES)

    def ended(self, m: ListedMechanic) -> bool:
        return m.mechanic.id in self.cause and m.failures > 0

    # -- the page ---------------------------------------------------------------

    def headline(self) -> Sentence:
        """
        The one thing to know. It never counts what stands out: ``summary``, right under it, says that beside the rest.
        """
        shown = [m for m in self.mechanics if m.group == "listed"]
        if not shown:
            return say([self.pull_ref], "No failed mechanic stands out.")
        if ended := [m for m in shown if self.ended(m)]:
            names = listed([self.named(m) for m in ended])
            return say([self.ref(m) for m in ended], names, f" {self._ended()}.")
        top = shown[0]
        if died := [k for k in top.kills if not k.after]:
            blows = [k for k in died if k.blow]
            did = " killed " if blows else " helped kill "
            n = len({k.actor_id for k in (blows or died)})
            return say([self.ref(top), *(k.ref for k in died)], self.named(top), did, count(n, "player"), ".")
        names = listed([self.named(m) for m in shown], _NAMES)
        verb = "stands" if len(shown) == 1 else "stand"
        none = "it killed no one" if len(shown) == 1 else "none of them killed anyone"
        killed = any(m.kills for m in shown)
        return say([self.ref(m) for m in shown], names, f" {verb} out{'' if killed else f'; {none}'}.")

    def _ended(self) -> str:
        if self.story.cause in _ENDED_IT:
            return "ended the pull" if self.story.sure else "probably ended the pull"
        return "had the largest part in how the pull ended"

    def summary(self, c: MechanicCounts) -> Sentence:
        when = " before the wipe was decided" if self.story.outcome == "wipe" else ""
        if not c.failures:
            return say([self.pull_ref], f"The log shows no failure{when or ' this pull'}.")
        head: list[str | StoryPart] = [count(c.failures, "failure"), f"{when}: "]
        if not c.under:
            text = "it stands out." if c.failures == 1 else "all of them stand out."
            return say([self.pull_ref], *head, text)
        are = "are" if c.under > 1 else "is"
        if not c.stand_out:
            return say([self.pull_ref], *head, "none stands out, and ", count(c.under), f" {are} under the limits.")
        out = " stand out, and " if c.stand_out > 1 else " stands out, and "
        under = [count(c.under), f" more {are} under the limits."]
        return say([self.pull_ref], *head, count(c.stand_out), out, *under)

    def largest_under(self) -> Sentence | None:
        found = [m for m in self.mechanics if m.under]
        if not found:
            return None
        top = max(found, key=lambda m: m.under)
        by = [count(top.under), " by ", count(len(top.under_players()), "player")]
        # Always "under the limits": alone, "the most" would read as the most of all the pull's failures.
        lead: list[str | StoryPart] = ["All of those under the limits are "]
        if len(found) > 1:
            lead = ["Of the ", count(sum(m.under for m in found)), " under the limits, the most are "]
        return say([self.ref(top)], *lead, self.named(top), ", ", *by, ".")

    # -- one mechanic -----------------------------------------------------------

    def mechanic(self, m: ListedMechanic) -> list[Sentence]:
        if m.group != "listed":
            return []
        out = []
        if self.ended(m):
            text = self._ended()
            out.append(say([self.ref(m)], f"{text[0].upper()}{text[1:]}."))
        out += self.deaths(m.kills)
        if not m.stand_out:
            each = "Its failure is" if m.failures == 1 else "Each of its failures is"
            out.append(say([self.ref(m)], f"{each} under the limits, but Summary names it."))
        out.append(self.how_often(m))
        if unsettled := _unsettled(m):  # how often counts only the settled ones, and the page draws them all
            other = count(unsettled, "other set" if _in_sets(m) else "other")
            out.append(say([self.ref(m)], other, " hadn't settled when the pull ended."))
        return out

    def deaths(self, kills: Sequence[Killed]) -> list[Sentence]:
        out = []
        judged = [k for k in kills if not k.after]
        for lead, found in (
            ("Killed ", [k for k in judged if k.blow]),
            ("Helped kill ", [k for k in judged if not k.blow]),
        ):
            if found:
                out.append(say([k.ref for k in found], lead, self.people([k.actor_id for k in found]), "."))
        if later := [k for k in kills if k.after]:
            text = [count(len(later), "death"), " after the pull was decided."]
            out.append(say([k.ref for k in later], *("It also led to " if judged else "It led to ", *text)))
        return out

    def how_often(self, m: ListedMechanic) -> Sentence:
        """
        How often it went wrong, over how often it came up where the log can say. The failures it counts are those the
        occurrences hold together, never the occurrences alone, so it can't say fewer than their cells do.
        """
        rule = m.mechanic.failure
        assert rule is not None
        refs = [self.ref(m)]
        by = {c.actor_id for c in m.charged if c.failures and c.actor_id is not None}
        known = basis(rule) == "all"
        if not by:
            if _in_sets(m):
                return say(refs, count(m.failures, "cast"), f" {_CASTS[rule.rule]}, ", *self._sets(m), ".")
            did = _WENT_WRONG.get(rule.rule, "It went wrong")
            if not known:
                return say(refs, f"{did} ", times(m.failures), ".")
            if m.failures != m.failed:
                if m.judged == 1:
                    return say(refs, f"{did} ", times(m.failures), ", at one time.")
                of = [count(m.failed), " of the ", count(m.judged, "time")]
                return say(refs, f"{did} ", times(m.failures), ", in ", *of, " it came up.")
            if m.judged == 1:
                return say(refs, f"{did} once." if _unsettled(m) else f"{did} the one time it came up.")
            return say(refs, f"{did} ", count(m.failed), " of the ", count(m.judged, "time"), " it came up.")
        who: list[str | StoryPart] = [count(m.failures, "failure"), " by ", count(len(by), "player")]
        if known and m.judged == 1:
            return say(refs, *who, ", all at one time." if _unsettled(m) else ", the one time it came up.")
        if known and m.failed == m.judged:
            return say(refs, *who, ", in every one of the ", count(m.judged, "time"), " it came up.")
        if known:
            return say(refs, *who, ", in ", count(m.failed), " of the ", count(m.judged, "time"), " it came up.")
        if m.failed == 1:
            return say(refs, *who, *([", all at one time."] if m.failures > 1 else ["."]))
        return say(refs, *who, ", at ", count(m.failed, "separate time"), ".")

    @staticmethod
    def _sets(m: ListedMechanic) -> list[str | StoryPart]:
        """Which sets the failed casts were in, of those that settled."""
        if m.judged == 1:
            return ["in one set" if _unsettled(m) else "in the only set"]
        if m.failed == m.judged:
            return ["in both sets"] if m.judged == 2 else ["in all ", count(m.judged, "set")]
        return ["in ", count(m.failed), " of the ", count(m.judged, "set")]


# ---------------------------------------------------------------------------
# The pull
# ---------------------------------------------------------------------------


def _times(m: ListedMechanic, key: str, dispellers: Mapping[Wait, int]) -> list[MechanicTime]:
    charged: dict[int, dict[int | None, Charged]] = {}
    for c in m.charged:
        charged.setdefault(c.occurrence, {})[c.actor_id] = c
    return [_time(o, charged.get(o.n, {}), key, dispellers) for o in m.occurrences]


def _time(
    o: MechanicOccurrence, charged: dict[int | None, Charged], key: str, dispellers: Mapping[Wait, int]
) -> MechanicTime:
    tallies = {p.actor_id: p for p in o.players}
    readings = []
    for actor in [*tallies, *(a for a in charged if a not in tallies)]:
        p, c = tallies.get(actor) if actor is not None else None, charged.get(actor)
        if c is None and (p is None or not (p.hits or p.measured is not None or p.dist_yd is not None)):
            continue  # they could have failed it, and did nothing worth a line
        readings.append(
            MechanicReading(
                actor_id=actor,
                failures=c.failures if c else 0,
                failures_after_wipe=c.after if c else 0,
                reason=c.reason if c else None,
                hit=p is not None and p.hits > 0,
                measured=p.measured if p else None,
                dispelled_by=dispellers.get((o.mechanic_id, o.n, actor)) if actor is not None else None,
                dist_yd=p.dist_yd if p else None,
            )
        )
    assert o.outcome != "not_judged"
    return MechanicTime(
        n=o.n,
        ref=make_ref(key, "event", o.seq),
        t_ms=o.t_ms,
        end_ms=o.end_ms,
        outcome=o.outcome,
        after_wipe=o.after_wipe,
        measured=o.measured,
        started=o.started,
        damage=o.damage,
        players=readings,
    )


def _counts(mechanics: Sequence[ListedMechanic]) -> MechanicCounts:
    def because(reason: Reason) -> int:
        return sum(c.failures for m in mechanics for c in m.charged if c.reason == reason)

    return MechanicCounts(
        failures=sum(m.failures for m in mechanics),
        stand_out=sum(m.stand_out for m in mechanics),
        under=sum(m.under for m in mechanics),
        after_wipe=sum(m.after for m in mechanics),
        killed=because("killed"),
        raid=because("raid"),
        job=because("job"),
        repeat=because("repeat"),
    )


def _mechanic(m: ListedMechanic, words: _Words, dispellers: Mapping[Wait, int]) -> PullMechanic:
    rule = m.mechanic.failure
    return PullMechanic(
        mechanic_id=m.mechanic.id,
        name=m.mechanic.name,
        group=m.group,
        ended=words.ended(m),
        rule=rule.rule if rule else None,
        limit=RuleLimit(value=rule.value, ms=rule.ms) if rule else None,
        basis=basis(rule) if rule else None,
        charges=rule is not None and charges(rule),
        why_no_one=why_no_one(rule.rule) if rule and not charges(rule) else None,
        failures=m.failures,
        stand_out=m.stand_out,
        under=m.under,
        under_players=len(m.under_players()),
        after_wipe=m.after,
        judged=m.judged,
        failed=m.failed,
        hits=m.hits,
        damage=m.damage,
        text=words.mechanic(m),
        deaths=[
            MechanicDeath(ref=k.ref, t_ms=k.t_ms, actor_id=k.actor_id, share=k.share, blow=k.blow, after_wipe=k.after)
            for k in m.kills
        ],
        players=[
            MechanicPlayer(
                actor_id=p.actor_id,
                failures=p.failures,
                occurrences=p.occurrences,
                chances=p.chances,
                stand_out=p.stand_out,
                failed_damage=p.failed_damage,
            )
            for p in m.players
        ],
        occurrences=_times(m, words.key, dispellers),
    )


def why_no_one(rule: RuleName) -> str:
    return _WHY_NO_ONE.get(rule, "Its rule charges no one player.")


def pull_mechanics(
    r: PullRecords,
    mechanics: Sequence[ListedMechanic],
    story: PullStory,
    limits: MechanicLimits = DEFAULT_MECHANIC_LIMITS,
    *,
    players: Sequence[PullPlayer] = (),
) -> PullMechanics:
    """
    A pull's mechanics, worded.

    Args:
        r: The pull's records.
        mechanics: ``mechanic_list``'s answer.
        story: The pull's story, for what ended it.
        limits: What ``mechanics`` were sorted by.
        players: Who was in the pull, served as they are.
    """
    words = _Words(r, mechanics, story, limits)
    counts = _counts(mechanics)
    dispellers = dispelled_by(r, mechanics)
    return PullMechanics(
        pull_key=words.key,
        outcome=story.outcome,
        has_encounter_file=True,
        headline=words.headline(),
        summary=words.summary(counts),
        largest_under=words.largest_under(),
        limits=limits,
        limits_text=limits_text(limits),
        counts=counts,
        mechanics=[_mechanic(m, words, dispellers) for m in mechanics],
        taken=None,
        players=list(players),
    )


# ---------------------------------------------------------------------------
# A night
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NightFigures:
    """One mechanic over the pulls of a night that are worked out, before each was decided."""

    wipes: int
    kills: int
    wipes_failed: int
    wipes_failed_after: int  # other wipes, failed only once they were decided
    kills_failed: int
    judged: int  # clean and failed occurrences
    finished: tuple[int, ...] = ()  # for cast rules, the casts finished in each failed occurrence
    several: bool = False  # and whether an occurrence of it can be more than one cast


def night_summary(rule: FailureRule, refs: Sequence[Ref], n: NightFigures) -> list[Sentence]:
    """
    How the mechanic went over a night: how many wipes failed it, whether a kill did, and for casts begun together how
    many of them it took. ``refs`` are the records it is counted from; empty when no pull is worked out.
    """
    if not n.wipes + n.kills:
        return []
    if not n.wipes_failed + n.kills_failed:
        out = [_never_failed(rule, refs, n)]
    else:
        wipes: list[str | StoryPart] = [count(n.wipes_failed), " of ", count(n.wipes, "wipe")]
        out = [say(refs, "Failed ", *(["in ", *wipes, _join(n)] if n.wipes else ["on "]), *_kills_said(n), ".")]
    if n.wipes_failed_after:
        more = "more wipe" if n.wipes_failed else "wipe"
        failed = count(n.wipes_failed_after, more)
        out.append(say(refs, failed, " failed it only after the pull was decided, which isn't counted."))
    if n.several and len(n.finished) > 1:
        usual, sets = Counter(n.finished).most_common(1)[0]
        did = "just one cast finish" if usual == 1 else f"{usual} casts finish"
        lead = ["Every failed set"] if sets == len(n.finished) else [count(sets), " of the ", count(len(n.finished)), " failed sets"]  # fmt: skip
        out.append(say(refs, *lead, f" had {did}."))
    return out


def _join(n: NightFigures) -> str:
    if not n.kills:
        return ""
    return " and on " if n.kills_failed else ", never on "


def _kills_said(n: NightFigures) -> list[str | StoryPart]:
    if n.kills == 1:
        return ["the kill"]
    if not n.kills_failed:
        return ["a kill"] if n.kills else []
    return [count(n.kills_failed), " of ", count(n.kills, "kill")]


def _never_failed(rule: FailureRule, refs: Sequence[Ref], n: NightFigures) -> Sentence:
    if basis(rule) == "failures_only":
        return say(refs, "No failure logged. The log shows this mechanic only when it is failed.")
    if n.judged == 1:
        return say(refs, "Not failed the one time it came up.")
    if n.judged:
        return say(refs, "Never failed in the ", count(n.judged, "time"), " it came up.")
    return say(refs, "It never came up before a pull was decided.")


# ---------------------------------------------------------------------------
# No encounter file
# ---------------------------------------------------------------------------


def _amount(value: int) -> StoryPart:
    text = f"{value / 1_000_000:.1f}M" if value >= 1_000_000 else f"{value:,}"
    return StoryPart(text=text, kind="count", value=value)


def abilities_taken(r: PullRecords, friendly: FriendlyDamageRegistry) -> AbilitiesTaken:
    """The damage players took before the pull was decided, by enemy ability. Reads the annotated frame."""
    a = r.annotated
    hits = classified_hits(a, None, friendly)
    if a.cutoff_ms is not None:
        hits = hits.filter(pl.col("t_ms") <= a.cutoff_ms)
    theirs = pl.col("friendly_class").is_null()
    blows: dict[int | None, int] = {}
    for d in r.deaths:
        if a.cutoff_ms is None or d.t_ms <= a.cutoff_ms:
            blows[d.killing_ability_id] = blows.get(d.killing_ability_id, 0) + 1
    rows = (
        hits.filter(theirs & pl.col("ability_id").is_not_null())
        .group_by("ability_id")
        .agg(pl.col("amount").sum().alias("damage"), pl.len().alias("n"), pl.col("target_id").n_unique().alias("who"))
        .sort(["damage", "ability_id"], descending=[True, False])
        .rows()
    )
    return AbilitiesTaken(
        abilities=[
            AbilityTaken(
                ability_id=i,
                name=r.abilities.get(i),
                damage=int(damage or 0),
                hits=n,
                players=who,
                killing_blows=blows.get(i, 0),
            )
            for i, damage, n, who in rows
        ],
        own_damage=int(hits.filter(~theirs)["amount"].sum() or 0),
    )


def without_file(
    r: PullRecords,
    taken: AbilitiesTaken,
    limits: MechanicLimits = DEFAULT_MECHANIC_LIMITS,
    *,
    players: Sequence[PullPlayer] = (),
) -> PullMechanics:
    """A pull of a boss with no encounter file: damage by ability, and nothing called a failure."""
    ref = make_ref(r.pull.pull_key, "pull")
    top = next(iter(taken.abilities), None)
    lead: Piece = "No enemy ability hurt the raid."
    if top is not None:
        named = StoryPart(text=top.name or f"Ability {top.ability_id}", kind="ability", id=str(top.ability_id))
        lead = [named, " hurt the raid most, for ", _amount(top.damage), "."]
    return PullMechanics(
        pull_key=r.pull.pull_key,
        outcome="kill" if r.pull.kill else "wipe",
        has_encounter_file=False,
        headline=say([ref], lead),
        summary=say([ref], "Nothing here is called a failure: this boss has no rules yet."),
        largest_under=None,
        limits=limits,
        limits_text=limits_text(limits),
        counts=_counts(()),
        mechanics=[],
        taken=taken,
        players=list(players),
    )


__all__ = [
    "AbilitiesTaken",
    "AbilityTaken",
    "MechanicCounts",
    "MechanicDeath",
    "MechanicPlayer",
    "MechanicReading",
    "MechanicTime",
    "NightFigures",
    "PullMechanic",
    "PullMechanics",
    "PullPlayer",
    "RuleLimit",
    "abilities_taken",
    "limits_text",
    "night_summary",
    "pull_mechanics",
    "times",
    "why_no_one",
    "without_file",
]
