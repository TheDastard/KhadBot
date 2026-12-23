"""
encounter/analysis/pull_story.py

A pull's story: what ended it, how it got there and what to change, in sentences that each carry the records they rest
on (``story_text``). ``pull_cause`` decides; this module only words what it found, and names no cause of its own.

- A wipe with a cause gets a verdict, the steps that led to it and what to change.
- A wipe without one says what happened, and claims nothing.
- A kill gets its closest calls and what to clean up.

What to do comes from the encounter file (``fix_lines``) and from which raid cooldowns were up, so a pull with no
encounter file names abilities, claims no failure and suggests nothing. Players are named only where a failure is
charged to them or they died. The rules are in docs/encounter/analysis-rules.md ("What ended a pull").
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING

from khadbot.encounter.analysis.cause_limits import DEFAULT_STORY_LIMITS, StoryLimits
from khadbot.encounter.analysis.health import SECOND_MS
from khadbot.encounter.analysis.pull_cause import PullCause, is_enrage
from khadbot.encounter.analysis.pull_facts import BossGain, Death, Failure, PullFacts, Source, Window
from khadbot.encounter.analysis.story_text import (
    Piece,
    PullStory,
    Sentence,
    StoryChange,
    StoryPart,
    StoryStep,
    StorySubject,
    alive,
    clock_tenths,
    cooldown,
    count,
    health,
    listed,
    player,
    say,
    second,
    seconds_of,
    source_part,
    subject_of,
    time,
)
from khadbot.encounter.config_files import CooldownRegistry
from khadbot.encounter.fix_lines import fix_line
from khadbot.encounter.models import Ref, WindowCoverage, make_ref

if TYPE_CHECKING:
    from khadbot.encounter.digest import PullRecords

# What a failure charged to no one did, by its rule; any other "went wrong".
_WENT_WRONG = {
    "cast_completed": "finished casting",
    "not_interrupted": "was not interrupted",
    "soak_count_lt": "was soaked by too few players",
    "per_cluster": "went off",
    "debuff_stacks_gt": "stacked too high",
    "debuff_duration_gt": "stayed on too long",
    "enemy_aura_applied": "went up on an enemy",
}

_SHORT = {"off": "Pushed off", "tanks": "Tank died", "healing": "Healing fell behind"}
_NO_CAUSE = {"called": "Called", "stopped": "Ended early", "mixed": "No clear cause"}


def _players(deaths: Iterable[Death]) -> int:
    return len({d.player_id for d in deaths})


class _Story:
    """Words one pull. ``raid`` names the spells that are raid-wide defensive cooldowns."""

    def __init__(
        self, r: PullRecords, facts: PullFacts, cause: PullCause, raid: Mapping[int, str], limits: StoryLimits
    ):
        self.r, self.facts, self.cause, self.raid, self.limits = r, facts, cause, raid, limits
        self.key = r.pull.pull_key
        self.names = {a.actor_id: a.name for a in r.actors}
        self.coverage = {w.ref: w for w in r.windows}
        self.pull_ref = make_ref(self.key, "pull")
        self.size = len(facts.players)

    # -- pieces -----------------------------------------------------------------

    def source(self, key: str) -> Source:
        return self.facts.sources[key]

    def named(self, key: str) -> StoryPart:
        return source_part(self.source(key))

    def together(self, keys: Sequence[str]) -> list[str | StoryPart]:
        return listed([self.named(k) for k in keys])

    def people(self, ids: Iterable[int]) -> list[str | StoryPart]:
        parts = [player(i, self.names.get(i, f"actor-{i}")) for i in dict.fromkeys(ids)]
        return listed(parts, self.limits.names)

    def window(self, w: Window) -> StoryPart:
        name = self.source(w.source).name
        windows = self.r.enc.damage_windows if self.r.enc else []
        name = next((x.name for x in windows if x.id == w.window_id), name)
        return StoryPart(text=f"{name} #{w.occurrence}", kind="window", id=w.window_id)

    def times(self, ms: Iterable[int]) -> list[str | StoryPart]:
        distinct = {clock_tenths(t): t for t in reversed(sorted(ms))}
        return listed([time(t) for t in sorted(distinct.values())], self.limits.names)

    @staticmethod
    def span(deaths: Sequence[Death]) -> list[str | StoryPart]:
        first, last = deaths[0].t_ms, deaths[-1].t_ms
        if clock_tenths(first) == clock_tenths(last):
            return ["at ", time(first)]
        return ["between ", time(first), " and ", time(last)]

    def phase(self, t_ms: int) -> list[str | StoryPart]:
        """`` in the <phase>``, from the encounter file's name for it; nothing outside a named phase."""
        span = next((p for p in self.r.annotated.phases if p.start_ms <= t_ms < p.end_ms), None)
        phase = next((p for p in self.r.enc.phases if span and p.id == span.phase_id), None) if self.r.enc else None
        if phase is None:
            return []
        name = re.sub(r"\s*\([^)]*\)$", "", phase.name)
        if (special := re.fullmatch(r"(?i)intermission: (.+)", name)) is not None:
            name = f"{special[1]} intermission"
        return [", in the ", StoryPart(text=name, kind="phase", id=phase.id)]

    @staticmethod
    def refs(deaths: Iterable[Death]) -> list[Ref]:
        return [d.ref for d in deaths]

    def failure_refs(self, failures: Iterable[Failure]) -> list[Ref]:
        return [ref for f in failures for ref in f.refs]

    def raid_health(self, t_ms: int) -> Sentence | None:
        """How far the raid's average health fell in the seconds after ``t_ms``; None when it hardly did."""
        s = t_ms // SECOND_MS
        before = self.facts.seconds[s - 1].avg_pct if s else None
        after = [(x.avg_pct, i) for i, x in enumerate(self.facts.seconds[s : s + 3], start=s) if x.avg_pct is not None]
        if before is None or not after:
            return None
        low, at = min(after)
        if before - low < self.limits.health_fell_pct:
            return None
        return say(
            [],
            *("Average health fell from ", health(before, (s - 1) * SECOND_MS), " (", second((s - 1) * SECOND_MS)),
            *(") to ", health(low, at * SECOND_MS), " (", second(at * SECOND_MS), ")."),
        )

    def living_health(self, from_ms: int, to_ms: int) -> Sentence | None:
        """The living players' average at two moments."""
        a, b = (self.facts.seconds[min(t // SECOND_MS, len(self.facts.seconds) - 1)] for t in (from_ms, to_ms))
        if a.living_pct is None or b.living_pct is None or a.living_pct <= b.living_pct:
            return None
        return say(
            [],
            *("Living players averaged ", health(a.living_pct, from_ms // SECOND_MS * SECOND_MS)),
            *(" health at ", second(from_ms), " and ", health(b.living_pct, to_ms // SECOND_MS * SECOND_MS)),
            *(" at ", second(to_ms), "."),
        )

    # -- the verdict ------------------------------------------------------------

    def verdict(self) -> Sentence:
        c = self.cause
        n, hurt = _players(c.deaths), _players(c.hurt)
        lost = "Lost to " if c.sure else "Probably lost to "
        of = ["all "] if hurt == n else [count(hurt), " of the "]
        did = [" killed or badly hurt ", *of, count(n, "player"), " who died "]
        # A cause with no failure or window to begin it began when the raid was last fine, a time known to the second.
        at = second(c.t_ms or 0) if c.t_ms == c.healthy_ms else time(c.t_ms or 0)
        refs = [*self._began(), *self.refs(c.deaths)]
        match c.kind:
            case "enrage":
                gain = self.gain()
                if gain is not None:
                    return say([gain.ref], lost, self.named(c.sources[0]), f", which {gain.boss} gained at ", at, ".")
                return say(refs, lost, self.named(c.sources[0]), ", which was killing players from ", at, ".")
            case "off" if c.sources:
                thrown = [" threw ", count(hurt, "player"), " off the platform, of the ", count(n), " who died "]
                return say(refs, lost, self.named(c.sources[0]), " at ", at, ": it", *thrown, self.span(c.deaths), ".")  # fmt: skip
            case "off":
                lead = "Lost when" if c.sure else "Probably lost when"
                gone = [f"{lead} ", count(hurt, "player"), " went off the platform from ", at]
                return say(refs, *gone, self.phase(c.t_ms or 0), ".")
            case "tanks" if c.tank is not None:
                to = [" to ", self.named(c.sources[0])] if c.sources else []
                lead = "Lost when " if c.sure else "Probably lost when "
                died = [lead, player(c.tank.player_id, c.tank.name), " died", *to, " at ", at]
                then = [": melee hits then killed or badly hurt ", count(hurt, "more player"), "."]
                return say([c.tank.ref, *self.refs(c.hurt)], *died, *then)
            case "spread":
                added = ["Deaths added up from ", at, ", most of all to ", self.named(c.sources[0]), ": it"]
                return say(refs, *added, *did, self.span(c.deaths), ".")
            case "pair":
                return say(refs, lost, self.together(c.sources), " together: they", *did, self.span(c.deaths), ".")
            case "healing":
                behind = ["Healing fell behind from ", at, ", mostly against ", self.together(c.sources)]
                died = [". ", count(n, "player"), " then died ", self.span(c.deaths), "."]
                return say(refs, *behind, *died)
            case None:
                return self._no_cause()
            case _:
                began = " from " if c.kind == "heavy" else " at "
                return say(refs, lost, self.named(c.sources[0]), began, at, ": it", *did, self.span(c.deaths), ".")

    def _began(self) -> list[Ref]:
        """The records the cause's time comes from."""
        c = self.cause
        return [*self.failure_refs(f for f in c.failures if f.t_ms == c.t_ms), *([c.window.ref] if c.window else [])]

    def gain(self) -> BossGain | None:
        """The boss's enrage that is the cause; None when the enrage shows only in who it killed."""
        gains = self.facts.boss_gains.get(self.cause.sources[0], ())
        return next((g for g in gains if g.t_ms == self.cause.t_ms), None)

    def _no_cause(self) -> Sentence:
        c = self.cause
        end = self.r.pull.duration_ms
        n = _players(c.deaths)
        refs = self.refs(c.deaths)
        match c.reason:
            case "called":
                off = _players(d for d in c.hurt if d.off)
                some = [", ", count(off), " of them off the platform"] if off else []
                gone = [", all off the platform"] if off == _players(c.hurt) else some
                jumped = [count(_players(c.hurt), "player"), " died with no hit to explain it from ", time(c.t_ms or 0)]
                return say(refs, "The wipe looks called: ", *jumped, *gone, ".")
            case "short":
                died = [" with ", count(_players(self.facts.deaths), "player"), " dead"] if self.facts.deaths else []
                return say([self.pull_ref, *self.refs(self.facts.deaths)], "Over in ", time(end), *died, ".")
            case "stopped":
                left = [alive(self.facts.alive_at(end), end), " of ", count(self.size)]
                return say(
                    [self.pull_ref, *refs], "No clear cause: the pull ended at ", time(end), " with ", *left, " still alive."
                )  # fmt: skip
            case _:
                died = [count(n, "player"), " died ", self.span(c.deaths)]
                return say(refs, "No clear cause: ", *died, ", to several things at once.")

    def detail(self) -> list[Sentence]:
        c = self.cause
        out: list[Sentence] = []
        if c.kind == "enrage":
            # What the enrage is, and so what brings it on, in the encounter file's own words.
            text = " ".join((self.facts.mechanics[c.sources[0]].description or "").split())
            if text:
                first = re.split(r"(?<=[.])\s", text, maxsplit=1)[0]
                out.append(say([make_ref(self.key, "mech", c.sources[0])], first))
        elif c.kind in ("heavy", "healing") and c.healthy_ms is not None:
            out += [s for s in [self.living_health(c.healthy_ms, c.deaths[0].t_ms)] if s is not None]
        elif c.kind == "off":
            fastest = max(d.raid_moved or 0 for d in c.hurt)
            speed = StoryPart(text=f"{fastest:.0f} yards a second", kind="count", value=fastest)
            moved = "Just before, those still alive were moved together at up to "
            out.append(say(self.refs(c.hurt), moved, speed, ", faster than players run."))
        elif c.reason == "called" and c.t_ms is not None:
            left = [alive(self.facts.alive_at(c.t_ms - 1), c.t_ms), " of ", count(self.size)]
            out.append(say(self.refs(c.hurt[:1]), *left, " were alive until then."))
        return out

    def what_failed(self, key: str, failures: Sequence[Failure]) -> Sentence:
        """When the mechanic was failed, and who by where the log charges someone."""
        charged = [p for f in failures for p in sorted(f.blamed)]
        at = self.times(f.t_ms for f in failures)
        refs = self.failure_refs(failures)
        if charged:
            return say(refs, self.named(key), " caught ", self.people(charged), " at ", at, ".")
        mechanic = self.facts.mechanics.get(key)
        rule = mechanic.failure.rule if mechanic and mechanic.failure else ""
        did = _WENT_WRONG.get(rule, "went wrong")
        return say(refs, self.named(key), f" {did} at ", at, ". The log charges no one.")

    def active(self, w: Window) -> list[str | StoryPart]:
        """The raid cooldowns that were up when a window hit."""
        up = self.coverage[w.ref].defensive_cooldowns_active if w.ref in self.coverage else []
        return listed([cooldown(i, self._spell(i)) for i in up], self.limits.names)

    def cooldowns_up(self, w: Window) -> list[str | StoryPart]:
        """`` with <what was up> up.``, and how many the window needs when that was too few of several."""
        if w.covered:
            return [" with ", *(self.active(w) or ["no raid cooldown"]), " up."]
        up = ["only ", *self.active(w)] if w.active else ["no raid cooldown"]
        needs = ["; it needs ", count(w.needs)] if w.needs > 1 else []
        return [" with ", *up, " up", *needs, "."]

    def uncovered(self, w: Window) -> Sentence:
        return say([w.ref], self.window(w), " hit at ", time(w.t_ms), *self.cooldowns_up(w))

    # -- the steps --------------------------------------------------------------

    def steps(self) -> list[StoryStep]:
        c = self.cause
        if not c.deaths or c.reason == "short":
            return []
        start = c.t_ms if c.t_ms is not None else c.deaths[0].t_ms
        before = [s for s in (self._window_before(start), self._dead_before(start)) if s is not None]
        middle = [s for s in (self._cause_step(), self._followed()) if s is not None]
        end = self._end()
        room = self.limits.steps - 1
        # What followed goes first when there is no room, then who was already dead.
        while len(before) + len(middle) > room:
            (middle if len(middle) > 1 else before).pop()
        return sorted([*before, *middle], key=lambda s: (s.t_ms, s.group != "before")) + [end]

    def _window_before(self, start: int) -> StoryStep | None:
        w = self.window_before(start)
        if w is None:
            return None
        fell = self.raid_health(w.t_ms)
        return StoryStep(
            t_ms=w.t_ms,
            group="before" if w.t_ms <= start else "followed",
            subject=StorySubject(kind="window", id=w.window_id),
            sentences=[self.uncovered(w), *([fell] if fell else [])],
        )

    def window_before(self, start: int) -> Window | None:
        """The last damage window with too few raid cooldowns up shortly before the deaths, unless it is the cause."""
        first = self.cause.deaths[0].t_ms
        found = [
            w
            for w in self.facts.windows
            if not w.covered
            and first - self.limits.window_before_ms <= w.t_ms <= max(start, first)
            and (self.cause.window is None or w.ref != self.cause.window.ref)
        ]
        return found[-1] if found else None

    def _dead_before(self, start: int) -> StoryStep | None:
        first = min(start, self.cause.deaths[0].t_ms)
        dead = [d for d in self.facts.deaths if d.t_ms < first and not (d.back_ms is not None and d.back_ms < first)]
        if not dead:
            return None
        was = " was already dead." if _players(dead) == 1 else " were already dead."
        return StoryStep(
            t_ms=dead[-1].t_ms,
            group="before",
            subject=StorySubject(kind="deaths"),
            sentences=[say(self.refs(dead), self.people(d.player_id for d in dead), was)],
        )

    def _cause_step(self) -> StoryStep | None:
        c = self.cause
        if c.kind is None or c.t_ms is None:
            return None
        if c.kind == "tanks" and c.tank is not None:
            by = [" to ", self.named(c.sources[0])] if c.sources else []
            text = say([c.tank.ref], player(c.tank.player_id, c.tank.name), ", tanking, died", *by, " at ", time(c.t_ms), ".")  # fmt: skip
        elif c.kind == "enrage":
            gain = self.gain()
            name = self.named(c.sources[0])
            if gain is not None:
                text = say([gain.ref], f"{gain.boss} gained ", name, " at ", time(gain.t_ms), ".")
            else:
                text = say(self.refs(c.hurt), name, " killed players from ", time(c.t_ms), ".")
        elif c.kind == "off":
            text = say(self.refs(c.hurt), count(_players(c.hurt), "player"), " went off the platform from ", time(c.hurt[0].t_ms), self.phase(c.hurt[0].t_ms), ".")  # fmt: skip
        elif c.failures and c.kind != "window":
            text = self.what_failed(c.sources[0], c.failures)
        elif c.window is not None:
            text = self.uncovered(c.window)
        else:
            hurt = c.hurt or c.deaths
            text = say(self.refs(hurt), self.together(c.sources), " killed or badly hurt ", self.people(d.player_id for d in hurt), ".")  # fmt: skip
        subject = subject_of(self.source(c.sources[0])) if c.sources else StorySubject(kind="deaths")
        fell = self.raid_health(c.t_ms) if c.kind in ("failed", "window", "enrage") else None
        return StoryStep(
            t_ms=self._cause_at() or c.t_ms, group="cause", subject=subject, sentences=[text, *([fell] if fell else [])]
        )

    def _cause_at(self) -> int | None:
        """Where the cause's step stands. Deaths that added up have no one start, so it stands at what the step tells
        of: the source's first failure, else its damage window's hit."""
        c = self.cause
        if c.kind != "spread":
            return c.t_ms
        return c.failures[0].t_ms if c.failures else c.window.t_ms if c.window is not None else c.t_ms

    def _followed(self) -> StoryStep | None:
        """Up to two other sources that killed or badly hurt players in the same deaths."""
        others, n = self.cause.others[:2], _players(self.cause.deaths)
        if not others:
            return None
        hurt_all = [d for d in self.cause.deaths if any(d in hurt for _, hurt in others)]
        start = self._cause_at()
        also = " also" if start is not None and hurt_all[0].t_ms >= start else ""
        pieces: list[str | StoryPart] = []
        for i, (key, hurt) in enumerate(others):
            if not i:
                of = ["all "] if _players(hurt) == n else [count(_players(hurt)), " of the "]
                pieces += [self.named(key), f"{also} killed or badly hurt ", *of, count(n), " who died"]
            else:
                pieces += [", and ", self.named(key), " ", count(_players(hurt))]
        return StoryStep(
            t_ms=hurt_all[0].t_ms,
            group="followed",
            subject=subject_of(self.source(others[0][0])),
            sentences=[say(self.refs(hurt_all), pieces, ".")],
        )

    def _end(self) -> StoryStep:
        deaths = self.cause.deaths
        last = deaths[-1].t_ms
        off = [d for d in deaths if d.off]
        left = [alive(self.facts.alive_at(last), last), " of ", count(self.size)]
        out = [say(self.refs(deaths), count(_players(deaths), "player"), " died ", self.span(deaths), ", leaving ", *left, " alive.")]  # fmt: skip
        if len(off) >= self.limits.off and self.cause.kind != "off" and self.cause.reason != "called":
            out.append(say(self.refs(off), count(_players(off)), " of them went off the platform."))
        return StoryStep(t_ms=last, group="end", subject=StorySubject(kind="deaths"), sentences=out)

    def after(self) -> list[Sentence]:
        """Later deaths, a boss that enraged once the pull was lost, and the end."""
        deaths, end = self.cause.deaths, self.r.pull.duration_ms
        last = deaths[-1].t_ms if deaths else end
        out: list[Sentence] = []
        for key, gains in self.facts.boss_gains.items():
            late = [g for g in gains if g.t_ms > last]
            if late and key not in self.cause.sources and is_enrage(self.facts.mechanics[key]):
                g = late[0]
                out.append(say([g.ref], f"{g.boss} gained ", self.named(key), " at ", time(g.t_ms), ", after those deaths."))  # fmt: skip
        ended = ["The pull ended at ", time(end), "."]
        if later := [d for d in self.facts.deaths if d.t_ms > last]:
            more = [count(len(later), "more death"), " followed. "]
            return [*out, say([*self.refs(later), self.pull_ref], *more, *ended)]
        return [*out, say([self.pull_ref], *ended)]

    # -- what to change ---------------------------------------------------------

    def fix(self, key: str, failures: Sequence[Failure], why: Sentence | None = None) -> StoryChange | None:
        mechanic = self.facts.mechanics.get(key)
        line = fix_line(mechanic) if mechanic is not None else None
        if mechanic is None or line is None or not (failures or why):
            return None
        reason = why or self.what_failed(key, failures)
        return StoryChange(text=line[0], authored=line[1], mechanic_id=mechanic.id, why=reason)

    def cover(self, w: Window) -> StoryChange | None:
        """
        Have a raid cooldown up for a window. Which one is told when the log settles it: one that went up late, one
        that was ready, or one certainly spent before it. One that may have been back is asked about. Spells are named,
        never who should have pressed them.
        """
        coverage = self.coverage.get(w.ref)
        if coverage is None:
            return None
        window = self.window(w)
        late = [x for x in coverage.defensive_cooldowns_late if x.spell_id in self.raid]
        if late:
            name = self._spell(late[0].spell_id)
            went = [cooldown(x.spell_id, self._spell(x.spell_id)) for x in late[:1]]
            why = say([w.ref], went, " went up ", seconds_of(late[0].late_ms), " after the hit.")
            text = f"Press {name} before {window.text}."
            return StoryChange(text=text, authored=False, window_id=w.window_id, why=why)
        why, check = self._not_up(coverage, w)
        enough = "a raid cooldown" if w.needs == 1 else f"{w.needs} raid cooldowns"
        text = f"Have {enough} up for {window.text}."
        return StoryChange(text=text, authored=False, window_id=w.window_id, why=why, check=check)

    def _spell(self, spell_id: int) -> str:
        cast = next((c.spell_name for c in self.r.cooldowns if c.spell_id == spell_id), None)
        return cast or self.raid.get(spell_id) or self.r.abilities.get(spell_id, f"Spell {spell_id}")

    def _not_up(self, coverage: WindowCoverage, w: Window) -> tuple[Sentence, Sentence | None]:
        ready = {c.spell_id: c.spell_name for c in coverage.ready_unused if c.spell_id in self.raid}
        if ready:
            were = " was ready and not used." if len(ready) == 1 else " were ready and not used."
            spells = listed([cooldown(i, n) for i, n in ready.items()], self.limits.names)
            return say([w.ref], spells, were), None
        spent = {c.spell_id: c for c in coverage.spent_before if c.spell_id in self.raid}
        sure = next((c for c in spent.values() if c.certainty == "exact"), None)
        unsure = [c for c in spent.values() if c.certainty == "prompt"][: self.limits.checks]
        ask: list[str | StoryPart] = []
        for c in unsure:
            used = [cooldown(c.spell_id, c.spell_name), " (used ", seconds_of(c.before_ms), " before)"]
            ask += [*([" or "] if ask else []), *used]
        check = say([w.ref, *(c.cast_ref for c in unsure)], "Was ", ask, " back?") if unsure else None
        if sure is None:
            up = ["Only ", *self.active(w), " was up"] if w.active else ["None was up"]
            return say([w.ref], *up, " when it hit at ", time(w.t_ms), "."), check
        name = cooldown(sure.spell_id, sure.spell_name)
        return say([w.ref, sure.cast_ref], name, " had gone out ", seconds_of(sure.before_ms), " before it."), check

    def changes(self) -> list[StoryChange]:
        c = self.cause
        if not c.deaths or c.reason == "short":
            return []
        last = c.deaths[-1].t_ms
        since = c.since_ms if c.since_ms is not None else c.deaths[0].t_ms - self.limits.window_before_ms
        out: list[StoryChange | None] = []

        def failed(key: str) -> list[Failure]:
            return [f for f in self.facts.failures if f.source == key and since <= f.t_ms <= last]

        if c.kind == "enrage":
            step = self._cause_step()
            out.append(self.fix(c.sources[0], (), step.sentences[0] if step else None))
        elif c.kind == "tanks" and c.tank is not None and c.sources:
            out.append(self.fix(c.sources[0], failed(c.sources[0])))
        elif c.kind is not None:
            out += [self.fix(k, c.failures if len(c.sources) == 1 else failed(k)) for k in c.sources]
        if c.window is not None:
            out.append(self.cover(c.window))
        if c.kind is not None:
            out += [self.fix(k, failed(k)) for k, _ in c.others]
        else:
            out += [self.fix(k, failed(k)) for k in self._killed_failing(since, last)]
        before = self.window_before(c.t_ms if c.t_ms is not None else c.deaths[0].t_ms)
        if before is not None:
            out.append(self.cover(before))
        return self._first(out)

    def _killed_failing(self, since: int, last: int) -> list[str]:
        """Mechanics that killed at least ``killed_failing`` players each charged with failing them."""
        blamed: dict[str, set[int]] = defaultdict(set)
        for f in self.facts.failures:
            if since <= f.t_ms <= last:
                blamed[f.source] |= f.blamed
        kills = Counter(d.killer for d in self.cause.deaths if d.killer and d.player_id in blamed[d.killer])
        return [k for k, n in kills.most_common() if n >= self.limits.killed_failing]

    def _first(self, found: Iterable[StoryChange | None]) -> list[StoryChange]:
        out: list[StoryChange] = []
        for change in found:
            if change is not None and all(change.text != x.text for x in out):
                out.append(change)
        return out[: self.limits.changes]

    # -- a kill -----------------------------------------------------------------

    def closest(self) -> list[tuple[int, int, float]]:
        """The kill's closest calls: start, second of lowest health, and that health, worst first."""
        lim, seconds = self.limits, self.facts.seconds
        low = [
            s * SECOND_MS for s, x in enumerate(seconds) if x.living_pct is not None and x.living_pct < lim.close_pct
        ]
        runs: list[list[int]] = []
        times = [d.t_ms for d in self.facts.deaths]
        for t in times:
            if runs and t - runs[-1][-1] <= lim.close_gap_ms:
                runs[-1].append(t)
            else:
                runs.append([t])
        moments = sorted([*low, *(t for run in runs if len(run) >= lim.close_deaths for t in run)])
        calls: list[list[int]] = []
        for t in moments:
            if calls and t - calls[-1][-1] <= lim.close_gap_ms:
                calls[-1].append(t)
            else:
                calls.append([t])
        out = []
        for call in calls:
            span = range(call[0] // SECOND_MS, min(call[-1] // SECOND_MS, len(seconds) - 1) + 1)
            pct, second = min((v if (v := seconds[s].living_pct) is not None else 100.0, s) for s in span)
            out.append((call[0], second * SECOND_MS, pct))
        return sorted(out, key=lambda c: c[2])[: lim.close_calls]

    def _call_window(self, low_ms: int) -> Window | None:
        """The damage window that hit as the raid's health fell to its low."""
        hit = [w for w in self.facts.windows if low_ms - 2 * SECOND_MS <= w.t_ms <= low_ms + SECOND_MS]
        return hit[-1] if hit else None

    def _call_step(self, start: int, low_ms: int) -> StoryStep:
        w = self._call_window(low_ms)
        near = [d for d in self.facts.deaths if start - SECOND_MS <= d.t_ms <= low_ms + self.limits.close_gap_ms]
        sentences: list[Sentence] = []
        if w is not None:
            sentences.append(say([w.ref], self.window(w), " hit", *self.cooldowns_up(w)))
        fell = self.raid_health(w.t_ms if w is not None else low_ms)
        sentences += [fell] if fell else []
        if near:
            sentences.append(say(self.refs(near), self.people(d.player_id for d in near), " died."))
        if not sentences:
            living = self.facts.seconds[low_ms // SECOND_MS].living_pct or 0
            sentences.append(
                say([], "Living players averaged ", health(living, low_ms), " health at ", second(low_ms), ".")
            )
        subject = StorySubject(kind="window", id=w.window_id) if w is not None else StorySubject(kind="moment")
        return StoryStep(t_ms=w.t_ms if w is not None else start, group="closest", subject=subject, sentences=sentences)

    def kill(self) -> PullStory:
        calls = self.closest()
        steps = sorted((self._call_step(start, low) for start, low, _ in calls), key=lambda s: s.t_ms)
        won: list[Piece] = ["Killed in ", time(self.r.pull.duration_ms), "."]
        if not calls:
            verdict = say([self.pull_ref], *won, " Nothing came close.")
        else:
            _, low, pct = calls[0]
            w = self._call_window(low)
            what = [self.window(w)] if w is not None else [health(pct, low), " average health among the living"]
            refs = [self.pull_ref, *([w.ref] if w is not None else [])]
            verdict = say(refs, *won, " The closest call was ", what, " at ", second(low), ".")
        dead = self.facts.deaths
        died = [self.people(d.player_id for d in dead), " died."] if dead else ["Nobody died."]
        return PullStory(
            pull_key=self.key,
            outcome="kill",
            basis="kill",
            short="Killed",
            verdict=verdict,
            detail=[say([self.pull_ref, *self.refs(dead)], *died)],
            steps=steps,
            changes=self._clean_up(calls),
        )

    def _clean_up(self, calls: Sequence[tuple[int, int, float]]) -> list[StoryChange]:
        """A kill's list: a raid cooldown missing or late at the closest call, then failures the log charges to no
        one, then mechanics a player kept failing."""
        out: list[StoryChange | None] = []
        w = self._call_window(calls[0][1]) if calls else None
        coverage = self.coverage.get(w.ref) if w is not None else None
        if w is not None and coverage is not None:
            if any(x.spell_id in self.raid for x in coverage.defensive_cooldowns_late) or not w.covered:
                out.append(self.cover(w))
        by_source: dict[str, list[Failure]] = defaultdict(list)
        for f in self.facts.failures:
            by_source[f.source].append(f)
        raid = {k: [f for f in v if f.raid] for k, v in by_source.items()}
        for k, v in sorted(raid.items(), key=lambda kv: -len(kv[1])):
            if 0 < len(v) <= self.limits.raid_failures:
                out.append(self.fix(k, v))
        casts = {m.mechanic_id: m.clusters for m in self.r.mechanics}
        own: list[tuple[int, StoryChange | None]] = []
        for k, v in by_source.items():
            times = Counter(p for f in v for p in f.blamed)
            often = [
                (p, n)
                for p, n in times.most_common()
                if n >= self.limits.own_failures and n > self.limits.own_share * casts.get(k, 0) > 0
            ]
            if often:
                who = [p for f in v for p in f.blamed if p in dict(often)]
                worst = often[0][1]
                each = " each" if len(often) > 1 else ""
                why = say(
                    [make_ref(self.key, "mech", k), *self.failure_refs(f for f in v if f.blamed & set(who))],
                    self.people(p for p, _ in often),
                    f" failed it up to {worst} times{each}" if len(often) > 1 else f" failed it {worst} times",
                    *(", of ", count(casts[k], "cast"), "."),
                )
                own.append((len(often) * worst, self.fix(k, v, why)))
        out += [c for _, c in sorted(own, key=lambda x: -x[0])]
        return self._first(out)

    # -- the whole --------------------------------------------------------------

    def tell(self) -> PullStory:
        if self.r.pull.kill:
            return self.kill()
        c = self.cause
        return PullStory(
            pull_key=self.key,
            outcome="wipe",
            basis="cause" if c.kind else "short" if c.reason == "short" else "facts",
            cause=c.kind,
            sure=c.sure,
            sources=[subject_of(self.source(k)) for k in c.sources],
            short=self.short(),
            verdict=self.verdict(),
            detail=self.detail(),
            steps=self.steps(),
            after=[] if c.reason == "short" else self.after(),
            changes=self.changes(),
        )

    def short(self) -> str:
        c = self.cause
        if c.reason == "short":
            return "Ended early" if self.facts.deaths else "Reset"
        if c.kind is None:
            return _NO_CAUSE[c.reason or "mixed"]
        return _SHORT.get(c.kind) or " and ".join(self.source(k).name for k in c.sources)


def pull_story(
    r: PullRecords,
    facts: PullFacts,
    cause: PullCause,
    defensive: CooldownRegistry,
    limits: StoryLimits = DEFAULT_STORY_LIMITS,
) -> PullStory:
    """
    The story of a pull.

    Args:
        r: The pull's records; its annotated frame isn't read.
        facts: What ``pull_facts`` gathered from it.
        cause: What ``pull_cause`` made of them; not read for a kill.
        defensive: The defensive cooldown file, for which spells cover the raid.
        limits: How much is told.
    """
    return _Story(
        r, facts, cause, {c.spell_id: c.name for c in defensive.cooldowns if c.target == "raid"}, limits
    ).tell()


__all__ = ["pull_story"]
