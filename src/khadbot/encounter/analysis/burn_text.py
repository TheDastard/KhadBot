"""
encounter/analysis/burn_text.py

Words what a pull's burn windows came to (``burn_results``) and defines the models they are served as. Like a pull's
story, each sentence is parts with the refs it rests on (``story_text``), and its numbers are served beside it.

Nothing here grades a cooldown. Through an ``optimal`` window one kept back is only ever asked about; through a
``critical`` one it is stated as what the log shows. A cooldown cast before a window is a fact, and whether it was back
is a question wherever the log can't tell.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from khadbot.encounter.analysis.burn_results import BurnFacts, Unfinished
from khadbot.encounter.analysis.story_text import (
    Piece,
    Sentence,
    StoryPart,
    cooldown,
    count,
    listed,
    player,
    say,
    seconds_of,
    time,
)
from khadbot.encounter.models import Ref, SpentCooldown, Stakes, make_ref

if TYPE_CHECKING:
    from khadbot.encounter.digest import PullRecords

_STAKES_LINES = 2  # kinds of window told under the opening sentence

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class BurnCooldown(BaseModel):
    """An offensive cooldown beside one burn window: active in it, kept back through it or cast before it."""

    player: str
    player_id: int | None = None
    spell_id: int
    name: str
    ref: Ref | None = Field(default=None, description="The cast; null for one kept back")
    t_ms: int | None = Field(default=None, description="When it was cast, ms from fight start; null for one kept back")
    before_ms: int | None = Field(
        default=None, description="Cast before the window: how long before it opened; null for the others"
    )
    question: bool = Field(default=False, description="The log can't settle it, so `words` asks")
    words: Sentence | None = Field(default=None, description="What to say of it; null for one active in the window")


class BurnWindowAnswer(BaseModel):
    """One occurrence of a burn window."""

    ref: Ref
    burn_id: str
    name: str
    occurrence: int = Field(description="Which of this window's occurrences in the pull, from 1")
    stakes: Stakes = Field(
        description="`critical`: missing it wipes the raid. `optimal`: using it only eases or shortens the fight"
    )
    start_ms: int
    end_ms: int
    after_wipe: bool = Field(description="It opened once the pull was decided, so no sentence about the pull counts it")
    ends_with_adds: bool = Field(description="It runs as long as its adds live, so its length is a result")
    length_ms: int | None = Field(
        description="How long the adds lived; null where the window isn't measured so, or `unfinished` says why"
    )
    unfinished: Unfinished | None = Field(
        description="Why a window that ends with its adds has no length: still up at the `kill`, or when the pull was "
        "decided or over (`pull_end`), or holding only part of a set whose adds went quiet and hit again (`split`)"
    )
    used: list[BurnCooldown] = Field(description="Offensive casts whose effect covered part of it, in time order")
    held: list[BurnCooldown] = Field(description="Ready for the whole window, their player alive, and not cast in it")
    cast_before: list[BurnCooldown] = Field(
        description="On cooldown, or maybe, as it opened because of a cast before it; raid-wide offensives left out"
    )
    answer: Sentence = Field(description="The sentence its own page opens with")
    detail: list[Sentence] = Field(description="What else that page opens with")


class PullBurnWindows(BaseModel):
    """A pull's burn windows: how long their adds lived and which offensive cooldowns were around them."""

    pull_key: str
    outcome: Literal["wipe", "kill"]
    has_encounter_file: bool
    windows_known: bool = Field(description="The encounter file names burn windows")
    answer: Sentence = Field(description="The sentence the page opens with")
    detail: list[Sentence]
    windows: list[BurnWindowAnswer] = Field(description="In time order")
    damage_by_target: Literal["not_stored", "not_shown"] = Field(
        description="Damage to enemies isn't served by window. `not_stored`: the pull was loaded without it. "
        "`not_shown`: the pull has it, and no page reads it yet"
    )


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------


def _seconds(ms: int) -> int:
    return round(ms / 1000)


def _numbers(windows: list[BurnFacts]) -> list[str | StoryPart]:
    """``Living venoms #2 and #3``; windows of two kinds are each named."""
    one = len({w.use.burn_id for w in windows}) == 1
    names: list[str | StoryPart] = [
        f"#{w.use.occurrence}" if one and i else f"{w.name} #{w.use.occurrence}" for i, w in enumerate(windows)
    ]
    return listed(names)


class _Words:
    def __init__(self, r: PullRecords, found: tuple[BurnFacts, ...]) -> None:
        self.r, self.found = r, found
        self.pull = make_ref(r.pull.pull_key, "pull")
        self.cutoff = r.digest.cutoff_ms
        self.before = [w for w in found if not w.after_wipe]
        self.ids = {a.name: a.actor_id for a in r.actors if a.kind == "player"}

    # -- pieces -----------------------------------------------------------------

    def who(self, name: str) -> str | StoryPart:
        actor = self.ids.get(name)
        return name if actor is None else player(actor, name)

    def ended(self, how: Unfinished) -> str:
        if how == "kill":
            return "at the kill"
        return "when the pull ended" if self.cutoff is None else "when the raid was lost"

    def still_up(self, windows: list[BurnFacts]) -> Sentence:
        first = windows[0].unfinished or "pull_end"
        one = len(windows) == 1
        return say(
            [w.use.ref for w in windows],
            _numbers(windows),
            f" {'was' if one else 'were'} still up {self.ended(first)}, so how long ",
            "it" if one else "they",
            " lived isn't a result.",
        )

    def in_part(self, windows: list[BurnFacts]) -> Sentence:
        one = len(windows) == 1
        return say(
            [w.use.ref for w in windows],
            _numbers(windows),
            f" {'has' if one else 'have'} no length: a set's adds went quiet and hit again, which splits it in two.",
        )

    def no_length(self, windows: list[BurnFacts]) -> list[Sentence]:
        """A sentence for the sets still up, and one for those split in two."""
        out = []
        if up := [w for w in windows if w.unfinished in ("kill", "pull_end")]:
            out.append(self.still_up(up))
        if split := [w for w in windows if w.unfinished == "split"]:
            out.append(self.in_part(split))
        return out

    # -- the pull ---------------------------------------------------------------

    def answer(self) -> Sentence:
        if not (self.r.enc and self.r.enc.burn_windows):
            return say([self.pull], "No burn windows are known for this boss.")
        if not self.found:
            return say([self.pull], "No burn window opened in this pull, which ended at ", self.end(), ".")
        if not self.before:
            return say([w.use.ref for w in self.found], "No burn window opened before the wipe was decided.")
        measured = [w for w in self.before if w.ends_with_adds]
        if measured:
            return self.lived(measured)
        return self.opened()

    def end(self) -> StoryPart:
        return time(self.r.pull.duration_ms)

    def lived(self, measured: list[BurnFacts]) -> Sentence:
        done = [w for w in measured if w.length_ms is not None]
        if not done:
            names = measured[0].name if len({w.use.burn_id for w in measured}) == 1 else "the burn windows"
            return say([w.use.ref for w in measured], "No set of adds from ", names, " has a length on this pull.")
        quickest = min(done, key=lambda w: (w.length_ms or 0, w.use.occurrence))
        longest = max(done, key=lambda w: (w.length_ms or 0, -w.use.occurrence))
        short, long = _seconds(quickest.length_ms or 0), _seconds(longest.length_ms or 0)
        if len(done) == 1:
            w = done[0]
            return say([w.use.ref], f"{w.name} #{w.use.occurrence} lived ", count(short, "second"), ".")
        refs = [w.use.ref for w in done]
        if short == long:
            return say(refs, "All ", count(len(done), "set"), " that finished lived ", count(short, "second"), ".")
        return say(
            refs,
            f"{quickest.name} #{quickest.use.occurrence} lived ",
            count(short, "second"),
            " and ",
            "" if longest.use.burn_id == quickest.use.burn_id else f"{longest.name} ",
            f"#{longest.use.occurrence} lived ",
            count(long),
            ".",
        )

    def opened(self) -> Sentence:
        refs = [w.use.ref for w in self.before]
        where = " in this pull" if self.cutoff is None else " before the wipe"
        n = len(self.before)
        times: Piece = " once" if n == 1 else [" ", count(n, "time")]
        if len({w.use.burn_id for w in self.before}) == 1:
            return say(refs, self.before[0].name, " opened", times, where, ".")
        return say(refs, count(n, "burn window"), " opened", where, ".")

    def detail(self) -> list[Sentence]:
        out: list[Sentence] = []
        out += self.no_length(self.before)
        kinds: dict[str, BurnFacts] = {}
        for w in self.before:
            kinds.setdefault(w.use.burn_id, w)
        for w in list(kinds.values())[:_STAKES_LINES]:
            refs = [x.use.ref for x in self.before if x.use.burn_id == w.use.burn_id]
            if w.use.stakes == "optimal":
                out.append(say(refs, w.name, " is optimal: a cooldown kept back is a question, not a mistake."))
            else:
                out.append(say(refs, w.name, " is critical: missing it wipes the raid."))
        return out

    # -- one window -------------------------------------------------------------

    def held(self, w: BurnFacts, name: str, spell_id: int, spell: str) -> BurnCooldown:
        who, what = self.who(name), cooldown(spell_id, spell)
        asked = w.use.stakes == "optimal"
        words = (
            say([w.use.ref], "Was there a reason to keep ", what, "? ", who, " had it ready for the whole window.")
            if asked
            else say([w.use.ref], who, " had ", what, " ready for the whole window and did not cast it.")
        )
        return BurnCooldown(
            player=name, player_id=self.ids.get(name), spell_id=spell_id, name=spell, question=asked, words=words
        )

    def cast_before(self, w: BurnFacts, s: SpentCooldown) -> BurnCooldown:
        asked = s.certainty != "exact"
        refs = [w.use.ref, s.cast_ref]
        gap = seconds_of(s.before_ms)
        words = (
            say(refs, "Was ", cooldown(s.spell_id, s.spell_name), " back? Cast ", gap, " before it opened.")
            if asked
            else say(refs, "Cast ", gap, " before it opened, and still on cooldown.")
        )
        return BurnCooldown(
            player=s.player,
            player_id=self.ids.get(s.player),
            spell_id=s.spell_id,
            name=s.spell_name,
            ref=s.cast_ref,
            t_ms=max(0, w.use.start_ms - s.before_ms),
            before_ms=s.before_ms,
            question=asked,
            words=words,
        )

    def one(self, w: BurnFacts) -> Sentence:
        name = f"{w.name} #{w.use.occurrence}"
        if w.length_ms is not None:
            return say([w.use.ref], name, " lived ", count(_seconds(w.length_ms), "second"), ".")
        if w.unfinished is not None:
            return self.no_length([w])[0]
        return say([w.use.ref], name, " ran from ", time(w.use.start_ms), " to ", time(w.use.end_ms), ".")

    def one_detail(self, w: BurnFacts) -> list[Sentence]:
        n = len(w.use.offensives_used)
        refs = [w.use.ref, *(u.cast_ref for u in w.use.offensives_used)]
        active = (
            say(refs, count(n, "offensive cast"), f" {'was' if n == 1 else 'were'} active in it.")
            if n
            else say(refs, "No offensive cooldown the log is read for was active in it.")
        )
        out = [active]
        done = [x for x in self.before if x.use.burn_id == w.use.burn_id and x.length_ms is not None]
        lengths = sorted({_seconds(x.length_ms or 0) for x in done})
        if w.length_ms is None or len(lengths) < 2:
            return out
        own = _seconds(w.length_ms)
        if own in (lengths[0], lengths[-1]):
            which = "longest" if own == lengths[-1] else "quickest"
            out.append(
                say([x.use.ref for x in done], f"The {which} of the ", count(len(done), "set"), " that finished.")
            )
        return out

    def window(self, w: BurnFacts) -> BurnWindowAnswer:
        use = w.use
        return BurnWindowAnswer(
            ref=use.ref,
            burn_id=use.burn_id,
            name=w.name,
            occurrence=use.occurrence,
            stakes=use.stakes,
            start_ms=use.start_ms,
            end_ms=use.end_ms,
            after_wipe=w.after_wipe,
            ends_with_adds=w.ends_with_adds,
            length_ms=w.length_ms,
            unfinished=w.unfinished,
            used=[
                BurnCooldown(
                    player=u.player,
                    player_id=self.ids.get(u.player),
                    spell_id=u.spell_id,
                    name=u.spell_name,
                    ref=u.cast_ref,
                    t_ms=u.t_ms,
                )
                for u in use.offensives_used
            ],
            held=[self.held(w, h.player, h.spell_id, h.spell_name) for h in use.held],
            cast_before=[self.cast_before(w, s) for s in w.cast_before],
            answer=self.one(w),
            detail=self.one_detail(w),
        )


def pull_burns(r: PullRecords, found: tuple[BurnFacts, ...], *, enemy_damage_stored: bool) -> PullBurnWindows:
    """
    ``found`` in words.

    Args:
        r: The pull's records.
        found: ``burn_results.burn_results``.
        enemy_damage_stored: Whether the pull's events hold the damage its enemies took.
    """
    words = _Words(r, found)
    return PullBurnWindows(
        pull_key=r.pull.pull_key,
        outcome="kill" if r.pull.kill else "wipe",
        has_encounter_file=r.enc is not None,
        windows_known=bool(r.enc and r.enc.burn_windows),
        answer=words.answer(),
        detail=words.detail(),
        windows=[words.window(w) for w in found],
        damage_by_target="not_shown" if enemy_damage_stored else "not_stored",
    )


__all__ = ["BurnCooldown", "BurnWindowAnswer", "PullBurnWindows", "pull_burns"]
