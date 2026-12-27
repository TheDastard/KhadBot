"""
encounter/analysis/damage_text.py

Words what a pull's raid cooldowns met (``damage_taken``) and defines the models it is served as. Like a pull's story,
each sentence is parts with the refs it rests on (``story_text``), and its numbers are served beside it.

The page is opened by a healer, so nothing here ranks anyone or grades a cast. A cooldown between damage windows is a
fact and no mistake, one that came after a hit is told by how long after, a cooldown that may have been back is only
ever asked about, a buff that procced is up like any other, and nothing says what a ready one should have done: the
log can't show what it was kept for.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from khadbot.encounter.analysis.cause_limits import (
    DEFAULT_STORY_LIMITS,
    DEFAULT_THROUGHPUT_LIMITS,
    StoryLimits,
    ThroughputLimits,
)
from khadbot.encounter.analysis.damage_taken import (
    KNOWN_PROCS,
    BigHit,
    CastFacts,
    DamageFacts,
    RaidCast,
    Relation,
    RelationKind,
    WindowFacts,
    WindowState,
)
from khadbot.encounter.analysis.health import raid_fell
from khadbot.encounter.analysis.pull_facts import PullFacts
from khadbot.encounter.analysis.story_text import (
    Piece,
    Sentence,
    StoryPart,
    clock,
    cooldown,
    count,
    damage,
    health_fell,
    listed,
    player,
    say,
    second,
    seconds_of,
    time,
)
from khadbot.encounter.models import Ref, SpentCooldown, make_ref

if TYPE_CHECKING:
    from khadbot.encounter.digest import PullRecords

_DETAIL = 2  # sentences under the opening one

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class WindowCooldown(BaseModel):
    """A raid cooldown beside one damage window."""

    spell_id: int
    name: str
    player: str | None = Field(default=None, description="Who cast it; null for a buff with no cast in the log")
    player_id: int | None = None
    ref: Ref | None = Field(default=None, description="The cast; null for a buff with no cast in the log")
    procced: bool = Field(default=False, description="Its buff came from a random proc, not a cast")
    gap_ms: int | None = Field(
        default=None,
        description="Came after: how long after the window's first hit it was cast. Ended before: how long before that "
        "hit its effect ended. On cooldown and to check: how long before that hit it was cast. Null for one that was up",
    )
    from_cast: bool = Field(
        default=False,
        description="Ended before: `gap_ms` counts from the cast, since when its effect ended isn't known",
    )
    question: Sentence | None = Field(
        default=None, description="To check: what the log can't answer, as a question. Null for the others"
    )


class ReadyRaidCooldown(BaseModel):
    """A raid cooldown that was certainly ready as a window hit, and wasn't cast for it."""

    spell_id: int
    name: str
    players: list[str] = Field(description="Who had it ready. The log can't show what they were kept for")


class KilledPlayer(BaseModel):
    actor_id: int
    name: str
    ref: Ref
    t_ms: int = Field(description="ms from fight start")


class DamageWindowAnswer(BaseModel):
    """One hit of a known damage window and the raid cooldowns around it."""

    ref: Ref
    window_id: str
    name: str
    occurrence: int = Field(description="Which of this window's hits in the pull, from 1")
    t_ms: int = Field(description="Its first hit, ms from fight start")
    end_ms: int = Field(description="Its last hit, ms from fight start")
    after_wipe: bool = Field(description="It hit once the pull was decided, so no sentence about the pull counts it")
    state: WindowState = Field(
        description="`covered`: enough raid cooldowns were up at its first hit, as the pull's records count them. "
        "`after`: too few were, and one was cast during it or just after. `uncovered`: neither"
    )
    active: int = Field(description="Raid cooldowns up at its first hit")
    needs: int = Field(description="How many the encounter file says it takes")
    damage: int = Field(
        description="The most damage the raid took over the limits' `span_s` around it, from any source"
    )
    share: float | None = Field(description="That damage as a share of the raid's full health; null when unknown")
    health_before_pct: float | None = Field(description="The raid's average health in the second before it, percent")
    health_low_pct: float | None = Field(description="Its lowest in the three seconds from the first hit, percent")
    up: list[WindowCooldown] = Field(description="Up at its first hit, those with no cast in the log last")
    came_after: list[WindowCooldown] = Field(description="Cast during it, or up to the limits' `after_ms` after")
    ended_before: list[WindowCooldown] = Field(description="Over at most the limits' `before_ms` before it")
    ready: list[ReadyRaidCooldown]
    on_cooldown: list[WindowCooldown] = Field(description="Certainly still on cooldown")
    to_check: list[WindowCooldown] = Field(description="Cast before it, and the log can't tell whether they were back")
    killed: list[KilledPlayer] = Field(description="Players its own damage killed")
    answer: Sentence = Field(description="The sentence its own page opens with")
    detail: list[Sentence] = Field(description="What else that page opens with")
    row: list[Sentence] = Field(description="The same in short, for a list under the window's name; names no holder")


class BigHitAnswer(BaseModel):
    """A stretch of heavy damage that no known window covers. Its cause isn't named."""

    t_ms: int = Field(description="Its middle second, where the timeline's line peaks, ms from fight start")
    from_ms: int
    to_ms: int
    damage: int = Field(description="Damage the raid took in it, absorbed damage included")
    share: float = Field(description="That damage as a share of the raid's full health; above 1 is more than all of it")
    label: str = Field(description="Its time and size, such as `5:00 · 4.1M/s`")
    casts: list[Ref] = Field(description="Raid cooldowns up in it, or cast up to the limits' `after_ms` after")
    sentences: list[Sentence]


class CastMoment(BaseModel):
    """One thing a cast met."""

    kind: RelationKind
    ref: Ref | None = Field(default=None, description="The window's; null for a big hit")
    t_ms: int = Field(description="The window's first hit or the big hit's `t_ms`")
    gap_ms: int | None = Field(description="How long after or before the window's first hit; null when it was up")
    text: str = Field(description="In words, such as `1.4 s after Imbibe #3`")


class RaidCastAnswer(BaseModel):
    """One cast of a raid-wide defensive cooldown and what it met."""

    ref: Ref
    spell_id: int
    name: str
    player: str
    player_id: int | None
    t_ms: int = Field(description="ms from fight start")
    end_ms: int | None = Field(
        description="When its effect ended, by the buff the log shows, which can outlast the cast itself. Null when it "
        "leaves none"
    )
    after_wipe: bool
    kind: RelationKind = Field(
        description="The first that holds: `up` as a window hit, cast `during` one, cast just `after` its first hit, "
        "met a `big_hit`, ended just `before` a window, or `between` them, which is a fact and no mistake"
    )
    note: str | None = Field(description="That in a few words, for the end of the cast's bar; null when nothing hit")
    met: list[CastMoment] = Field(description="Every one that holds, in the same order")
    shared_with: list[str] = Field(
        description="Others whose cast of the same spell overlaps this one. The log joins their buffs, so a window in "
        "that part counts for both"
    )


class AfterWipe(BaseModel):
    """What came once the pull was decided, which no sentence about the pull counts."""

    windows: int
    casts: int
    sentence: Sentence | None


class PullDamageTaken(BaseModel):
    """Did the raid's cooldowns meet the moments that needed them?"""

    pull_key: str
    outcome: Literal["wipe", "kill"]
    has_encounter_file: bool
    windows_known: bool = Field(description="The encounter file lists damage windows for this boss")
    raid_health: int | None = Field(
        description="Every player's full health together, worked out from how far hits moved it. Null when the log "
        "shows no health, and then no big hit is marked"
    )
    limits: ThroughputLimits = Field(description="The numbers this answer was worked out with")
    answer: Sentence = Field(description="The sentence the page opens with")
    detail: list[Sentence] = Field(description="At most two more, shown under it")
    lanes: list[Sentence] = Field(description="What the pull's raid cooldowns met, for beside their lanes")
    windows: list[DamageWindowAnswer] = Field(description="In time order")
    big_hits: list[BigHitAnswer] = Field(description="In time order")
    casts: list[RaidCastAnswer] = Field(description="In time order")
    after_wipe: AfterWipe


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------


def _was(n: int) -> str:
    return "was" if n == 1 else "were"


def _pct(share: float) -> StoryPart:
    return StoryPart(text=f"{share * 100:.0f}%", kind="count", value=share * 100)


def _capital(pieces: list[str | StoryPart]) -> list[str | StoryPart]:
    first = pieces[0]
    return [first[:1].upper() + first[1:], *pieces[1:]] if isinstance(first, str) else pieces


class _Words:
    def __init__(
        self,
        r: PullRecords,
        facts: PullFacts,
        found: DamageFacts,
        limits: ThroughputLimits,
        story: StoryLimits,
    ) -> None:
        self.r, self.facts, self.found, self.limits, self.story = r, facts, found, limits, story
        self.pull = make_ref(r.pull.pull_key, "pull")
        self.cutoff = r.digest.cutoff_ms
        self.windows = [w for w in found.windows if not w.after_wipe]
        self.casts = [c for c in found.casts if not c.after_wipe]
        self.known = bool(r.enc and r.enc.damage_windows)
        kinds = {w.w.window_id for w in found.windows}
        self.one_kind = len(kinds) == 1
        self.ids = {a.name: a.actor_id for a in r.actors if a.kind == "player"}

    # -- pieces -----------------------------------------------------------------

    @staticmethod
    def hit(w: WindowFacts) -> StoryPart:
        """``Imbibe #5``."""
        return StoryPart(
            text=f"{w.name} #{w.w.occurrence}", kind="window", id=w.w.window_id, value=float(w.w.occurrence)
        )

    @staticmethod
    def kind_of(w: WindowFacts) -> StoryPart:
        return StoryPart(text=w.name, kind="window", id=w.w.window_id)

    def spell(self, spell_id: int) -> StoryPart:
        return cooldown(spell_id, self.found.spells.get(spell_id, f"Spell {spell_id}"))

    def spells(self, ids: Iterable[int], most: int | None = None) -> list[str | StoryPart]:
        return listed([self.spell(i) for i in dict.fromkeys(ids)], most)

    @property
    def before_wipe(self) -> str:
        return " before the wipe" if self.cutoff is not None else ""

    # -- the opening ------------------------------------------------------------

    def answer(self) -> Sentence:
        ws = self.windows
        if not ws:
            return self._no_windows()
        n, covered = len(ws), sum(w.w.covered for w in ws)
        several = any(w.w.expected_defensive_cooldowns > 1 for w in ws)
        yes = "Enough raid cooldowns were up" if several else "A raid cooldown was up"
        no = "Too few raid cooldowns were up" if several else "No raid cooldown was up"
        refs = [w.w.ref for w in ws]
        if len({w.w.window_id for w in ws}) == 1:
            name = self.kind_of(ws[0])
            if n == 1:
                return say(refs, yes if covered else no, " when ", name, " hit.")
            if covered == 0:
                times: list[Piece] = [" either time "] if n == 2 else [" any of the ", count(n), " times "]
                return say(refs, no, *times, name, " hit.")
            if covered == n:
                times = [" both times "] if n == 2 else [" all ", count(n), " times "]
                return say(refs, yes, *times, name, " hit.")
            return say(refs, yes, " ", count(covered), " of the ", count(n), " times ", name, " hit.")
        if covered == 0:
            return say(refs, no, " for any of the ", count(n), " damage windows.")
        if covered == n:
            return say(refs, yes, " for ", "both" if n == 2 else ["all ", count(n)], " damage windows.")
        return say(refs, yes, " for ", count(covered), " of the ", count(n), " damage windows.")

    def _no_windows(self) -> Sentence:
        end = self.r.pull.duration_ms
        if self.known:
            hit = "hit before the wipe, " if self.found.windows else "hit in this pull, "
            return say([self.pull], "No known damage window ", hit, "which ended at ", time(end), ".")
        peak = self.found.peak
        if peak is None or not peak.damage:
            return say([self.pull], "The log shows no damage on the raid in this pull.")
        rate = damage(peak.damage / self.limits.span_s, peak.from_ms, " a second")
        over = [" over ", count(self.limits.span_s, "second"), "."]
        return say([], "The raid took its heaviest damage at ", second(peak.t_ms), ": ", rate, *over)

    def detail(self) -> list[Sentence]:
        """At most ``_DETAIL``: what the opening sentence would mislead without, then what a window did."""
        out = [] if self.known else [say([self.pull], "No damage windows are known for this boss.")]
        out += [self._uncast()] if any(w.only_uncast for w in self.windows) else []
        if not self.casts and not (self.windows and all(w.only_uncast for w in self.windows)):
            out.append(say([self.pull], f"The log shows no raid cooldown cast{self.before_wipe or ' in this pull'}."))
        out += [s for s in (self._killed_most(), self._followed()) if s is not None]
        return out[:_DETAIL]

    def uncast(self, spells: Iterable[int], end: str) -> list[str | StoryPart]:
        """Buffs with no cast in the log: ``an Ascendance that procced``, or the spells alone where that isn't known."""
        found = list(dict.fromkeys(spells))
        if len(found) != 1 or found[0] not in KNOWN_PROCS:
            return [*self.spells(found), end]
        spell = self.spell(found[0])
        return ["an " if spell.text[:1] in "AEIOU" else "a ", spell, " that procced", end]

    def _uncast(self) -> Sentence:
        """The windows covered by a buff nobody is seen casting, and nothing else."""
        ws = [w for w in self.windows if w.only_uncast]
        spells = [s for w in ws for s in w.uncast]
        where: list[Piece] = (
            ["At ", listed([self.hit(w) for w in ws], self.story.names), " that was "]
            if len(self.windows) > 1
            else ["It was "]
        )
        shows = f", and the log shows no raid cooldown cast{self.before_wipe or ' in this pull'}."
        none = not self.casts and len(ws) == len(self.windows)
        return say([w.w.ref for w in ws], *where, self.uncast(spells, shows if none else ", with no cast in the log."))

    def _killed_most(self) -> Sentence | None:
        w = max(self.windows, key=lambda w: (len(w.killed), w.w.t_ms), default=None)
        return self.killed(w, self.hit(w), " killed ") if w is not None and w.killed else None

    def killed(self, w: WindowFacts, *start: Piece) -> Sentence:
        names = listed([player(d.player_id, d.name) for d in w.killed], self.story.names)
        return say([w.w.ref, *(d.ref for d in w.killed)], *start, names, ".")

    def _followed(self) -> Sentence | None:
        w = next((w for w in self.windows if w.state == "after"), None)
        if w is None:
            return None
        c, gap = w.came_after[0]
        if c.t_ms <= w.w.end_ms:
            return say([w.w.ref, c.ref], self.spell(c.spell_id), " came ", seconds_of(gap), " into ", self.hit(w), ".")
        return say([w.w.ref, c.ref], self.spell(c.spell_id), " followed ", self.hit(w), " by ", seconds_of(gap), ".")

    # -- beside the lanes -------------------------------------------------------

    def lanes(self) -> list[Sentence]:
        """How many casts met what: each counted once, by the first thing it met."""
        if not self.casts:
            return []
        n, by = len(self.casts), Counter(c.kind for c in self.casts)
        cast: list[Piece] = [count(n, "raid cooldown"), f" cast{self.before_wipe}, "]
        refs = [c.cast.ref for c in self.casts]
        name: str | StoryPart = self.kind_of(self.windows[0]) if self.windows and self.one_kind else "a window"
        met = by["up"] + by["during"] + by["after"]
        big = "met another big hit" if met else "met a big hit"
        began: list[str | StoryPart] = ["came after it began"] if by["up"] and self.one_kind else []
        away = "went out between windows" if self.windows else "went out at other times"
        groups: list[tuple[int, list[str | StoryPart]]] = [
            (by["up"], ["up as ", name, " hit"]),
            (by["during"] + by["after"], began or ["came after ", name, " began"]),
            (by["big_hit"], [big]),
            (by["before"] + by["between"], [away]),
        ]
        told = [(k, words) for k, words in groups if k]
        if not self.windows and not by["big_hit"]:
            return [say(refs, "The raid cast ", count(n, "raid cooldown"), f"{self.before_wipe}.")]
        if len(told) == 1:
            verb = f"{_was(n)} " if by["up"] else ""
            whole = "The one raid cooldown" if n == 1 else ["All ", count(n, "raid cooldown")]
            return [say(refs, whole, f" cast{self.before_wipe} {verb}", told[0][1], ".")]
        pieces: list[Piece] = []
        for i, (k, words) in enumerate(told):
            pieces += [" and " if i == len(told) - 1 else ", "] if i else []
            pieces += [count(k), " ", *([f"{_was(k)} "] if words[0] == "up as " else []), words]
        return [say(refs, "Of ", *cast, *pieces, ".")]

    # -- one window -------------------------------------------------------------

    def window(self, w: WindowFacts) -> DamageWindowAnswer:
        fell = raid_fell(self.facts.seconds, w.w.t_ms)
        spent = [(s, s.certainty == "exact") for s in w.spent]
        return DamageWindowAnswer(
            ref=w.w.ref,
            window_id=w.w.window_id,
            name=w.name,
            occurrence=w.w.occurrence,
            t_ms=w.w.t_ms,
            end_ms=w.w.end_ms,
            after_wipe=w.after_wipe,
            state=w.state,
            active=len(w.w.defensive_cooldowns_active),
            needs=w.w.expected_defensive_cooldowns,
            damage=w.damage,
            share=w.share,
            health_before_pct=fell.before_pct if fell else None,
            health_low_pct=fell.low_pct if fell else None,
            up=[self._beside(c) for c in w.up]
            + [WindowCooldown(spell_id=s, name=self.spell(s).text, procced=s in KNOWN_PROCS) for s in w.uncast],
            came_after=[self._beside(c, gap) for c, gap in w.came_after],
            ended_before=[self._beside(c, x.gap_ms, x.from_cast) for c, x in w.ended_before],
            ready=[
                ReadyRaidCooldown(spell_id=s, name=self.spell(s).text, players=list(players))
                for s, players in w.ready.items()
            ],
            on_cooldown=[self._spent(w, s) for s, sure in spent if sure],
            to_check=[self._spent(w, s) for s, sure in spent if not sure],
            killed=[KilledPlayer(actor_id=d.player_id, name=d.name, ref=d.ref, t_ms=d.t_ms) for d in w.killed],
            answer=self._window_answer(w),
            detail=self._window_detail(w),
            row=self._row(w),
        )

    @staticmethod
    def _beside(c: RaidCast, gap_ms: int | None = None, from_cast: bool = False) -> WindowCooldown:
        return WindowCooldown(
            spell_id=c.spell_id,
            name=c.name,
            player=c.caster,
            player_id=c.caster_id,
            ref=c.ref,
            gap_ms=gap_ms,
            from_cast=from_cast,
        )

    def _spent(self, w: WindowFacts, s: SpentCooldown) -> WindowCooldown:
        ask = None
        if s.certainty != "exact":
            ago = [" It was cast ", seconds_of(s.before_ms), " before."]
            ask = say([w.w.ref, s.cast_ref], "Was ", self.spell(s.spell_id), " back?", *ago)
        return WindowCooldown(
            spell_id=s.spell_id,
            name=s.spell_name,
            player=s.player,
            player_id=self.ids.get(s.player),
            ref=s.cast_ref,
            gap_ms=s.before_ms,
            question=ask,
        )

    def _up_refs(self, w: WindowFacts) -> list[Ref]:
        return [w.w.ref, *(c.ref for c in w.up)]

    def _window_answer(self, w: WindowFacts) -> Sentence:
        active, needs = w.w.defensive_cooldowns_active, w.w.expected_defensive_cooldowns
        refs = self._up_refs(w)
        if not active:
            ready = sum(len(p) for p in w.ready.values())
            known = [", and ", count(ready), f" {_was(ready)} ready."] if ready else ["."]
            if not ready and w.spent and not w.came_after:  # one that came may have been ready
                known = [", and none was certainly ready."]
            return say(refs, "No raid cooldown was up for ", self.hit(w), *known)
        if len(active) < needs:
            of: list[Piece] = [count(len(active)), " of the ", count(needs), " raid cooldowns ", self.hit(w)]
            return say(refs, *of, f" needs {_was(len(active))} up: ", self.spells(active), ".")
        if w.only_uncast and not w.up:
            up = _capital(self.uncast(active, f" {_was(len(active))} up for "))
            return say(refs, up, self.hit(w), ", with no cast in the log.")
        return say(refs, self.spells(active), f" {_was(len(active))} up for ", self.hit(w), ".")

    def _window_detail(self, w: WindowFacts) -> list[Sentence]:
        out = [health_fell(self.facts.seconds, w.w.t_ms, self.story.health_fell_pct)]
        if w.up and w.uncast:
            out.append(say([w.w.ref], "There was ", self.uncast(w.uncast, ", with no cast in the log.")))
        out += [self._came_after(w), self._ended(w), self.killed(w, self.hit(w), " killed ") if w.killed else None]
        if w.after_wipe:
            out.append(say([w.w.ref], "It hit once the pull was decided."))
        return [s for s in out if s is not None]

    def _came_after(self, w: WindowFacts) -> Sentence | None:
        if not w.came_after:
            return None
        refs = [w.w.ref, *(c.ref for c, _ in w.came_after)]
        if len(w.came_after) == 1:
            c, gap = w.came_after[0]
            return say(refs, self.spell(c.spell_id), " came ", seconds_of(gap), " after its first hit.")
        most = self.story.names if len(w.came_after) > self.story.names + 1 else len(w.came_after)
        pieces: list[Piece] = []
        for i, (c, gap) in enumerate(w.came_after[:most]):
            pieces += [" and " if i == len(w.came_after) - 1 else ", "] if i else []
            pieces += [self.spell(c.spell_id), " (", seconds_of(gap), ")"]
        more = [" and ", count(len(w.came_after) - most, "more", "more")] if most < len(w.came_after) else []
        return say(refs, "After its first hit came ", *pieces, *more, ".")

    def _ended(self, w: WindowFacts) -> Sentence | None:
        """The last to end before it, where nothing was up."""
        if not w.ended_before or w.w.defensive_cooldowns_active:
            return None
        c, x = min(w.ended_before, key=lambda e: e[1].gap_ms)
        how = " was cast " if x.from_cast else " had ended "
        return say([w.w.ref, c.ref], self.spell(c.spell_id), how, seconds_of(x.gap_ms), " before it hit.")

    def _row(self, w: WindowFacts) -> list[Sentence]:
        active, refs = w.w.defensive_cooldowns_active, self._up_refs(w)
        out: list[Sentence | None] = []
        if w.only_uncast and not w.up:
            end = f" {_was(len(active))} up, with no cast in the log."
            out.append(say(refs, _capital(self.uncast(active, end))))
        elif active:
            needs = "" if w.w.covered else f" of the {w.w.expected_defensive_cooldowns} it needs"
            out.append(
                say(refs, *(["Only "] if needs else []), self.spells(active), f" {_was(len(active))} up{needs}.")
            )
        elif w.state == "uncovered":
            out.append(say(refs, "No raid cooldown was up."))
        if not w.w.covered:
            out += [self._came_after(w), self._ended(w)]
        out.append(self.killed(w, "Killed ") if w.killed else None)
        if not w.w.covered and w.ready:
            ready = self.spells(w.ready, self.story.names)
            out.append(say([w.w.ref], ready, f" {_was(len(w.ready))} ready."))
        return [s for s in out if s is not None]

    # -- big hits and casts -----------------------------------------------------

    def big_hit(self, h: BigHit) -> BigHitAnswer:
        met = [c.cast for c in self.casts if any(x.hit is h for x in c.relations)]
        size: list[Piece] = [damage(h.damage, h.from_ms), " in ", count(self.limits.span_s, "second"), ", "]
        out = [say([], *size, _pct(h.share), " of the raid's health.")]
        if met:
            out.append(say([c.ref for c in met], self.spells(c.spell_id for c in met), " met it."))
        rate = damage(h.damage / self.limits.span_s, h.from_ms).text
        return BigHitAnswer(
            t_ms=h.t_ms,
            from_ms=h.from_ms,
            to_ms=h.to_ms,
            damage=h.damage,
            share=h.share,
            label=f"{clock(h.t_ms)} · {rate}/s",
            casts=[c.ref for c in met],
            sentences=out,
        )

    def cast(self, c: CastFacts) -> RaidCastAnswer:
        return RaidCastAnswer(
            ref=c.cast.ref,
            spell_id=c.cast.spell_id,
            name=c.cast.name,
            player=c.cast.caster,
            player_id=c.cast.caster_id,
            t_ms=c.cast.t_ms,
            end_ms=c.cast.end_ms,
            after_wipe=c.after_wipe,
            kind=c.kind,
            note=self._note(c),
            met=[self._moment(x) for x in c.relations if x.kind != "between"],
            shared_with=list(c.shared_with),
        )

    def _note(self, c: CastFacts) -> str | None:
        if c.after_wipe:
            return "after the wipe"
        if c.kind == "between":
            return "between windows" if self.windows else "between big hits" if self.found.big_hits else None
        first = [x for x in c.relations if x.kind == c.kind]
        if c.kind == "up":
            return "up for " + " and ".join(self._short(x) for x in first)
        return self._moment(first[0], short=True).text

    def _named(self, w: WindowFacts | None, x: Relation) -> str:
        assert x.window is not None
        return f"{w.name if w else x.window.window_id} #{x.window.occurrence}"

    def _short(self, x: Relation) -> str:
        """The window as a lane names it: by number alone when the pull has one kind of window."""
        assert x.window is not None
        if self.one_kind:
            return f"#{x.window.occurrence}"
        return self._named(next((w for w in self.found.windows if w.w is x.window), None), x)

    def _moment(self, x: Relation, *, short: bool = False) -> CastMoment:
        if x.hit is not None:
            return CastMoment(kind=x.kind, t_ms=x.hit.t_ms, gap_ms=None, text=f"at the {clock(x.hit.t_ms)} hit")
        assert x.window is not None
        name = (
            self._short(x) if short else self._named(next((w for w in self.found.windows if w.w is x.window), None), x)
        )
        gap = seconds_of(x.gap_ms).text
        text = {
            "up": f"up for {name}",
            "during": f"{gap} into {name}",
            "after": f"{gap} after {name}",
            "before": f"{'cast' if x.from_cast else 'ended'} {gap} before {name}",
        }[x.kind]
        return CastMoment(
            kind=x.kind,
            ref=x.window.ref,
            t_ms=x.window.t_ms,
            gap_ms=None if x.kind == "up" else x.gap_ms,
            text=text,
        )

    # -- after the wipe ---------------------------------------------------------

    def after_wipe(self) -> AfterWipe:
        ws = [w for w in self.found.windows if w.after_wipe]
        cs = [c.cast for c in self.found.casts if c.after_wipe]
        what: list[str | StoryPart] = []
        if ws:
            what.append(count(len(ws), "damage window"))
        if cs:
            what.append(count(len(cs), "raid cooldown"))
        told = (
            say([*(w.w.ref for w in ws), *(c.ref for c in cs)], listed(what), " came after the wipe.") if what else None
        )
        return AfterWipe(windows=len(ws), casts=len(cs), sentence=told)


def pull_damage(
    r: PullRecords,
    facts: PullFacts,
    found: DamageFacts,
    *,
    limits: ThroughputLimits = DEFAULT_THROUGHPUT_LIMITS,
    story: StoryLimits = DEFAULT_STORY_LIMITS,
) -> PullDamageTaken:
    """
    ``found`` in words.

    Args:
        r: The pull's records.
        facts: What the wipe rule reads, for the raid's health.
        found: ``damage_taken.damage_facts``, worked out with the same ``limits``.
        limits: Served beside the answer.
        story: How many names a sentence takes and how far health has to fall to be told, as in the pull's story.
    """
    words = _Words(r, facts, found, limits, story)
    return PullDamageTaken(
        pull_key=r.pull.pull_key,
        outcome="kill" if r.pull.kill else "wipe",
        has_encounter_file=r.enc is not None,
        windows_known=words.known,
        raid_health=found.raid_health,
        limits=limits,
        answer=words.answer(),
        detail=words.detail(),
        lanes=words.lanes(),
        windows=[words.window(w) for w in found.windows],
        big_hits=[words.big_hit(h) for h in found.big_hits],
        casts=[words.cast(c) for c in found.casts],
        after_wipe=words.after_wipe(),
    )


__all__ = ["PullDamageTaken", "pull_damage"]
