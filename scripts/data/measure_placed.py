"""
scripts/data/measure_placed.py

Measure how well the replay finds placed spells (`encounter/scene/placed.py`) on the pulls in the event store: the
source of the figures under ``docs/encounter/replay-placed.md``. It calls no API and writes nothing.

    uv run python scripts/data/measure_placed.py          # every eighth pull and the longest, under a minute
    uv run python scripts/data/measure_placed.py --all

- ``fit``: per fitted spell, how many spots are drawn and how many are not known, the moves,
  the casts that stood beside another, and the farthest a good ring is from its caster.
- ``settled``: per spell, how many casts have one size and one time, from the caster's talents.
- ``made up``: rings put at a known place near each fitted one, on the same recorded tracks and with the buffs a ring
  there would log, then found again: how far off the answer is.
- ``time``: CPU and wall time of the section per pull. Polars gets one thread, so that CPU time says what a build costs
  whatever else the machine is doing.
"""

from __future__ import annotations

import argparse
import math
import os
import random
import statistics
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import replace
from typing import NamedTuple

os.environ.setdefault("POLARS_MAX_THREADS", "1")  # read when polars is first imported

import polars as pl  # noqa: E402

from khadbot import wiring  # noqa: E402
from khadbot.encounter.config_files import PlacedSpellEntry  # noqa: E402
from khadbot.encounter.models import Pull  # noqa: E402
from khadbot.encounter.scene.models import SceneSource  # noqa: E402
from khadbot.encounter.scene.placed import PINNED_YD, PlacedSpell, build_placed  # noqa: E402
from khadbot.encounter.store import EVENT_SCHEMA, EventStore  # noqa: E402

SAMPLE_EVERY = 8
TIMED_BUILDS = 8  # the clock behind CPU time ticks every 15.6 ms on Windows, so one build says little
RING_STEP_MS = 50
RING_OFF_YD = 8  # how far a made-up ring is put from the fitted one, at most


class Timing(NamedTuple):
    cpu_ms: float
    main_ms: float  # the part of it on the main thread; the rest is Polars'
    wall_ms: float
    seconds: int
    casts: int


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def pick(pulls: Sequence[Pull], every: int) -> list[Pull]:
    """Every ``every``-th pull, and the longest."""
    longest = max(pulls, key=lambda p: p.duration_ms)
    return [p for i, p in enumerate(pulls) if i % every == 0 or p is longest]


def sources(store: EventStore, every: int) -> Iterator[SceneSource]:
    pulls = [p for code in sorted(store.reports()) for p in store.pulls(code)]
    for pull in pick(pulls, every) if pulls else []:
        code, key = pull.report_code, pull.pull_key
        yield SceneSource.of(
            pull,
            store.events(key),
            store.positions(key),
            store.actors(code),
            store.abilities(code),
            None,
            store.truncated(key),
            builds=store.builds(key),
        )


# ---------------------------------------------------------------------------
# Measuring
# ---------------------------------------------------------------------------


def timed(src: SceneSource, builds: int = TIMED_BUILDS) -> tuple[list[PlacedSpell], Timing]:
    """The section, with its mean CPU times and its least wall time over ``builds`` of it."""
    out, _ = build_placed(src)
    walls = []
    cpu, main = time.process_time(), time.thread_time()
    for _ in range(builds):
        start = time.perf_counter()
        build_placed(src)
        walls.append((time.perf_counter() - start) * 1000)
    cpu_ms = (time.process_time() - cpu) * 1000 / builds
    main_ms = (time.thread_time() - main) * 1000 / builds
    return out, Timing(cpu_ms, main_ms, min(walls), src.pull.duration_ms // 1000, len(out))


def track_of(src: SceneSource, player: int, start: int, end: int, uimap_id: int) -> list[tuple[int, float, float]]:
    """(time, x, y) on WCL's axes in yards every ``RING_STEP_MS``, on a straight line between the player's samples."""
    rows = (
        src.positions.filter((pl.col("actor_id") == player) & (pl.col("map_id") == uimap_id))
        .filter(pl.col("t_ms").is_between(start - 2000, end + 2000))
        .sort("t_ms")
        .unique("t_ms", maintain_order=True)
        .select("t_ms", pl.col("x") / 100, pl.col("y") / 100)
        .rows()
    )
    out, k = [], 0
    for t in range(start, end + 1, RING_STEP_MS):
        while k + 1 < len(rows) and rows[k + 1][0] <= t:
            k += 1
        if k + 1 < len(rows) and rows[k][0] <= t:
            (ta, xa, ya), (tb, xb, yb) = rows[k], rows[k + 1]
            part = (t - ta) / (tb - ta)
            out.append((t, xa + (xb - xa) * part, ya + (yb - ya) * part))
    return out


def made_up(src: SceneSource, spell: PlacedSpell, entry: PlacedSpellEntry, rng: random.Random) -> tuple[float, float]:
    """
    Put a ring near where ``spell`` was found, log the buffs it would give and find it again. Returns the spread the
    answer states and how far off it is, both in yards; infinite when the ring isn't pinned down.
    """
    at = spell.spots[0].at
    angle, away = rng.uniform(0, 2 * math.pi), rng.uniform(0, RING_OFF_YD)
    centre = (-at.y + away * math.cos(angle), at.x + away * math.sin(angle))
    # A drawn spot has one size; a caster without a build can leave the time open, and then the base time does.
    radius, stands_s = spell.sizes_yd[0], spell.length_ms / 1000 if spell.length_ms else entry.stands_s or 0
    start, end = spell.t_ms, spell.t_ms + round(stands_s * 1000)
    rows: list[dict[str, object]] = [
        {"t_ms": start, "data_type": "Casts", "type": "cast", "source_id": spell.by, "ability_id": entry.spell_id}
    ]
    for player in src.pull.friendly_player_ids:
        buff = {"data_type": "Buffs", "source_id": spell.by, "target_id": player, "ability_id": entry.aura_ids[0]}
        since: int | None = None
        track = track_of(src, player, start, end, at.uimap_id)
        for t, x, y in track:
            inside = t < end and math.dist((x, y), centre) <= radius
            if inside and since is None:
                since = t
            elif since is not None and (not inside or t == track[-1][0]):
                # Logged after the step, as measured: a median of 60 ms on the way in and 40 on the way out.
                on, off = since + max(0, round(rng.gauss(60, 100))), t + round(rng.gauss(40, 120))
                since = None
                if off > on:
                    rows += [{**buff, "t_ms": on, "type": "applybuff"}, {**buff, "t_ms": off, "type": "removebuff"}]
    blank = dict.fromkeys(EVENT_SCHEMA)
    ordered = sorted(rows, key=lambda r: r["t_ms"])  # type: ignore[arg-type,return-value]
    events = pl.DataFrame([{**blank, "seq": i, **r} for i, r in enumerate(ordered)], schema=EVENT_SCHEMA)
    made = entry.model_copy(update={"radius_yd": radius, "stands_s": stands_s})
    lists = src.replay_utility.model_copy(update={"placed": [made]})
    reach = src.reach.model_copy(update={"spells": []})
    [found] = build_placed(replace(src, events=events, replay_utility=lists, reach=reach))[0]
    if not found.spots or found.spots[0].spread_yd is None:
        return math.inf, math.inf
    spot = found.spots[0]
    return spot.spread_yd, math.dist((-spot.at.y, spot.at.x), centre)


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------


def share(part: int, whole: int) -> str:
    return f"{part}/{whole} ({100 * part / whole:.0f}%)" if whole else "none"


def beside(spells: Sequence[PlacedSpell]) -> int:
    """How many of one spell's casts stood while another of the same pull did."""
    spans = [(x.event_ref.rsplit(":", 1)[0], x.t_ms, x.t_ms + (x.length_ms or 0)) for x in spells]
    return sum(
        any(o is not span and o[0] == span[0] and o[1] <= span[2] and span[1] <= o[2] for o in spans) for span in spans
    )


def print_fits(name: str, spells: Sequence[PlacedSpell], from_caster: Sequence[float]) -> None:
    rings = [s for x in spells for s in x.spots]
    print(f"\n{name}: {len(spells)} casts")
    print(f"  place: {dict(Counter(x.place for x in spells))}")
    print(f"  spots drawn: {len(rings)}, {dict(Counter(str(s.fit) for s in rings))}")
    print(f"  moved: {sum(len(x.spots) > 1 or x.place == 'part' for x in spells)}")
    print(f"  beside another: {beside(spells)}; nobody could be tied to: {sum(x.reached is None for x in spells)}")
    if from_caster:
        print(f"  farthest drawn spot from the caster: {max(from_caster):.1f} yd")


def print_settled(name: str, spells: Sequence[PlacedSpell], entry: PlacedSpellEntry) -> None:
    said = []
    if entry.radius_yd:
        said.append(f"size {dict(Counter(tuple(x.sizes_yd) for x in spells))}")
    if entry.stands_s:
        said.append(f"time {dict(Counter(x.length_ms for x in spells))}")
    print(f"  {name} ({entry.spell_id}): {len(spells)} casts; {'; '.join(said)}")


def print_errors(tries: Sequence[tuple[float, float]]) -> None:
    sure = sorted(off for spread, off in tries if spread <= PINNED_YD)
    if len(sure) > 1:
        p95 = statistics.quantiles(sure, n=20)[-1]
        print(
            f"  made-up rings with a spread of at most {PINNED_YD:.0f} yd: {len(sure)} of {len(tries)}, off by a "
            f"median {statistics.median(sure):.1f} and p95 {p95:.1f} yd"
        )


def print_times(times: Sequence[Timing]) -> None:
    print(f"\ntime over {len(times)} pulls")
    for title, each in (("CPU", [t.cpu_ms for t in times]), ("wall", [t.wall_ms for t in times])):
        print(f"  {title}: median {statistics.median(each):.0f} ms, worst {max(each):.0f} ms")
    for title, key in (
        ("most CPU", lambda t: t.cpu_ms),
        ("most wall", lambda t: t.wall_ms),
        ("longest", lambda t: t.seconds),
    ):
        print(f"  {title}:")
        for t in sorted(times, key=key, reverse=True)[:3]:
            print(
                f"    CPU {t.cpu_ms:5.1f}, {t.main_ms:.1f} on the main thread  wall {t.wall_ms:5.1f} ms   {t.seconds} s, {t.casts} spells"
            )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--all", action="store_true", help="every stored pull, not a sample")
    args = ap.parse_args()

    rng = random.Random(5)
    times: list[Timing] = []
    spells: dict[int, list[PlacedSpell]] = defaultdict(list)
    from_caster: dict[int, list[float]] = defaultdict(list)
    tries: dict[int, list[tuple[float, float]]] = defaultdict(list)
    fitted: dict[int, PlacedSpellEntry] = {}
    entries: Sequence[PlacedSpellEntry] = ()
    for src in sources(wiring.event_store(), 1 if args.all else SAMPLE_EVERY):
        out, timing = timed(src)
        times.append(timing)
        entries = src.replay_utility.placed
        fitted = {e.spell_id: e for e in entries if e.find == "fit"}
        for spell in out:
            spells[spell.ability_id].append(spell)
            if spell.ability_id not in fitted or not spell.spots:
                continue
            spot = spell.spots[0]
            tries[spell.ability_id].append(made_up(src, spell, fitted[spell.ability_id], rng))
            stood = track_of(src, spell.by, spell.t_ms, spell.t_ms, spot.at.uimap_id)
            if stood:
                from_caster[spell.ability_id].append(math.dist((-spot.at.y, spot.at.x), stood[0][1:]))
    if not times:
        print("The event store holds no pull.")
        return 1
    for spell_id, entry in fitted.items():
        if spells[spell_id]:
            print_fits(entry.name, spells[spell_id], from_caster[spell_id])
            print_errors(tries[spell_id])
    print("\nsettled")
    for entry in entries:
        if spells[entry.spell_id] and (entry.radius_yd or entry.stands_s):
            print_settled(entry.name, spells[entry.spell_id], entry)
    print_times(times)
    return 0


if __name__ == "__main__":
    sys.exit(main())
