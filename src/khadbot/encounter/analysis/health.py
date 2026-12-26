"""
encounter/analysis/health.py

Player health from a pull's stored events: every reading, the lowest in each second or window, and the raid's average
per second. A reading is the health a damage or heal row shows for its target after the hit or heal, in percent. Who
was alive is ``availability.Lives``. The rules are in docs/encounter/analysis-rules.md ("Player health").
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import polars as pl

from khadbot.encounter.analysis.availability import Lives
from khadbot.encounter.annotate import Annotated, type_is

# Bump when these rules change what a caller gets for the same events; clients' cached copies then miss.
HEALTH_VERSION = 1

SECOND_MS = 1000

# ---------------------------------------------------------------------------
# Readings
# ---------------------------------------------------------------------------


def health_readings(a: Annotated) -> pl.DataFrame:
    """Every reading of the pull's players: ``actor_id``, ``t_ms``, ``seq`` and ``pct`` (one decimal), in log order."""
    return (
        a.frame.filter(
            type_is("damage", "heal")
            & pl.col("target_id").is_in(list(a.pull.friendly_player_ids))
            & pl.col("hp_pct").is_not_null()
        )
        .select(actor_id="target_id", t_ms="t_ms", seq="seq", pct=pl.col("hp_pct").cast(pl.Float64).round(1))
        .sort("t_ms", "seq")
    )


def health_at(a: Annotated, asked: Sequence[tuple[int | None, int]], within_ms: int) -> list[float | None]:
    """
    The health of each ``(actor_id, t_ms)`` asked, in order: the player's last reading before that moment, no more
    than ``within_ms`` before it; None without one that near, and for no actor. A reading at the moment itself is left
    out: asked of a cast, it is often the cast's own heal, or health it had already raised.
    """
    readings = health_readings(a)
    moments = pl.DataFrame(
        {"actor_id": [p for p, _ in asked], "t_ms": [t for _, t in asked]},
        schema={"actor_id": readings.schema["actor_id"], "t_ms": readings.schema["t_ms"]},
    ).with_row_index("n")
    found = moments.sort("t_ms").join_asof(
        readings.select("actor_id", "t_ms", "pct"),
        on="t_ms",
        by="actor_id",
        tolerance=within_ms,
        allow_exact_matches=False,
        check_sortedness=False,
    )
    return found.sort("n")["pct"].to_list()


def second_lows(readings: pl.DataFrame, players: Sequence[int], duration_ms: int) -> dict[int, list[float | None]]:
    """Each player's lowest reading in each second of the pull, from second 0; None for a second with no reading."""
    seconds = duration_ms // SECOND_MS + 1
    out: dict[int, list[float | None]] = {p: [None] * seconds for p in players}
    lows = readings.group_by("actor_id", pl.col("t_ms") // SECOND_MS).agg(pl.col("pct").min())
    for actor_id, second, low in lows.rows():
        if actor_id in out and 0 <= second < seconds:
            out[actor_id][second] = low
    return out


# ---------------------------------------------------------------------------
# The raid, per second
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RaidSecond:
    avg_pct: float | None  # the dead as 0; None when no player's health is known
    alive: int
    living_pct: float | None = None  # the same without the dead; None when no living player's health is known


def raid_seconds(lows: dict[int, list[float | None]], lives: Lives) -> list[RaidSecond]:
    """
    The raid in each second of ``lows`` (``second_lows``). A player is alive in a second when they are alive at its
    end. A dead player counts as 0 in the average. A living player with no reading in the second keeps their last one,
    however old, unless they died since; with none yet, they are left out of the averages (still counted alive).
    """
    seconds = max((len(v) for v in lows.values()), default=0)
    last: dict[int, float] = {}
    out = []
    for s in range(seconds):
        total, known, alive = 0.0, 0, 0
        for player, values in lows.items():
            if not lives.alive_at(player, (s + 1) * SECOND_MS):
                last.pop(player, None)
                known += 1
                continue
            alive += 1
            if (value := values[s]) is not None:
                last[player] = value
            if player in last:
                total += last[player]
                known += 1
        average = round(total / known, 1) if known else None
        out.append(RaidSecond(average, alive, round(total / len(last), 1) if last else None))
    return out


@dataclass(frozen=True)
class RaidFell:
    """The raid's average health in the second before a moment, and its lowest in the three from it."""

    before_pct: float
    before_ms: int
    low_pct: float
    low_ms: int


def raid_fell(seconds: Sequence[RaidSecond], t_ms: int) -> RaidFell | None:
    """The raid's average health around ``t_ms``, the dead counted as 0; None when either side isn't known."""
    s = t_ms // SECOND_MS
    before = seconds[s - 1].avg_pct if 0 < s <= len(seconds) else None
    after = [(x.avg_pct, i) for i, x in enumerate(seconds[s : s + 3], start=s) if x.avg_pct is not None]
    if before is None or not after:
        return None
    low, at = min(after)
    return RaidFell(before, (s - 1) * SECOND_MS, low, at * SECOND_MS)


# ---------------------------------------------------------------------------
# A window
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WindowLow:
    """
    One player's lowest health in a window. ``dead``: they died in it (0, at the death) or were dead throughout (0, no
    time). Otherwise the lowest reading in it, or with none there their last one before it, whose ``t_ms`` is earlier
    than the window; all None when neither exists.
    """

    actor_id: int
    pct: float | None
    t_ms: int | None
    seq: int | None  # the reading's row, or the death's
    dead: bool


def window_lows(a: Annotated, lives: Lives, t_from_ms: int, t_to_ms: int) -> list[WindowLow]:
    """Each player's lowest health in ``[t_from_ms, t_to_ms]``, lowest first, unknown last."""
    players = list(a.pull.friendly_player_ids)
    readings = health_readings(a).filter(pl.col("t_ms") <= t_to_ms)
    inside = readings.filter(pl.col("t_ms") >= t_from_ms).sort("pct", "t_ms", "seq")
    lowest = {r["actor_id"]: r for r in inside.unique("actor_id", keep="first", maintain_order=True).to_dicts()}
    before = readings.filter(pl.col("t_ms") < t_from_ms)
    earlier = {r["actor_id"]: r for r in before.unique("actor_id", keep="last", maintain_order=True).to_dicts()}
    death_rows: dict[int, tuple[int, int]] = {}  # player -> first death in the window
    for t, actor_id, seq in (
        a.frame.filter(type_is("death") & pl.col("t_ms").is_between(t_from_ms, t_to_ms))
        .sort("t_ms", "seq")
        .select("t_ms", "target_id", "seq")
        .rows()
    ):
        death_rows.setdefault(actor_id, (t, seq))

    out = []
    for p in players:
        if p in death_rows:
            t, seq = death_rows[p]
            out.append(WindowLow(p, 0.0, t, seq, True))
            continue
        alive = lives.alive_at(p, t_from_ms)
        if not alive and not lives.alive_at(p, t_to_ms + 1):
            out.append(WindowLow(p, 0.0, None, None, True))
            continue
        row = lowest.get(p)
        if row is None and alive and (row := earlier.get(p)) is not None:
            if any(row["t_ms"] <= d < t_from_ms for d in lives.deaths_of(p)):
                row = None  # from before a death: says nothing about this life
        if row is None:
            out.append(WindowLow(p, None, None, None, False))
        else:
            out.append(WindowLow(p, row["pct"], row["t_ms"], row["seq"], False))
    return sorted(out, key=lambda w: (w.pct is None, w.pct or 0.0, w.t_ms or 0, w.actor_id))
