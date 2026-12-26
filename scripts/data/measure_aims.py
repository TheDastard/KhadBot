"""
scripts/data/measure_aims.py

Check the replay's frontal aims (`encounter/scene/aims.py`) against who each frontal hit, on the pulls in the event
store: the source of the figures in ``docs/encounter/midnight-season-2.md``. It calls no API and writes nothing. A pull stored
before facings were kept has them worked out in memory from its raw pages, when it still has any.

    uv run python scripts/data/measure_aims.py          # every fourth pull and the longest, under a minute
    uv run python scripts/data/measure_aims.py --all
    uv run python scripts/data/measure_aims.py --frontal 900401=melee_target@60x35 --frontal 900501=900502@45x15

It measures the frontals whose encounter file gives an ``aim`` and a ``cone``. ``--frontal`` tries others instead, each
by its cast ID: ``facing``, ``cast_target``, ``melee_target`` or the ID of the debuff that marks its target, then the
cone's angle and range. Per frontal it prints:

- ``aimed``: how many of its finished casts have a direction, and the share of their hits inside the cone. Hits on
  players other than the one it was aimed at are the real test, so they are counted apart.
- ``preview``: how far the line to the player it follows is from the settled direction, at the cast's start, halfway and
  half a second before the finish, from where the caster stood at the finish (few move while they cast). For a
  ``facing`` frontal, which sends no preview, it is the line to the caster's melee target, and below it the caster's
  last logged facing.
- ``turns``: whether it locks when the cast starts or follows its target, by difficulty. Only the casts tell whose target
  had moved out of the cone by the finish, and only the other players do: how many of those hit lie inside the cone
  turned to the target's place at the start and at the finish, and how many inside it were not hit. For a ``facing``
  frontal the target is the player its finish names. Under ten such casts leave ``turns`` null. All of it is worked out
  as for a frontal that follows, whatever the encounter file says.
- ``time``: what the section costs per pull.
"""

from __future__ import annotations

import argparse
import math
import statistics
import sys
import time
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace

import polars as pl

from khadbot import wiring
from khadbot.encounter.analysis.positions import FacingIndex, to_world
from khadbot.encounter.analysis.units import first_instance
from khadbot.encounter.annotate import is_hit
from khadbot.encounter.config_files import (
    WCL_DIFFICULTY,
    ReplayAim,
    ReplayAimMark,
    ReplayCone,
    ReplayView,
    ReplayViewFrontal,
    load_replay_view,
)
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.ingest.normalize import normalize_facing
from khadbot.encounter.models import Pull
from khadbot.encounter.scene.aims import SceneAim, build_aims
from khadbot.encounter.scene.casts import SceneCast, build_casts, enemy_casts
from khadbot.encounter.scene.models import SceneSource
from khadbot.encounter.store import EventStore

SAMPLE_EVERY = 4
HIT_MS = (-50, 150)  # a frontal's own hits; its debuff's ticks come later
TIMED_BUILDS = 3  # the least of them is the section's cost
CLOSE_YD = 2  # a player this near the caster, or the cone's end, may be in it or not
MOMENTS = ("start", "halfway", "0.5 s before")
_CLASSES: dict[str, ReplayAim] = {"facing": "facing", "cast_target": "cast_target", "melee_target": "melee_target"}


@dataclass
class Turning:
    """The other players on the casts that tell, by whether the cone is turned to the start's place or the finish's."""

    casts: int = 0
    hit: int = 0
    inside: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    unhit: dict[str, int] = field(default_factory=lambda: defaultdict(int))


@dataclass
class Tally:
    casts: int = 0
    aimed: int = 0
    hits: list[bool] = field(default_factory=list)  # on the player it was aimed at: inside the cone or not
    others: list[bool] = field(default_factory=list)
    preview: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))  # degrees off, by moment
    faced: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    turning: dict[str, Turning] = field(default_factory=lambda: defaultdict(Turning))  # by difficulty


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def frontal_of(text: str) -> tuple[int, ReplayViewFrontal]:
    """``<cast ID>=<class or debuff ID>@<angle>x<range>``."""
    try:
        ability, rest = text.split("=")
        by, shape = rest.split("@")
        angle, yards = shape.split("x")
        aim = _CLASSES[by] if by in _CLASSES else ReplayAimMark(marked_by=int(by))
        cone = ReplayCone(angle_deg=float(angle), range_yd=float(yards), source="the command line")
        name = f"Ability {ability}"
        return int(ability), ReplayViewFrontal(
            mechanic_id=name, name=name, aim=aim, turns=None, cone=cone, meant_for=None
        )
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"{text!r} isn't <cast ID>=<class or debuff ID>@<angle>x<range>") from e


def facing_of(store: EventStore, cache: RawPageCache, pull: Pull) -> pl.DataFrame | None:
    if store.facing_hash(pull.pull_key) is not None:
        return store.facing(pull.pull_key)
    manifest = cache.manifest(pull.report_code, pull.fight_id)
    pages = {s.key: cache.pages(pull.report_code, pull.fight_id, s) for s in manifest.fetch_specs()} if manifest else {}
    return normalize_facing(pages, store.actors(pull.report_code), pull.start_ms) if any(pages.values()) else None


def sources(store: EventStore, every: int, tried: dict[int, ReplayViewFrontal]) -> Iterator[SceneSource]:
    """The pulls that hold a cast of an aimed frontal, each with its facings only when one needs them."""
    cache = RawPageCache(wiring.blob_store())
    pulls = [p for code in sorted(store.reports()) for p in store.pulls(code)]
    longest = max(pulls, key=lambda p: p.duration_ms, default=None)
    for pull in [p for i, p in enumerate(pulls) if i % every == 0 or p is longest]:
        view = ReplayView(frontals=tried) if tried else load_replay_view(pull.encounter_id, pull.difficulty)
        frontals = {
            a: f.model_copy(update={"turns": None})
            for a, f in view.frontals.items()
            if f.aim is not None and f.cone is not None
        }
        if not frontals:
            continue
        code, key = pull.report_code, pull.pull_key
        events = store.events(key)
        cast = set(events.filter(pl.col("ability_id").is_in(list(frontals)))["ability_id"].unique())
        if not cast:
            continue
        needs_facing = any(frontals[a].aim == "facing" for a in cast)
        yield SceneSource.of(
            pull,
            events,
            store.positions(key),
            store.actors(code),
            store.abilities(code),
            None,
            store.truncated(key),
            replay=ReplayView(frontals={a: frontals[a] for a in cast}),
            facing=facing_of(store, cache, pull) if needs_facing else None,
        )


# ---------------------------------------------------------------------------
# Measuring
# ---------------------------------------------------------------------------


class Places:
    """Where units were in world yards, on a straight line between their samples."""

    def __init__(self, src: SceneSource, actors: set[int]) -> None:
        rows = src.positions.filter(pl.col("actor_id").is_in(list(actors))).sort("t_ms", maintain_order=True)
        self.tracks: dict[tuple[int, int], list[tuple[int, int, int]]] = defaultdict(list)
        for actor, instance, t, x, y in rows.select("actor_id", "instance", "t_ms", "x", "y").iter_rows():
            self.tracks[actor, first_instance(instance)].append((t, x, y))

    def heading(self, aim: SceneAim, player: int, t: int) -> float | None:
        """From the caster's place at the finish to the player's at ``t``; None when either has none."""
        line = self.line(aim, player, t)
        return line[0] if line is not None else None

    def line(self, aim: SceneAim, player: int, t: int) -> tuple[float, float] | None:
        """The heading ``heading`` gives, and how far away that is in yards."""
        a, b = self._at(aim.caster.actor_id, aim.caster.instance, aim.end_ms), self._at(player, None, t)
        if a is None or b is None or a == b:
            return None
        return math.atan2(b[1] - a[1], b[0] - a[0]), math.dist(a, b)

    def _at(self, actor: int, instance: int | None, t: int) -> tuple[float, float] | None:
        track = self.tracks.get((actor, first_instance(instance)), [])
        i = bisect_right(track, t, key=lambda s: s[0]) - 1
        if i < 0:
            return None
        (ta, xa, ya), (tb, xb, yb) = track[i], track[min(i + 1, len(track) - 1)]
        part = (t - ta) / (tb - ta) if tb > ta else 0.0
        return to_world(xa + (xb - xa) * part, ya + (yb - ya) * part)


def off(a: float, b: float) -> float:
    """Degrees between two headings."""
    return abs(math.degrees((a - b + math.pi) % (2 * math.pi) - math.pi))


def hits_of(src: SceneSource, aim: SceneAim) -> set[int]:
    rows = src.events.filter(
        is_hit()
        & (pl.col("source_id") == aim.caster.actor_id)
        & (pl.col("source_instance").fill_null(1) == first_instance(aim.caster.instance))
        & pl.col("t_ms").is_between(aim.end_ms + HIT_MS[0], aim.end_ms + HIT_MS[1])
        & pl.col("target_id").is_in(src.pull.friendly_player_ids)
        & pl.col("ability_id").is_not_null()
    ).select("ability_id", "target_id")
    return {player for ability, player in rows.iter_rows() if src.same_spell(ability, aim.ability_id)}


def finishes(src: SceneSource, casts: Sequence[SceneCast]) -> Iterator[int]:
    """The ability of each finished cast of a frontal, aimed or not."""
    yield from (c.ability_id for c in casts if c.ended == "finished" and c.ability_id in src.replay.frontals)
    barred = {c.ability_id for c in casts}
    rows = [r for mine in enemy_casts(src).values() for r in mine if r.kind == "cast"]
    yield from (r.ability for r in rows if r.ability in src.replay.frontals and r.ability not in barred)


def alive(src: SceneSource, t: int) -> set[int]:
    """The raid's players who were not dead at ``t``."""
    rows = src.events.filter(pl.col("type").cast(pl.Utf8).is_in(["death", "resurrect"]) & (pl.col("t_ms") <= t))
    last = dict(rows.sort("seq").select("target_id", pl.col("type").cast(pl.Utf8)).iter_rows())
    return {p for p in src.pull.friendly_player_ids if last.get(p) != "death"}


def add_turning(
    src: SceneSource, aim: SceneAim, target: int, hit: set[int], places: Places, by_difficulty: dict[str, Turning]
) -> None:
    """Count one cast, when its target had left the cone turned to where they stood at the start."""
    cone = src.replay.frontals[aim.ability_id].cone
    first, last = (places.heading(aim, target, t) for t in (aim.start_ms, aim.end_ms))
    if cone is None or first is None or last is None or off(first, last) <= cone.angle_deg / 2:
        return
    tally = by_difficulty[WCL_DIFFICULTY.get(src.pull.difficulty or 0, "unknown")]
    tally.casts += 1
    for player in (alive(src, aim.end_ms) | hit) - {target}:
        line = places.line(aim, player, aim.end_ms)
        if line is None or line[1] < CLOSE_YD:
            continue
        tally.hit += player in hit
        for name, heading in (("start", first), ("finish", last)):
            if off(line[0], heading) > cone.angle_deg / 2:
                continue
            if player in hit:
                tally.inside[name] += 1
            elif line[1] <= cone.range_yd - CLOSE_YD:
                tally.unhit[name] += 1


def aimed_by(src: SceneSource, aim: ReplayAim) -> SceneSource:
    """The same pull with every frontal's direction read from ``aim``."""
    frontals = {a: f.model_copy(update={"aim": aim}) for a, f in src.replay.frontals.items()}
    return replace(src, replay=ReplayView(frontals=frontals))


def measure(src: SceneSource, tallies: dict[int, Tally]) -> float:
    """Add one pull to ``tallies``; the section's time in ms."""
    casts = build_casts(src)[0]
    took = math.inf
    for _ in range(TIMED_BUILDS):
        begun = time.perf_counter()
        aims, _gaps = build_aims(src, casts)
        took = min(took, (time.perf_counter() - begun) * 1000)
    for ability in finishes(src, casts):
        tallies[ability].casts += 1

    melee = {a.event_ref: a.player_id for a in build_aims(aimed_by(src, "melee_target"), casts)[0]}
    named = {a.event_ref: a.player_id for a in build_aims(aimed_by(src, "cast_target"), casts)[0]}
    hit = {a.event_ref: hits_of(src, a) for a in aims}
    players = (
        {a.player_id for a in aims} | set(melee.values()) | alive(src, 0) | {p for hits in hit.values() for p in hits}
    )
    places = Places(src, {a.caster.actor_id for a in aims} | {p for p in players if p is not None})
    facings = FacingIndex(src.facing) if src.facing is not None else None
    for aim in aims:
        tally, frontal = tallies[aim.ability_id], src.replay.frontals[aim.ability_id]
        assert frontal.cone is not None
        tally.aimed += 1
        for player in hit[aim.event_ref]:
            to_player = places.heading(aim, player, aim.end_ms)
            if to_player is not None:
                inside = off(to_player, aim.settled_heading) <= frontal.cone.angle_deg / 2
                (tally.hits if player == aim.player_id else tally.others).append(inside)
        target = named.get(aim.event_ref) if frontal.aim == "facing" else aim.player_id
        if target is not None:
            add_turning(src, aim, target, hit[aim.event_ref], places, tally.turning)
        follows = melee.get(aim.event_ref) if frontal.aim == "facing" else aim.player_id
        when = (aim.start_ms, (aim.start_ms + aim.end_ms) // 2, max(aim.start_ms, aim.end_ms - 500))
        for name, t in zip(MOMENTS, when, strict=True):
            line = places.heading(aim, follows, t) if follows is not None else None
            if line is not None:
                tally.preview[name].append(off(line, aim.settled_heading))
            faced = facings.at(aim.caster.actor_id, aim.caster.instance, t, max_age_ms=None) if facings else None
            if faced is not None and frontal.aim == "facing":
                tally.faced[name].append(off(faced.heading, aim.settled_heading))
    return took


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------


def share(inside: Sequence[bool]) -> str:
    return f"{sum(inside)}/{len(inside)} ({100 * sum(inside) / len(inside):.0f}%)" if inside else "none"


def errors(by_moment: dict[str, list[float]]) -> str:
    parts = []
    for name in MOMENTS:
        v = sorted(by_moment[name])
        if v:
            parts.append(f"{name} {statistics.median(v):.0f} and {v[int(0.9 * len(v))]:.0f} ({len(v)})")
    return ", ".join(parts) or "none"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--all", action="store_true", help="every stored pull, not a sample")
    ap.add_argument("--frontal", action="append", type=frontal_of, default=[], metavar="CAST=AIM@ANGLExRANGE")
    args = ap.parse_args()

    tallies: dict[int, Tally] = defaultdict(Tally)
    known: dict[int, tuple[str, ReplayViewFrontal]] = {}
    times: list[tuple[int, float]] = []
    for src in sources(wiring.event_store(), 1 if args.all else SAMPLE_EVERY, dict(args.frontal)):
        known |= {a: (src.abilities.get(a, f.name), f) for a, f in src.replay.frontals.items()}
        times.append((src.pull.duration_ms, measure(src, tallies)))
    if not times:
        print("No stored pull holds a cast of a frontal with an aim and a cone.")
        return 1
    for ability, (name, frontal) in sorted(known.items()):
        tally, by = tallies[ability], frontal.aim
        angle = frontal.cone.angle_deg if frontal.cone is not None else 0
        print(f"\n{name} ({ability}), by {by if isinstance(by, str) else 'the mark'}, {angle:.0f} degrees")
        print(f"  aimed: {tally.aimed} of {tally.casts} finished casts")
        print(f"  hits inside: {share([*tally.hits, *tally.others])}; on others: {share(tally.others)}")
        print(f"  preview, degrees off (median and p90): {errors(tally.preview)}")
        if by == "facing":
            print(f"  last logged facing, the same: {errors(tally.faced)}")
        for difficulty, t in sorted(tally.turning.items()):
            print(
                f"  turns, {difficulty}: {t.casts} casts tell; others hit, inside: {t.inside['start']} from the start, "
                f"{t.inside['finish']} from the finish, of {t.hit}; inside and not hit: {t.unhit['start']} and "
                f"{t.unhit['finish']}"
            )
    spent = [ms for _, ms in times]
    print(
        f"\ntime over {len(times)} pulls: median {statistics.median(spent):.1f} ms, worst {max(spent):.1f} ms, ", end=""
    )
    print(f"longest pull {max(times)[1]:.1f} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
