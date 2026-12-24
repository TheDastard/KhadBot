"""
encounter/analysis/damage_taken.py

What a pull's raid cooldowns met: for each cast, the damage window or other big hit it was up for or
came after, if any, and for each window, what was up, what came just after and what else the log shows. Words are
``damage_text``'s. Everything is worked out from the pull's records and its damage per second when asked; nothing is
stored, and whether a window is covered stays what the records say (``cooldowns.window_coverage``).

The rules and what they can't tell are in docs/encounter/damage-taken.md.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from khadbot.encounter.analysis.cause_limits import DEFAULT_THROUGHPUT_LIMITS, ThroughputLimits
from khadbot.encounter.analysis.cooldowns import cast_spans
from khadbot.encounter.analysis.health import SECOND_MS
from khadbot.encounter.analysis.pull_facts import Death, PullFacts, Window
from khadbot.encounter.config_files import CooldownRegistry
from khadbot.encounter.models import CooldownUse, SpentCooldown, WindowCoverage

if TYPE_CHECKING:
    from khadbot.encounter.digest import PullRecords

# In the order a cast that fits several is told by.
RelationKind = Literal["up", "during", "after", "big_hit", "before", "between"]
WindowState = Literal["covered", "after", "uncovered"]

# A death this long after a window's last hit, by its damage, is still that window's: the log orders them freely.
_KILLED_MS = 1_000

# Raid cooldowns whose buff can also come from a random proc: a player has it with no cast in the log, and it is up like
# any other. A person has to name one; nothing in the game data the registries come from says it. Ascendance (Restoration).
KNOWN_PROCS = frozenset({114052})

# ---------------------------------------------------------------------------
# The facts
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RaidCast:
    """One cast of a raid-wide defensive cooldown."""

    ref: str
    spell_id: int
    name: str
    caster_id: int | None
    caster: str
    t_ms: int
    end_ms: int | None  # when its effect ended; None when it leaves none, or neither the log nor the registry says

    @property
    def last_ms(self) -> int:
        return self.t_ms if self.end_ms is None else max(self.t_ms, self.end_ms)


@dataclass(frozen=True)
class BigHit:
    """The most damage the raid took over ``ThroughputLimits.span_s`` seconds, away from every known window."""

    from_ms: int
    to_ms: int
    damage: int
    share: float  # of the raid's full health

    @property
    def t_ms(self) -> int:
        """The middle second, where the timeline's rolling line peaks."""
        return (self.from_ms + self.to_ms - SECOND_MS) // 2 // SECOND_MS * SECOND_MS


@dataclass(frozen=True)
class Relation:
    """How one cast stood to one moment."""

    kind: RelationKind
    window: WindowCoverage | None = None
    hit: BigHit | None = None
    # `during` and `after`: how long after the window's first hit it was cast. `before`: how long before that hit its
    # effect ended, or it was cast when ``from_cast``.
    gap_ms: int = 0
    from_cast: bool = False


@dataclass(frozen=True)
class CastFacts:
    cast: RaidCast
    after_wipe: bool
    relations: tuple[Relation, ...]  # every one that holds, in ``RelationKind``'s order; `between` stands alone
    shared_with: tuple[str, ...]  # others whose cast of the same spell falls in this one's effect: the log joins them

    @property
    def kind(self) -> RelationKind:
        return self.relations[0].kind


@dataclass(frozen=True)
class WindowFacts:
    """One damage window. The casts are those that stood to it as the field says, in time order."""

    w: WindowCoverage
    name: str
    after_wipe: bool
    state: WindowState
    up: tuple[RaidCast, ...]
    uncast: tuple[int, ...]  # spells whose buff the records count as up, with no cast of theirs in the log
    came_after: tuple[tuple[RaidCast, int], ...]
    ended_before: tuple[tuple[RaidCast, Relation], ...]
    ready: Mapping[int, tuple[str, ...]]  # raid cooldowns certainly ready and not cast for it, with who had them
    spent: tuple[SpentCooldown, ...]  # and those cast too recently, certainly (`exact`) or probably (`prompt`)
    killed: tuple[Death, ...]
    damage: int  # the most over ``span_s`` seconds around it, whatever dealt it
    from_ms: int  # when those seconds begin
    share: float | None  # of the raid's full health; None when that is unknown

    @property
    def only_uncast(self) -> bool:
        """The records count it as covered, and it wouldn't be by the casts the log shows."""
        return self.w.covered and len({c.spell_id for c in self.up}) < self.w.expected_defensive_cooldowns


@dataclass(frozen=True)
class DamageFacts:
    """One pull's damage taken and what its raid cooldowns met."""

    windows: tuple[WindowFacts, ...]
    casts: tuple[CastFacts, ...]
    big_hits: tuple[BigHit, ...]
    peak: BigHit | None  # the heaviest stretch before the wipe, known window or not; share 0 with no health known
    raid_health: int | None  # every player's full health together; None when no hit shows it
    spells: Mapping[int, str] = field(default_factory=dict)  # the raid cooldowns' names


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


def raid_spells(defensive: CooldownRegistry) -> dict[int, str]:
    """The registry's raid-wide defensive cooldowns, by spell ID."""
    return {c.spell_id: c.name for c in defensive.cooldowns if c.target == "raid"}


def raid_cast(use: CooldownUse, caster_id: int | None, end_ms: int | None) -> RaidCast:
    return RaidCast(use.ref, use.spell_id, use.spell_name, caster_id, use.caster, use.t_ms, end_ms)


def raid_casts(r: PullRecords, defensive: CooldownRegistry) -> list[RaidCast]:
    """Every cast of a raid-wide defensive in the pull, with when its effect ended (``cast_spans``)."""
    raid = raid_spells(defensive)
    spans = cast_spans(r.annotated, [defensive], r.actors)
    return [
        raid_cast(c, spans[c.ref].caster_id, spans[c.ref].end_ms)
        for c in r.cooldowns
        if c.category == "defensive" and c.spell_id in raid and c.ref in spans
    ]


# ---------------------------------------------------------------------------
# Big hits
# ---------------------------------------------------------------------------


def _stretches(damage: Sequence[int], raid_health: int | None, until_ms: int, span_s: int) -> list[BigHit]:
    """The damage of every ``span_s`` seconds that end by ``until_ms``, by their last second."""
    out, total = [], 0
    for i, value in enumerate(damage):
        if i * SECOND_MS > until_ms:
            break
        total += value - (damage[i - span_s] if i >= span_s else 0)
        first = max(0, i - span_s + 1)
        share = total / raid_health if raid_health else 0.0
        out.append(BigHit(first * SECOND_MS, (i + 1) * SECOND_MS, total, share))
    return out


def _big_hits(
    stretches: Sequence[BigHit], windows: Sequence[WindowCoverage], limits: ThroughputLimits
) -> tuple[BigHit, ...]:
    """
    Peaks of at least ``big_share``, ``apart_s`` apart, highest first. What a known window overlaps is out before they
    are spaced, so a window's own peak never hides a hit beside it.
    """
    kept: list[BigHit] = []
    clear = [s for s in stretches if not any(w.t_ms < s.to_ms and w.end_ms >= s.from_ms for w in windows)]
    for s in sorted(clear, key=lambda s: (-s.damage, s.to_ms)):
        if s.share < limits.big_share:
            break
        if all(abs(s.to_ms - k.to_ms) >= limits.apart_s * SECOND_MS for k in kept):
            kept.append(s)
    return tuple(sorted(kept, key=lambda k: k.from_ms))


# ---------------------------------------------------------------------------
# Casts against windows
# ---------------------------------------------------------------------------


def _to_window(c: RaidCast, w: WindowCoverage, limits: ThroughputLimits) -> Relation | None:
    if c.t_ms > w.t_ms:
        gap = c.t_ms - w.t_ms
        if c.t_ms <= w.end_ms:
            return Relation("during", w, gap_ms=gap)
        return Relation("after", w, gap_ms=gap) if gap <= limits.after_ms else None
    if c.last_ms >= w.t_ms:
        if c.spell_id in w.defensive_cooldowns_active:
            return Relation("up", w)
        # Its usual length reaches the window, but no player had its buff then: only the cast is known.
        return Relation("before", w, gap_ms=w.t_ms - c.t_ms, from_cast=True)
    gap = w.t_ms - c.last_ms
    return Relation("before", w, gap_ms=gap, from_cast=c.end_ms is None) if gap <= limits.before_ms else None


_ORDER: dict[RelationKind, int] = {"up": 0, "during": 1, "after": 2, "big_hit": 3, "before": 4, "between": 5}


def _relations(
    c: RaidCast, windows: Sequence[WindowCoverage], hits: Sequence[BigHit], limits: ThroughputLimits
) -> tuple[Relation, ...]:
    found = [x for w in windows if (x := _to_window(c, w, limits)) is not None]
    found += [Relation("big_hit", hit=h) for h in hits if c.t_ms < h.to_ms + limits.after_ms and c.last_ms >= h.from_ms]
    return tuple(sorted(found, key=lambda x: _ORDER[x.kind])) or (Relation("between"),)


def _window_facts(
    w: WindowCoverage,
    name: str,
    after_wipe: bool,
    casts: Sequence[CastFacts],
    raid: Mapping[int, str],
    killed: tuple[Death, ...],
    stretches: Sequence[BigHit],
    raid_health: int | None,
) -> WindowFacts:
    to = [(c.cast, x) for c in casts for x in c.relations if x.window is w]
    up = tuple(c for c, x in to if x.kind == "up")
    came = tuple((c, x.gap_ms) for c, x in to if x.kind in ("during", "after"))
    before = tuple((c, x) for c, x in to if x.kind == "before")
    answered = {(c.caster, c.spell_id) for c, _ in to}
    uncast = tuple(s for s in w.defensive_cooldowns_active if s not in {c.spell_id for c in up})
    # With its proc up, holding the cast is a choice the log shows a reason for.
    ready: dict[int, list[str]] = defaultdict(list)
    for item in w.ready_unused:
        if item.spell_id in raid and item.spell_id not in uncast and (item.player, item.spell_id) not in answered:
            ready[item.spell_id].append(item.player)
    around = [s for s in stretches if s.to_ms > w.t_ms and s.from_ms <= w.end_ms]
    most = max(around, key=lambda s: (s.damage, -s.from_ms), default=BigHit(w.t_ms, w.t_ms, 0, 0.0))
    return WindowFacts(
        w=w,
        name=name,
        after_wipe=after_wipe,
        state="covered" if w.covered else "after" if came else "uncovered",
        up=up,
        uncast=uncast,
        came_after=came,
        ended_before=before,
        ready={s: tuple(ready[s]) for s in sorted(ready, key=lambda s: raid[s])},
        spent=tuple(
            s
            for s in sorted(w.spent_before, key=lambda s: -s.before_ms)
            if s.spell_id in raid and (s.player, s.spell_id) not in answered
        ),
        killed=killed,
        damage=most.damage,
        from_ms=most.from_ms,
        share=most.share if raid_health else None,
    )


def _killed(facts: PullFacts, windows: Sequence[WindowCoverage]) -> dict[str, tuple[Death, ...]]:
    """The deaths each window's own damage dealt the killing blow of, by the window's ref."""
    sources: dict[str, Window] = {w.ref: w for w in facts.windows}
    out: dict[str, list[Death]] = defaultdict(list)
    for d in facts.deaths:
        by = [
            w
            for w in windows
            if d.killer is not None and w.ref in sources and sources[w.ref].source == d.killer
            if w.t_ms <= d.t_ms <= w.end_ms + _KILLED_MS
        ]
        if by:
            out[by[-1].ref].append(d)
    return {ref: tuple(ds) for ref, ds in out.items()}


def damage_facts(
    r: PullRecords,
    facts: PullFacts,
    casts: Sequence[RaidCast],
    damage_per_s: Sequence[int],
    full_health: Mapping[int, float],
    raid: Mapping[int, str],
    *,
    limits: ThroughputLimits = DEFAULT_THROUGHPUT_LIMITS,
) -> DamageFacts:
    """
    What the pull's raid cooldowns met.

    A window or cast after the pull's death cutoff is told apart (``after_wipe``) and stands only to others after it.

    Args:
        r: The pull's records.
        facts: What the wipe rule reads, for who a window killed.
        casts: ``raid_casts``.
        damage_per_s: ``per_second``'s damage taken.
        full_health: ``Gathered.full_health``.
        raid: ``raid_spells``.
        limits: What counts as big, just after and just before.
    """
    cutoff = r.digest.cutoff_ms
    until = r.pull.duration_ms if cutoff is None else cutoff
    windows = sorted(r.windows, key=lambda w: (w.t_ms, w.window_id, w.occurrence))
    names = {w.id: w.name for w in r.enc.damage_windows} if r.enc else {}
    health = round(sum(full_health.values())) or None
    stretches = _stretches(damage_per_s, health, r.pull.duration_ms, limits.span_s)
    before_wipe = [s for s in stretches if s.to_ms - SECOND_MS <= until]
    hits = _big_hits(before_wipe, windows, limits) if health else ()

    found = []
    for c in sorted(casts, key=lambda c: (c.t_ms, c.ref)):
        late = c.t_ms > until
        near = [w for w in windows if (w.t_ms > until) == late]
        shared = {
            o.caster: None
            for o in casts
            if o.spell_id == c.spell_id and o.caster != c.caster and o.t_ms <= c.last_ms and c.t_ms <= o.last_ms
        }
        found.append(CastFacts(c, late, _relations(c, near, () if late else hits, limits), tuple(shared)))
    killed = _killed(facts, windows)
    return DamageFacts(
        windows=tuple(
            _window_facts(
                w,
                names.get(w.window_id, w.window_id),
                w.t_ms > until,
                found,
                raid,
                killed.get(w.ref, ()),
                stretches,
                health,
            )
            for w in windows
        ),
        casts=tuple(found),
        big_hits=hits,
        peak=max(before_wipe, key=lambda s: (s.damage, -s.from_ms), default=None),
        raid_health=health,
        spells=raid,
    )


__all__ = [
    "KNOWN_PROCS",
    "BigHit",
    "CastFacts",
    "DamageFacts",
    "RaidCast",
    "Relation",
    "RelationKind",
    "WindowFacts",
    "WindowState",
    "damage_facts",
    "raid_cast",
    "raid_casts",
    "raid_spells",
]
