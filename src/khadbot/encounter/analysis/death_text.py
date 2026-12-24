"""
encounter/analysis/death_text.py

Words a pull's death verdicts (``death_verdicts``) and defines the models they are served as. Like a pull's story, each
sentence is parts with the refs it rests on (``story_text``), and every number in one is also a field beside it.

Three things are never said: that a cooldown would have saved someone (the registries hold no damage school or
reduction), who else had a defensive ready (using it is the raid's choice), and that nothing was ready when the log
can't know.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import asdict
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from khadbot.encounter.analysis.cause_limits import DEFAULT_DEATH_LIMITS, DeathLimits
from khadbot.encounter.analysis.death_verdicts import (
    Charged,
    DeathFacts,
    DeathGroup,
    Groups,
    Judgement,
    Personal,
    ReadyState,
    Share,
    Verdict,
    judge,
)
from khadbot.encounter.analysis.pull_facts import Death, PullFacts, Window
from khadbot.encounter.analysis.story_text import (
    Piece,
    Sentence,
    StoryPart,
    StorySubject,
    cooldown,
    count,
    listed,
    say,
    seconds_of,
    source_part,
    subject_of,
    window_part,
)
from khadbot.encounter.models import KnownBy, Ref

if TYPE_CHECKING:
    from khadbot.encounter.digest import PullRecords

_SAME_MOMENT_MS = 100  # a failure this close to the death needs no "earlier"

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class TimeCheck(BaseModel):
    """Was there time to press something?"""

    answer: Literal["yes", "no", "unknown"] = Field(description="`unknown` when no health reading says")
    below_ms: int | None = Field(description="How long they had been below the limits' `low_pct` when they died, ms")
    before_pct: float | None = Field(description="Their health before the killer's last hits, percent")
    blows: int = Field(description="The killer's hits that landed together at the end")
    blows_amount: int = Field(description="The damage those hits did to their health")
    sentences: list[Sentence]


class PersonalReady(BaseModel):
    """A defensive of their own that was ready as they died, or may have been."""

    spell_id: int
    name: str
    state: ReadyState = Field(
        description="`ready` for certain; `maybe`: between its shortest and longest recovery; `proc`: on cooldown "
        "unless a proc shortened it, which decides nothing"
    )
    known_by: KnownBy = Field(description="How the player is known to have it: a cast this pull, or their build")
    short: bool = Field(description="Its cooldown is so short that it is ready at most deaths, so it decides nothing")
    used: bool = Field(
        description="Its effect was up in the last `used_ms` and it had another use, by a second charge or a short "
        "cooldown. They didn't leave it unused, so it decides nothing"
    )


class ExternalReady(BaseModel):
    """A defensive for another player that was ready in the raid. It never decides a verdict."""

    spell_id: int
    name: str
    players: int = Field(description="How many players had it ready")


class ReadyCheck(BaseModel):
    """Was anything ready?"""

    answer: Literal["yes", "maybe", "no", "unknown"] = Field(
        description="For their long personal defensives. `unknown`: none the log shows, but a proc could have readied "
        "one, their build isn't stored, so only what they cast this pull is known, or `life_too_short`"
    )
    life_too_short: bool = Field(
        description="The log doesn't show them alive `press_ms` before this death, so it can't say what was ready"
    )
    build_known: bool = Field(description="Their talents are stored, so defensives they never cast are known too")
    personals: list[PersonalReady]
    externals: list[ExternalReady]
    sentences: list[Sentence]


class DeathShare(BaseModel):
    """
    What a mechanic's failures did of the damage that killed them, their own apart from the raid's, or what one damage
    window short of raid cooldowns did.
    """

    subject: StorySubject
    name: str
    rule: str | None = Field(description="The mechanic's failure rule; null for a damage window")
    charged: Charged | None = Field(description="Whom the failure is charged to; null for a damage window")
    share: float = Field(
        description="Its share of the damage that killed them, 0 to 1: the hits that failed, the rest of the "
        "occurrence, or every later hit where an aura or a cast failed, as the rule has it"
    )
    failures: int = Field(description="How many of the mechanic's failures did that; 0 for a damage window")
    blow_pct: float | None = Field(
        description="When it struck the killing blow: that blow with its overkill, percent of full health"
    )
    passed: bool = Field(description="Large enough to decide the verdict")
    mass: bool = Field(description="Charged to so many players at once that it counts as the raid's")
    players: int = Field(
        description="Players charged at the same moment, in the failure that did most; 0 when nobody is"
    )
    living: int = Field(description="Players alive just before that moment, or the damage window")
    active: int | None = Field(description="Raid cooldowns up when the damage window hit; null for a failure")
    needs: int | None = Field(description="Raid cooldowns the damage window needs; null for a failure")
    t_ms: int = Field(description="When it first failed or hit, ms from fight start")
    refs: list[Ref]


class DeathWindow(BaseModel):
    """The known damage window that killed them."""

    window_id: str
    occurrence: int
    t_ms: int = Field(description="Its first hit, ms from fight start")
    active: int = Field(description="Raid cooldowns up at its first hit")
    needs: int = Field(description="Raid cooldowns it needs")
    ref: Ref


class HitCheck(BaseModel):
    """Was the hit avoidable, or one to plan for?"""

    answer: Literal["avoidable", "raid", "foreseeable", "no", "unknown"] = Field(
        description="`avoidable`: a failure charged to them did enough. `raid`: a failure of the raid's did. "
        "`foreseeable`: a known damage window killed them. `unknown`: no hit explains the death, or the boss has no "
        "encounter file"
    )
    shares: list[DeathShare] = Field(description="Largest first; those that did nothing are left out unless their own")
    window: DeathWindow | None = None
    sentences: list[Sentence]


class DeathPlayer(BaseModel):
    actor_id: int
    name: str


class DeathVerdict(BaseModel):
    ref: Ref
    t_ms: int = Field(description="ms from fight start")
    player: DeathPlayer
    tank: bool
    life: int = Field(description="1 for their first death of the pull, 2 for one after a resurrection")
    killer: StorySubject | None = Field(description="What struck the killing blow; null when the log names nothing")
    killer_name: str | None
    group: DeathGroup = Field(description="`before` the collapse, part of the `collapse`, or `after` it")
    verdict: Verdict | None = Field(
        description="`avoidable`, `raid` (a raid problem), `survivable`, `check` (to check) or `none` (no clear "
        "answer), the first that fits in that order; null for a death after the pull was decided, which isn't judged"
    )
    reason: Sentence
    time: TimeCheck
    ready: ReadyCheck
    hit: HitCheck


class DeathCounts(BaseModel):
    """The pull's deaths, by group, by verdict, and what decides nothing but was there."""

    before: int
    collapse: int
    after: int
    avoidable: int
    raid: int
    survivable: int
    check: int
    none: int
    not_judged: int
    short_ready: int = Field(description="Deaths with a short personal defensive ready")
    proc_only: int = Field(description="Deaths with a personal defensive that only a proc could have made ready")
    externals_ready: int = Field(description="Deaths with a defensive for another player ready in the raid")


class PullDeaths(BaseModel):
    """Every death of a pull and whether it could have been avoided."""

    pull_key: str
    outcome: Literal["wipe", "kill"]
    has_encounter_file: bool = Field(
        description="Without one no failure or damage window is known, so no verdict is `avoidable` or `raid`"
    )
    judged_to_ms: int | None = Field(
        description="The last moment a death is judged at, ms from fight start: the collapse's last death, or half the "
        "raid being dead if later; the call on a called wipe. Null when every death is judged"
    )
    limits: DeathLimits = Field(description="The numbers these verdicts were judged by")
    counts: DeathCounts
    deaths: list[DeathVerdict] = Field(description="In time order")


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------

_TOO_SHORT = "The log shows too little of this life to say what was ready."
_KILLED = " of the damage that killed them"


def _pct(value: float) -> StoryPart:
    """A percentage, ``value`` as shown before rounding to a whole number."""
    return StoryPart(text=f"{value:.0f}%", kind="count", value=value)


def _amount(value: int) -> StoryPart:
    return StoryPart(text=f"{value:,}", kind="count", value=value)


def _sentence(*parts: Piece) -> list[str | StoryPart]:
    """``parts`` with a full stop, for a longer sentence."""
    out: list[str | StoryPart] = []
    for p in parts:
        out += [p] if isinstance(p, (str, StoryPart)) else p
    return [*out, "."]


class _Words:
    """Words one death."""

    def __init__(
        self,
        r: PullRecords,
        facts: PullFacts,
        d: Death,
        f: DeathFacts,
        j: Judgement,
        *,
        build_known: bool,
        limits: DeathLimits,
    ):
        self.r, self.facts, self.d, self.f, self.j = r, facts, d, f, j
        self.build_known, self.limits = build_known, limits

    # -- pieces -----------------------------------------------------------------

    def named(self, key: str) -> StoryPart:
        return source_part(self.facts.sources[key])

    def window(self, w: Window) -> StoryPart:
        return window_part(w, self.facts.sources[w.source], self.r.enc)

    @staticmethod
    def spells(personals: Sequence[Personal]) -> list[str | StoryPart]:
        return listed([cooldown(p.spell_id, p.name) for p in personals])

    def low(self) -> StoryPart:
        return _pct(self.limits.low_pct)

    def refs(self, *shares: Share | None) -> list[Ref]:
        out = [self.d.ref]
        for s in shares:
            if s is not None and s.charges:
                out += [c.ref for c in s.charges]
            elif s is not None and s.window is not None:
                out.append(s.window.ref)
        return out

    def earlier(self, t_ms: int) -> list[str | StoryPart]:
        ago = self.d.t_ms - t_ms
        return [" ", seconds_of(ago), " earlier"] if ago >= _SAME_MOMENT_MS else []

    def passed(self, s: Share) -> bool:
        least = self.limits.own_share if s.own else self.limits.raid_share
        return s.weight(least) >= least

    @staticmethod
    def cover(w: Window) -> list[str | StoryPart]:
        """The raid cooldowns up when a damage window hit."""
        if not w.active:
            return ["with no raid cooldown up"]
        up: list[str | StoryPart] = [count(w.active, "raid cooldown"), " up"]
        return ["with ", *up] if w.covered else ["with only ", *up, "; it needs ", count(w.needs)]

    def did(self, s: Share, *, blow: bool = False) -> list[str | StoryPart]:
        """What a failure or window was, whose, and its share, or with ``blow`` its killing blow if that weighs more."""
        least = self.limits.own_share if s.own else self.limits.raid_share
        struck = self.passed(s) and (s.share < least or (blow and s.weight(least) > s.share))
        if s.window is not None:
            w = s.window
            what: list[str | StoryPart] = [self.window(w), ", hit", *self.earlier(w.t_ms), " ", *self.cover(w), ","]
        else:
            what = [self.named(s.source), ", ", *self.whose(s, struck=struck), ","]
        if struck:
            return [*what, " struck the killing blow, worth ", _pct(s.blow_pct or 0), " of their full health with its overkill"]  # fmt: skip
        return [*what, " did ", _pct(s.share * 100), _KILLED]

    def whose(self, s: Share, *, struck: bool) -> list[str | StoryPart]:
        """Whom a share's failures are charged to; ``struck``: only the last of them, which struck the blow."""
        assert s.charge is not None
        if s.mass:
            return [
                "charged to ",
                count(s.charge.players),
                " of the ",
                count(s.charge.living),
                " players alive at once",
            ]
        n = 1 if struck else len(s.charges)
        if n > 1:
            to = {c.charged for c in s.charges}
            whose = (
                " charged to them" if s.own else " charged to no one player" if to == {"nobody"} else ", none theirs"
            )
            return [count(n, "failure"), whose]
        c = s.charges[-1]
        if c.charged == "self":
            return ["a failure charged to them", *self.earlier(c.t_ms)]
        return ["a failure charged to another player" if c.charged == "other" else "a failure charged to no one player"]

    def again(self, used: Sequence[Personal], *, maybe: bool = False) -> list[str | StoryPart]:
        """Defensives they had used and could use again, or ``maybe`` could."""
        it = "it" if len(used) == 1 else "they"
        was = "may have been" if maybe else "was" if len(used) == 1 else "were"
        return ["They had just used ", *self.spells(used), f", and {it} {was} ready again"]

    # -- the reason -------------------------------------------------------------

    def reason(self) -> Sentence:
        j = self.j
        match j.verdict:
            case "avoidable":
                assert j.main is not None
                return say(self.refs(j.main), *_sentence(self.did(j.main)))
            case "raid" if j.main is None:
                assert self.d.killer is not None
                return say(self.refs(), self.named(self.d.killer), ", the boss's enrage, killed them.")
            case "raid":
                assert j.main is not None
                own = next((s for s in j.shares if s.own and s.share >= self.limits.told_share), None)
                too = [" ", *_sentence(self.did(own))] if own is not None else []
                bigger = own is not None and own.share > j.main.share  # then only the blow says why it is the raid's
                return say(self.refs(j.main, own), *_sentence(self.did(j.main, blow=bigger)), *too)
            case "survivable":
                was = " was" if len(j.deciding) == 1 else " were"
                it = "it" if len(j.deciding) == 1 else "either" if len(j.deciding) == 2 else "any of them"
                ready = [*self.spells(j.deciding), was, " ready and unused", *self._chance()]
                return say(self._chance_refs(), *_sentence(ready), f" The log can't say whether {it} would have been enough.")  # fmt: skip
            case "check":
                maybe = [*self.spells(j.deciding), " may have been ready", *self._chance()]
                it = "it was" if len(j.deciding) == 1 else "they were"
                return say(self._chance_refs(), *_sentence(maybe), f" The log can't say whether {it} back.")
        return self._no_answer()

    def _chance(self) -> list[str | StoryPart]:
        """What gave them the chance to press it."""
        if self.j.had_time:
            return [", and they were below ", self.low(), " health for ", seconds_of(self.f.below_ms or 0)]
        assert self.j.planned is not None
        return [" for ", self.window(self.j.planned), ", a hit they could plan for"]

    def _chance_refs(self) -> list[Ref]:
        w = self.j.planned
        return [self.d.ref, *([w.ref] if w is not None and not self.j.had_time else [])]

    def _no_answer(self) -> Sentence:
        if self.unexplained():
            return self._no_hit()
        failed = "No one failure did enough of the damage" if self.r.enc else ""
        if not self.f.asked:
            return say(self.refs(), *([failed, ". "] if failed else []), _TOO_SHORT)
        ready = [p for p in self.f.personals if p.state == "ready" and not p.short]
        if unused := [p for p in ready if not p.used]:
            was = " was" if len(unused) == 1 else " were"
            no_time = (
                "there was no time to react" if self.j.had_time is False else "the log can't say if there was time"
            )
            late = [*self.spells(unused), was, f" ready, but {no_time}"]
            return say(self.refs(), *([failed, ". "] if failed else []), *_sentence(late))
        if ready:
            return say(self.refs(), *([failed, ". "] if failed else []), *_sentence(self.again(ready)))
        shows = "the log shows no long defensive ready"
        return say(self.refs(), f"{failed}, and {shows}." if failed else "The log shows no long defensive ready.")

    def unexplained(self) -> bool:
        return self.d.unexplained or not self.f.bar

    def _no_hit(self) -> Sentence:
        off = " They were off the platform." if self.d.off else ""
        return say(self.refs(), f"No hit in the log explains this death.{off}")

    # -- the three checks -------------------------------------------------------

    def time(self) -> TimeCheck:
        f, j = self.f, self.j
        answer: Literal["yes", "no", "unknown"] = "unknown" if j.had_time is None else "yes" if j.had_time else "no"
        if f.below_ms is None:
            text = say(self.refs(), "The log has no health reading for them in this life.")
        elif answer == "yes":
            text = say(self.refs(), "They were below ", self.low(), " health for ", seconds_of(f.below_ms), " before they died.")  # fmt: skip
        elif f.before_pct is not None and self.d.killer is not None:
            hits = [count(f.blows, "hit"), " of " if f.blows > 1 else " from "]
            landed = [*hits, self.named(self.d.killer), " landed for ", _amount(f.blows_amount)]
            text = say(self.refs(), "They were at ", _pct(f.before_pct), " health when ", *_sentence(landed))
        else:
            text = say(self.refs(), "They fell below ", self.low(), " health only ", seconds_of(f.below_ms), " before they died.")  # fmt: skip
        return TimeCheck(
            answer=answer,
            below_ms=f.below_ms,
            before_pct=f.before_pct,
            blows=f.blows,
            blows_amount=f.blows_amount,
            sentences=[text],
        )

    def ready(self) -> ReadyCheck:
        f = self.f
        long = [p for p in f.personals if not p.short]
        ready, maybe = ([p for p in long if p.state == state] for state in ("ready", "maybe"))
        short = [p for p in f.personals if p.short and p.state == "ready"]
        answer: Literal["yes", "maybe", "no", "unknown"]
        proc = any(p.state == "proc" for p in long)
        answer = "yes" if ready else "maybe" if maybe else "unknown" if proc or not self.build_known else "no"
        if not f.asked:
            answer = "unknown"
        out = []
        if unused := [p for p in ready if not p.used]:
            out.append(say(self.refs(), "Ready and unused: ", *_sentence(self.spells(unused))))
        if again := [p for p in ready if p.used]:
            out.append(say(self.refs(), *_sentence(self.again(again))))
        if unused := [p for p in maybe if not p.used]:
            out.append(say(self.refs(), "Possibly ready: ", *_sentence(self.spells(unused))))
        if again := [p for p in maybe if p.used]:
            out.append(say(self.refs(), *_sentence(self.again(again, maybe=True))))
        if answer == "no":
            out.append(say(self.refs(), "None of their long defensives was ready."))
        elif not f.asked:
            out.append(say(self.refs(), _TOO_SHORT))
        elif answer == "unknown":
            why = (
                "Something could have brought one back early, and the log can't show that."
                if self.build_known
                else "Their talents aren't stored, so it knows only what they cast in this pull."
            )
            out.append(say(self.refs(), f"The log shows no long defensive ready. {why}"))
        if short:
            out.append(say(self.refs(), "Short ones ready: ", *_sentence(self.spells(short))))
        if f.externals:
            theirs = listed([cooldown(x.spell_id, x.name) for x in f.externals])
            out.append(say(self.refs(), "Ready in the raid to use on someone: ", *_sentence(theirs)))
        return ReadyCheck(
            answer=answer,
            build_known=self.build_known,
            life_too_short=not f.asked,
            personals=[PersonalReady(**asdict(p)) for p in f.personals],
            externals=[ExternalReady(spell_id=x.spell_id, name=x.name, players=x.players) for x in f.externals],
            sentences=out,
        )

    def hit(self) -> HitCheck:
        j = self.j
        planned = j.planned
        shares = [s for s in j.shares if s.share > 0 or self.passed(s) or s.own]
        answer: Literal["avoidable", "raid", "foreseeable", "no", "unknown"]
        if self.unexplained():
            answer, out = "unknown", [self._no_hit()]
        else:
            told = [s for s in shares if s is j.main or s.share >= self.limits.told_share]
            out = [say(self.refs(s), *_sentence(self.did(s))) for s in told]
            if planned is not None and not any(s.window is not None and s.window.ref == planned.ref for s in told):
                known = [self.window(planned), ", a known damage window, hit ", *self.cover(planned)]
                out.append(say([self.d.ref, planned.ref], *_sentence(known)))
            if j.enrage:
                out.insert(0, self.reason())
            if j.verdict in ("avoidable", "raid"):
                answer = "avoidable" if j.verdict == "avoidable" else "raid"
            elif planned is not None:
                answer = "foreseeable"
            elif self.r.enc is None:
                answer = "unknown"
                out.append(say(self.refs(), "This boss has no encounter file, so no failure is known."))
            else:
                answer = "no"
                if not out:
                    out.append(say(self.refs(), "No known failure or damage window did a real part of the damage."))
        return HitCheck(
            answer=answer,
            shares=[self._share(s) for s in shares],
            window=DeathWindow(
                window_id=planned.window_id,
                occurrence=planned.occurrence,
                t_ms=planned.t_ms,
                active=planned.active,
                needs=planned.needs,
                ref=planned.ref,
            )
            if planned
            else None,
            sentences=out,
        )

    def _share(self, s: Share) -> DeathShare:
        source, c, w = self.facts.sources[s.source], s.charge, s.window
        mechanic = self.facts.mechanics.get(s.source)
        t_ms = s.charges[0].t_ms if s.charges else w.t_ms if w else 0
        return DeathShare(
            subject=subject_of(source),
            name=source.name,
            rule=mechanic.failure.rule if c and mechanic and mechanic.failure else None,
            charged=c.charged if c else None,
            share=s.share,
            failures=len(s.charges),
            blow_pct=s.blow_pct,
            passed=self.passed(s),
            mass=s.mass,
            players=c.players if c else 0,
            living=c.living if c else self.facts.alive_at(t_ms - 1),
            active=w.active if w else None,
            needs=w.needs if w else None,
            t_ms=t_ms,
            refs=[w.ref] if w else [c.ref for c in s.charges],
        )


# ---------------------------------------------------------------------------
# The pull
# ---------------------------------------------------------------------------


def _counts(deaths: Sequence[DeathVerdict]) -> DeathCounts:
    def group(g: DeathGroup) -> int:
        return sum(d.group == g for d in deaths)

    def verdict(v: Verdict | None) -> int:
        return sum(d.verdict == v for d in deaths)

    return DeathCounts(
        before=group("before"),
        collapse=group("collapse"),
        after=group("after"),
        avoidable=verdict("avoidable"),
        raid=verdict("raid"),
        survivable=verdict("survivable"),
        check=verdict("check"),
        none=verdict("none"),
        not_judged=verdict(None),
        short_ready=sum(any(p.short and p.state == "ready" for p in d.ready.personals) for d in deaths),
        proc_only=sum(any(p.state == "proc" for p in d.ready.personals) for d in deaths),
        externals_ready=sum(bool(d.ready.externals) for d in deaths),
    )


def pull_deaths(
    r: PullRecords,
    facts: PullFacts,
    found: Sequence[DeathFacts],
    groups: Groups,
    *,
    with_builds: Collection[int] = (),
    limits: DeathLimits = DEFAULT_DEATH_LIMITS,
) -> PullDeaths:
    """
    Every death of the pull, judged and worded.

    Args:
        r: The pull's records.
        facts: The pull's facts.
        found: ``death_facts``' answer, one for each of ``facts.deaths``.
        groups: ``grouped``'s answer.
        with_builds: The players whose build is stored.
        limits: What the verdicts are judged by; the same ``found`` was gathered with.
    """
    out = []
    for d, f in zip(facts.deaths, found, strict=True):
        judged = groups.judged_to_ms is None or d.t_ms <= groups.judged_to_ms
        j = judge(d, f, facts, limits)
        words = _Words(r, facts, d, f, j, build_known=d.player_id in with_builds, limits=limits)
        killer = facts.sources.get(d.killer) if d.killer is not None else None
        out.append(
            DeathVerdict(
                ref=d.ref,
                t_ms=d.t_ms,
                player=DeathPlayer(actor_id=d.player_id, name=d.name),
                tank=d.player_id in facts.tanks,
                life=f.life,
                killer=subject_of(killer) if killer else None,
                killer_name=killer.name if killer else None,
                group=groups.group[d.ref],
                verdict=j.verdict if judged else None,
                reason=words.reason() if judged else say([d.ref], "The pull was already decided."),
                time=words.time(),
                ready=words.ready(),
                hit=words.hit(),
            )
        )
    return PullDeaths(
        pull_key=r.pull.pull_key,
        outcome="kill" if r.pull.kill else "wipe",
        has_encounter_file=r.enc is not None,
        judged_to_ms=groups.judged_to_ms,
        limits=limits,
        counts=_counts(out),
        deaths=out,
    )


__all__ = [
    "DeathCounts",
    "DeathPlayer",
    "DeathShare",
    "DeathVerdict",
    "DeathWindow",
    "ExternalReady",
    "HitCheck",
    "PersonalReady",
    "PullDeaths",
    "ReadyCheck",
    "TimeCheck",
    "pull_deaths",
]
