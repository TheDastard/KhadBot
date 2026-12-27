"""
encounter/analysis/story_text.py

The models of a pull's story (``pull_story``), and the small helpers that write its sentences.

A sentence is a list of parts and the refs of the records it rests on, never a bare string: every name, time and number
in it is a part of its own with its ID or time, so a page can link it, and a test can check it against the records.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from khadbot.encounter.analysis.health import RaidSecond, raid_fell
from khadbot.encounter.analysis.pull_facts import Source, Window
from khadbot.encounter.config_files import EncounterFile
from khadbot.encounter.models import Ref

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

PartKind = Literal[
    "text", "time", "player", "mechanic", "ability", "window", "cooldown", "phase", "count", "health", "alive", "damage"
]


class StoryPart(BaseModel):
    """A piece of a sentence. The sentence is its parts' ``text`` joined as they are."""

    text: str
    kind: PartKind = "text"
    id: str | None = Field(
        default=None,
        description="What the part names: a mechanic, window or phase ID, a player's actor ID, or a spell or ability "
        "ID. Null for a time or a number",
    )
    t_ms: int | None = Field(
        default=None,
        description="ms from fight start. On a `time` part, that time. On a `health` part, the start of the second it "
        "was read in: the figure is the health route's `avg_pct`, or the living players' own average where the "
        "sentence says so. On an `alive` part, when they were counted. On a `damage` part, the start of the seconds it was "
        "taken in, from the timeline's `damage_taken_per_s`",
    )
    value: float | None = Field(
        default=None,
        description="The number a `count`, `health`, `alive` or `damage` part shows; on a `window` part that names one "
        "hit, which occurrence it is",
    )


class Sentence(BaseModel):
    parts: list[StoryPart] = Field(min_length=1)
    refs: list[Ref] = Field(description="Evidence refs of the records the sentence rests on")

    @model_validator(mode="after")
    def _grounded(self) -> Sentence:
        if not self.refs and not any(p.kind in ("health", "alive", "damage") for p in self.parts):
            raise ValueError(f"a story sentence rests on no record: {self.text!r}")
        return self

    @property
    def text(self) -> str:
        return "".join(p.text for p in self.parts)


class StorySubject(BaseModel):
    """What a step is about."""

    kind: Literal["mechanic", "ability", "window", "deaths", "moment"]
    id: str | None = Field(default=None, description="The mechanic, window or ability ID; null for deaths or a moment")


class StoryStep(BaseModel):
    """One step of how the pull was lost, or one of a kill's closest calls."""

    t_ms: int = Field(description="When, ms from fight start")
    group: Literal["before", "cause", "followed", "end", "closest"] = Field(
        description="`before` led up to the cause, `cause` is it, `followed` is what else hurt those players or "
        "went wrong once it had begun, `end` is the deaths that lost the pull; `closest` is a kill's close call"
    )
    subject: StorySubject
    sentences: list[Sentence] = Field(min_length=1)


class StoryChange(BaseModel):
    """One thing to do differently."""

    text: str = Field(description="What to do, as an instruction")
    authored: bool = Field(description="Written for this mechanic in its encounter file, not filled in from its rule")
    mechanic_id: str | None = None
    window_id: str | None = None
    why: Sentence
    check: Sentence | None = Field(
        default=None,
        description="A question the log can't answer, such as whether a cooldown was back; never a finding",
    )


class PullStory(BaseModel):
    """What ended a pull, in a few sentences, each with the records behind it."""

    pull_key: str
    outcome: Literal["wipe", "kill"]
    basis: Literal["cause", "facts", "short", "kill"] = Field(
        description="`cause`: a wipe whose cause is named. `facts`: a wipe with no clear cause, so what happened. "
        "`short`: a pull over before it began. `kill`: a kill and its closest calls"
    )
    cause: str | None = Field(default=None, description="The kind of cause; null when none is named")
    sure: bool = Field(default=False, description="The cause is stated, not `Probably`")
    sources: list[StorySubject] = Field(
        default_factory=list, description="The mechanics, windows or abilities named as the cause, main one first"
    )
    short: str = Field(description="The cause in a few words, for a list of pulls")
    verdict: Sentence
    detail: list[Sentence] = Field(default_factory=list)
    steps: list[StoryStep] = Field(default_factory=list)
    after: list[Sentence] = Field(default_factory=list, description="What came after the deaths that lost the pull")
    changes: list[StoryChange] = Field(default_factory=list, description="What to do differently, most useful first")


# ---------------------------------------------------------------------------
# Clocks
# ---------------------------------------------------------------------------


def clock(ms: int) -> str:
    """m:ss, down to the second, as the web's ``formatClock``."""
    minutes, seconds = divmod(max(0, ms) // 1000, 60)
    return f"{minutes}:{seconds:02d}"


def clock_tenths(ms: int) -> str:
    """m:ss.s, down to the tenth, as the web's ``formatClockTenths``: ``clock`` is this cut short."""
    tenths = max(0, ms) // 100
    minutes, rest = divmod(tenths, 600)
    return f"{minutes}:{rest // 10:02d}.{rest % 10}"


# ---------------------------------------------------------------------------
# Parts
# ---------------------------------------------------------------------------

Piece = str | StoryPart | Sequence["str | StoryPart"]


def time(ms: int) -> StoryPart:
    return StoryPart(text=clock_tenths(ms), kind="time", t_ms=ms)


def second(ms: int) -> StoryPart:
    """The time of a health reading, which is known to the second."""
    return StoryPart(text=clock(ms), kind="time", t_ms=ms // 1000 * 1000)


def count(n: int, noun: str = "", plural: str | None = None) -> StoryPart:
    """``3 players``; without a noun, the number alone."""
    words = f" {noun}" if noun and n == 1 else f" {plural or noun + 's'}" if noun else ""
    return StoryPart(text=f"{n}{words}", kind="count", value=n)


def seconds_of(ms: int) -> StoryPart:
    """A length of time, to a tenth of a second."""
    return StoryPart(text=f"{ms / 1000:.1f} s", kind="count", value=ms)


def health(pct: float, second_ms: int) -> StoryPart:
    return StoryPart(text=f"{pct:.0f}%", kind="health", t_ms=second_ms, value=pct)


def alive(n: int, t_ms: int) -> StoryPart:
    return StoryPart(text=str(n), kind="alive", t_ms=t_ms, value=n)


def amount(value: float) -> str:
    """An amount of damage in short: ``4.1M``, ``950K``, ``720``."""
    if value >= 999_500:
        return f"{value / 1e6:.1f}M"
    return f"{value / 1e3:.0f}K" if value >= 1_000 else f"{value:.0f}"


def damage(value: float, from_ms: int, unit: str = "") -> StoryPart:
    """Damage the raid took from ``from_ms`` on, ``unit`` after the number."""
    return StoryPart(text=amount(value) + unit, kind="damage", t_ms=from_ms, value=value)


def player(actor_id: int, name: str) -> StoryPart:
    return StoryPart(text=name, kind="player", id=str(actor_id))


def cooldown(spell_id: int, name: str) -> StoryPart:
    return StoryPart(text=name, kind="cooldown", id=str(spell_id))


def subject_of(source: Source) -> StorySubject:
    if source.mechanic_id is not None:
        return StorySubject(kind="mechanic", id=source.mechanic_id)
    if source.window_id is not None:
        return StorySubject(kind="window", id=source.window_id)
    return StorySubject(kind="ability", id=str(source.ability_ids[0]) if source.ability_ids else None)


def source_part(source: Source) -> StoryPart:
    s = subject_of(source)
    kind: PartKind = "mechanic" if s.kind == "mechanic" else "window" if s.kind == "window" else "ability"
    return StoryPart(text=source.name, kind=kind, id=s.id)


def window_part(w: Window, source: Source, enc: EncounterFile | None) -> StoryPart:
    """``Imbibe #5``: a damage window's occurrence, by the encounter file's name for it."""
    name = next((x.name for x in (enc.damage_windows if enc else ()) if x.id == w.window_id), source.name)
    return StoryPart(text=f"{name} #{w.occurrence}", kind="window", id=w.window_id, value=w.occurrence)


def health_fell(seconds: Sequence[RaidSecond], t_ms: int, least_pct: float) -> Sentence | None:
    """How far the raid's average health fell in the three seconds from ``t_ms``; None when by less than ``least_pct``."""
    fell = raid_fell(seconds, t_ms)
    if fell is None or fell.before_pct - fell.low_pct < least_pct:
        return None
    return say(
        [],
        *("Average health fell from ", health(fell.before_pct, fell.before_ms), " (", second(fell.before_ms)),
        *(") to ", health(fell.low_pct, fell.low_ms), " (", second(fell.low_ms), ")."),
    )


def listed(pieces: Sequence[str | StoryPart], most: int | None = None) -> list[str | StoryPart]:
    """``A, B and C``; past ``most``, ``A, B and 4 more``."""
    if most is not None and len(pieces) > most:
        pieces = [*pieces[:most], count(len(pieces) - most, "more", "more")]
    out: list[str | StoryPart] = []
    for i, p in enumerate(pieces):
        if i:
            out.append(" and " if i == len(pieces) - 1 else ", ")
        out.append(p)
    return out


def say(refs: Iterable[Ref], *pieces: Piece) -> Sentence:
    """A sentence of text and parts; neighbouring text is joined, and refs keep their order without repeats."""
    parts: list[StoryPart] = []
    for piece in pieces:
        for p in [piece] if isinstance(piece, (str, StoryPart)) else piece:
            if isinstance(p, StoryPart):
                parts.append(p)
            elif parts and parts[-1].kind == "text":
                parts[-1] = StoryPart(text=parts[-1].text + p)
            elif p:
                parts.append(StoryPart(text=p))
    return Sentence(parts=parts, refs=list(dict.fromkeys(refs)))


__all__ = ["PullStory", "Sentence", "StoryChange", "StoryPart", "StoryStep", "StorySubject", "clock", "clock_tenths"]
