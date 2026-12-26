"""
encounter/scene/merges.py

A debuff two players clear by meeting when their counts add up to a set total: each player's count, and each meeting,
right or wrong. A debuff is one when its ``replay`` item has a ``merge``, which holds the total and the counts a player
can start with; nothing here knows a mechanic by name or ID.

- **Right**: both lose the debuff in the same moment, before its time is up. The game accepts the exact total only.
- **Wrong**: only what the log says, a stack row on both with the sum they made. Never concluded from counts.
- **The count a player starts with** is not logged. It comes from the debuff's ticks, which grow with it. The tick's
  size already leaves out most defensives but not all of them, so a count is taken only when the player's largest tick
  is close to a whole multiple of the pull's unit. Anything else is unknown, never the nearest guess, until a logged
  total or a merge the game accepted settles it. ``known`` says which.
- The figures behind the constants below are in ``docs/encounter/replay-scene.md``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Literal

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.positions import Sample, distance_yd
from khadbot.encounter.annotate import is_hit, type_is
from khadbot.encounter.config_files import Mechanic, ReplayMerge
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource
from khadbot.encounter.scene.places import samples_at

MERGES_VERSION = 1  # part of the scene's ETag: raise it when the same rows give another answer

SAME_MOMENT_MS = 2  # the two rows of one meeting can be a millisecond apart
TICK_TOLERANCE = 0.08  # how far a tick may be from a whole multiple of the unit, as a share of it
EXPIRY_SLACK_MS = 500  # a debuff that ends this close to its full length ran out
DEATH_SLACK_MS = 100  # a removal this soon after a death is not the death's: the log has no row for that
PAIRING_MARGIN_YD = 2.0  # how much closer together the right pairing of several must be than the next one
PAIRING_MAX = 8  # more players than this in one moment are not paired

CountKnown = Literal["tick", "total", "merge", "only"]
HoldEnd = Literal["merged", "expired", "died", "cleared", "pull_ended"]

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class MergeTotal(BaseModel):
    """A wrong total a player was left with, as the log's stack row gives it."""

    t_ms: int = Field(description="ms from fight start")
    total: int


class MergeHold(BaseModel):
    """One player's debuff. The number to show on them is the latest of `totals` once there is one, else `count`."""

    event_ref: Ref = Field(description="Evidence ref of the debuff's application")
    player_id: int
    start_ms: int = Field(description="ms from fight start")
    end_ms: int = Field(description="ms from fight start: when it left them, they died or the pull ended")
    ended: HoldEnd = Field(
        description="`merged` with the exact total; `expired`; `died`; `cleared` (removed from them alone before its "
        "time); `pull_ended`"
    )
    count: int | None = Field(description="The count they started with, worked out; null when it can't be told")
    known: CountKnown | None = Field(
        description="What `count` rests on: `tick` (the debuff's damage on them); `total` (a logged wrong total less "
        "the other player's count); `merge` (the exact total less the other player's count, so it says nothing about "
        "whether merges add up); `only` (it can start with no other)"
    )
    totals: list[MergeTotal] = Field(
        description="The wrong totals they were left with, in order. Logged, never worked out. One can follow a death: a "
        "body keeps the debuff, and others can still meet it"
    )


class SceneMerge(BaseModel):
    """One meeting of two players with the debuff."""

    event_ref: Ref = Field(description="Evidence ref of the first player's row")
    t_ms: int = Field(description="ms from fight start")
    right: bool = Field(description="Whether they made the exact total, which cleared both")
    total: int = Field(description="What they made: the exact total, or the wrong one the log gives")
    players: list[int] = Field(
        description="Actor IDs of the two. One when the log has no row for the other; more than two when several pairs "
        "met in one moment and nothing tells who met whom"
    )
    counts: list[int | None] = Field(description="What each of `players` had just before; null when not known")


class SceneMergeSet(BaseModel):
    """One wave of a debuff players clear by merging to a total."""

    mechanic_id: str
    name: str
    ability_id: int = Field(description="The debuff")
    total: int = Field(description="The exact total two players must make")
    start_ms: int = Field(description="ms from fight start: the wave's first application")
    limit_ms: int = Field(description="How long the debuff lasts when it isn't cleared")
    holds: list[MergeHold] = Field(description="Each player's debuff, in log order")
    merges: list[SceneMerge] = Field(description="Every meeting, in log order")


# ---------------------------------------------------------------------------
# Holds
# ---------------------------------------------------------------------------


@dataclass
class _Hold:
    seq: int
    player: int
    start: int
    end: int = 0
    end_seq: int = 0
    ended: HoldEnd = "pull_ended"
    totals: list[tuple[int, int, int]] = field(default_factory=list)  # (t_ms, seq, total)
    ticks: list[tuple[int, int]] = field(default_factory=list)  # (t_ms, size)
    count: int | None = None
    known: CountKnown | None = None

    def before(self, seq: int) -> int | None:
        """What the player had just before the row ``seq``: their latest logged total, else their starting count."""
        return next((total for _, s, total in reversed(self.totals) if s < seq), self.count)

    def largest_ticks(self) -> Iterator[tuple[int | None, int]]:
        """The largest tick of each stretch with one number: ``(the logged total, or None at the start, its size)``."""
        starts: list[tuple[int, int | None]] = [(self.start, None), *((t, total) for t, _, total in self.totals)]
        for i, (since, total) in enumerate(starts):
            until = starts[i + 1][0] if i + 1 < len(starts) else self.end
            sizes = [size for t, size in self.ticks if since < t <= until]
            if sizes:
                yield total, max(sizes)


def _holds(src: SceneSource, aura: int, limit_ms: int) -> list[_Hold]:
    """
    Every player's hold of the debuff, in log order. The log has no removal for a player who dies with it: the hold ends
    at the death, whatever removal follows later. A body keeps the debuff, though, and a living player can still meet it,
    so a later stack row belongs to the hold the death ended. A repeated row adds nothing.
    """
    rows = (
        src.events.filter(
            pl.col("target_id").is_in(src.pull.friendly_player_ids)
            & (
                (type_is("applydebuff", "applydebuffstack", "removedebuff") & (pl.col("ability_id") == aura))
                | type_is("death")
            )
        )
        .sort("seq")
        .select("seq", "t_ms", pl.col("type").cast(pl.Utf8), "target_id", "stack")
    )
    out: list[_Hold] = []
    open_: dict[int, _Hold] = {}
    died: dict[int, tuple[int, int]] = {}  # of the open holds: (t_ms, seq) of the player's death
    bodies: dict[int, _Hold] = {}  # each player's last hold, when a death ended it

    def close(player: int, t: int, seq: int, ended: HoldEnd) -> None:
        hold = open_.pop(player)
        hold.end, hold.end_seq, hold.ended = t, seq, ended
        if ended == "died":
            bodies[player] = hold

    for seq, t, kind, player, stack in rows.iter_rows():
        if player in died and (kind != "removedebuff" or t - died[player][0] > DEATH_SLACK_MS):
            close(player, *died.pop(player), "died")
        if kind == "death":
            if player in open_:
                died[player] = (t, seq)
        elif kind == "removedebuff":
            if player in open_:
                died.pop(player, None)
                full = t - open_[player].start >= limit_ms - EXPIRY_SLACK_MS
                close(player, t, seq, "expired" if full else "cleared")
        else:
            hold = open_.get(player) or (bodies.get(player) if kind == "applydebuffstack" else None)
            if hold is None:
                hold = open_[player] = _Hold(seq=seq, player=player, start=t)
                out.append(hold)
                bodies.pop(player, None)
            if (
                kind == "applydebuffstack"
                and stack is not None
                and (t, stack) not in {(a, c) for a, _, c in hold.totals}
            ):
                hold.totals.append((t, seq, stack))
    for player in list(open_):
        if player in died:
            close(player, *died[player], "died")
        else:
            close(player, src.pull.duration_ms, 0, "pull_ended")
    return out


def _add_ticks(src: SceneSource, tick_id: int, holds: Sequence[_Hold]) -> None:
    rows = src.events.filter(
        is_hit()
        & (pl.col("ability_id") == tick_id)
        & pl.col("target_id").is_in(src.pull.friendly_player_ids)
        & (pl.col("unmitigated") > 0)
    ).sort("seq")
    ticks: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for player, t, size in rows.select("target_id", "t_ms", "unmitigated").iter_rows():
        ticks[player].append((t, size))
    for hold in holds:
        hold.ticks = [(t, size) for t, size in ticks.get(hold.player, ()) if hold.start < t <= hold.end]


# ---------------------------------------------------------------------------
# Counts from ticks
# ---------------------------------------------------------------------------


def _off(size: float, unit: float, count: int) -> float:
    return abs(size / unit / count - 1)


def _fit(size: int, unit: float, counts: Sequence[int]) -> int | None:
    """The one count whose multiple of the unit the tick is close to; None when none is, or more than one."""
    close = [c for c in counts if _off(size, unit, c) <= TICK_TOLERANCE]
    return close[0] if len(close) == 1 else None


def _counts_from_ticks(holds: Sequence[_Hold], starts: Sequence[int]) -> None:
    """
    Gives each hold the starting count its largest tick shows. The unit, the tick of a count of one, is the size that
    explains the most largest ticks of the pull, those after a logged total included. When several units explain as many
    and give a player different counts, that player has none.
    """
    seen = [(total, size, hold) for hold in holds for total, size in hold.largest_ticks()]
    units = {size / c for total, size, _ in seen for c in ([total] if total else starts)}
    if not units:
        return

    def explains(unit: float) -> tuple[int, float]:
        offs = [min(_off(size, unit, c) for c in ([total] if total else starts)) for total, size, _ in seen]
        close = [off for off in offs if off <= TICK_TOLERANCE]
        return len(close), -sum(close)

    scores = {unit: explains(unit) for unit in units}
    best = max(units, key=lambda u: (*scores[u], u))
    rivals = [u for u in units if scores[u][0] == scores[best][0]]
    for total, size, hold in seen:
        if total is not None:
            continue
        count = _fit(size, best, starts)
        if count is not None and {_fit(size, u, starts) for u in rivals} <= {count, None}:
            hold.count, hold.known = count, "tick"


# ---------------------------------------------------------------------------
# Meetings
# ---------------------------------------------------------------------------


@dataclass
class _Meeting:
    rows: list[tuple[_Hold, int]]  # each player's hold and the seq of their row
    t: int
    total: int
    right: bool

    def counts(self) -> list[int | None]:
        return [hold.before(seq) for hold, seq in self.rows]


_Rows = list[tuple[_Hold, int]]


def _moments(rows: Sequence[tuple[int, int, _Hold]]) -> Iterator[tuple[int, _Rows]]:
    """Rows ``(t_ms, seq, hold)`` in time order, those within ``SAME_MOMENT_MS`` of the first together."""
    group: list[tuple[int, int, _Hold]] = []
    for row in sorted(rows, key=lambda r: r[:2]):
        if group and row[0] - group[0][0] > SAME_MOMENT_MS:
            yield group[0][0], [(h, s) for _, s, h in group]
            group = []
        group.append(row)
    if group:
        yield group[0][0], [(h, s) for _, s, h in group]


def _pairings(rows: _Rows) -> Iterator[list[_Rows]]:
    """Every way to split the rows into pairs."""
    if not rows:
        yield []
        return
    first, *rest = rows
    for i, other in enumerate(rest):
        for pairs in _pairings(rest[:i] + rest[i + 1 :]):
            yield [[first, other], *pairs]


def _pairs(rows: _Rows, total: int, apart: Callable[[_Hold, _Hold], float | None]) -> list[_Rows]:
    """
    Who met whom among the players of one moment: the pairing that contradicts the fewest known counts, then the one
    whose pairs stand closest together. All of them as one when that doesn't settle it.
    """
    if len(rows) <= 2:
        return [rows]
    if len(rows) % 2 or len(rows) > PAIRING_MAX:
        return [rows]

    def against(pair: _Rows) -> bool:
        a, b = (hold.before(seq) for hold, seq in pair)
        return a is not None and b is not None and a + b != total

    ways = [(sum(against(p) for p in pairs), pairs) for pairs in _pairings(rows)]
    fewest = min(n for n, _ in ways)
    left = [pairs for n, pairs in ways if n == fewest]
    if len(left) == 1:
        return left[0]
    far: list[tuple[float, int]] = []
    for i, pairs in enumerate(left):
        yards = [apart(a, b) for (a, _), (b, _) in pairs]
        known = [y for y in yards if y is not None]
        if len(known) < len(yards):
            return [rows]
        far.append((sum(known), i))
    (closest, i), (following, _) = sorted(far)[:2]
    return left[i] if following - closest >= PAIRING_MARGIN_YD else [rows]


def _meetings(src: SceneSource, holds: Sequence[_Hold], total: int) -> list[_Meeting]:
    """
    Every right and wrong meeting, in time order, and ``merged`` on the holds the right ones ended. Wrong totals of one
    moment are one meeting per total.
    """
    found: list[tuple[int, _Rows, int, bool]] = []
    for t, rows in _moments([(h.end, h.end_seq, h) for h in holds if h.ended == "cleared"]):
        if len(rows) > 1:
            found.append((t, rows, total, True))
    by_total: dict[int, list[tuple[int, int, _Hold]]] = defaultdict(list)
    for hold in holds:
        for t, seq, made in hold.totals:
            if made != total:
                by_total[made].append((t, seq, hold))
    found += [(t, rows, made, False) for made, group in by_total.items() for t, rows in _moments(group)]

    crowded = [(t, rows) for t, rows, _, _ in found if len(rows) > 2]
    places: dict[tuple[int, int], Sample] = samples_at(src, {(h.player, t) for t, rows in crowded for h, _ in rows})
    out: list[_Meeting] = []
    for t, rows, made, right in found:

        def apart(a: _Hold, b: _Hold, t: int = t) -> float | None:
            mine, theirs = places.get((a.player, t)), places.get((b.player, t))
            return distance_yd(mine, theirs) if mine is not None and theirs is not None else None

        for pair in _pairs(rows, made, apart):
            out.append(_Meeting(rows=pair, t=t, total=made, right=right))
            if right:
                for hold, _ in pair:
                    hold.ended = "merged"
    return sorted(out, key=lambda m: m.rows[0][1])


# ---------------------------------------------------------------------------
# Counts from meetings
# ---------------------------------------------------------------------------


def _starting(meeting: _Meeting) -> list[bool]:
    """Which of the meeting's players still had their starting count."""
    return [not any(s < seq for _, s, _ in hold.totals) for hold, seq in meeting.rows]


def _settle(meetings: Sequence[_Meeting], starts: Sequence[int]) -> None:
    """
    Checks the counts from ticks against the meetings, and works out missing ones. A tick that contradicts a meeting of
    two starting counts leaves neither player a count. Logged totals settle first; an accepted merge settles last, and
    since it ends both debuffs, what it settles never reaches another meeting.
    """
    pairs = [m for m in meetings if len(m.rows) == 2]
    for m in pairs:
        (a, _), (b, _) = m.rows
        if all(_starting(m)) and a.count is not None and b.count is not None and a.count + b.count != m.total:
            a.count = b.count = a.known = b.known = None
    order: list[tuple[bool, CountKnown]] = [(False, "total"), (True, "merge")]
    for right, known in order:
        for m in pairs:
            if m.right is not right:
                continue
            fresh = _starting(m)
            for i in (0, 1):
                hold, other = m.rows[i][0], m.counts()[1 - i]
                if not fresh[i] or other is None:
                    continue
                left = m.total - other
                if left != hold.count and left in starts and (hold.count is None or not fresh[1 - i]):
                    hold.count, hold.known = left, known
            if all(fresh) and m.counts() == [None, None]:
                ways = [s for s in starts if m.total - s in starts]
                if len(ways) == 1:  # both had the same
                    for hold, _ in m.rows:
                        hold.count, hold.known = ways[0], known


# ---------------------------------------------------------------------------
# The section
# ---------------------------------------------------------------------------


def _waves(holds: Sequence[_Hold], gap_ms: int) -> list[list[_Hold]]:
    out: list[list[_Hold]] = []
    for hold in holds:
        if out and hold.start - out[-1][-1].start <= gap_ms:
            out[-1].append(hold)
        else:
            out.append([hold])
    return out


def _sets(src: SceneSource, mech: Mechanic, aura: int, merge: ReplayMerge, limit_ms: int) -> list[SceneMergeSet]:
    holds = _holds(src, aura, limit_ms)
    if len(merge.starts) == 1:
        for hold in holds:
            hold.count, hold.known = merge.starts[0], "only"
    elif merge.tick_id is not None:
        _add_ticks(src, merge.tick_id, holds)
        _counts_from_ticks(holds, merge.starts)
    meetings = _meetings(src, holds, merge.total)
    if len(merge.starts) > 1:
        _settle(meetings, merge.starts)

    def ref(seq: int) -> str:
        return make_ref(src.pull.pull_key, "event", seq)

    out: list[SceneMergeSet] = []
    for wave in _waves(holds, mech.cluster_window_ms):
        mine = {id(h) for h in wave}
        out.append(
            SceneMergeSet(
                mechanic_id=mech.id,
                name=mech.name,
                ability_id=aura,
                total=merge.total,
                start_ms=wave[0].start,
                limit_ms=limit_ms,
                holds=[
                    MergeHold(
                        event_ref=ref(h.seq),
                        player_id=h.player,
                        start_ms=h.start,
                        end_ms=h.end,
                        ended=h.ended,
                        count=h.count,
                        known=h.known,
                        totals=[MergeTotal(t_ms=t, total=made) for t, _, made in h.totals],
                    )
                    for h in wave
                ],
                merges=[
                    SceneMerge(
                        event_ref=ref(m.rows[0][1]),
                        t_ms=m.t,
                        right=m.right,
                        total=m.total,
                        players=[h.player for h, _ in m.rows],
                        counts=m.counts(),
                    )
                    for m in meetings
                    if id(m.rows[0][0]) in mine
                ],
            )
        )
    return out


def build_merges(src: SceneSource) -> tuple[list[SceneMergeSet], list[SceneGap]]:
    """The pull's waves of merge debuffs in log order, and the gap when rows they are read from were cut short."""
    found = [
        (mech, debuff.ability_id, debuff.merge, round(length * 1000))
        for mech in (src.enc.mechanics if src.enc is not None else [])
        if mech.replay is not None
        for debuff in mech.replay.debuffs
        if debuff.merge is not None and isinstance(length := debuff.length_s(mech.difficulties[0]), float)
    ]
    out = [s for mech, aura, merge, limit_ms in found for s in _sets(src, mech, aura, merge, limit_ms)]
    out.sort(key=lambda s: s.start_ms)
    cut = bool(found) and bool(src.truncated & {"Debuffs", "DamageTaken", "Deaths"})
    return out, [SceneGap(section="merges", reason="truncated", partial=bool(out))] if cut else []


__all__ = ["MERGES_VERSION", "MergeHold", "MergeTotal", "SceneMerge", "SceneMergeSet", "build_merges"]
