"""
scripts/data/measure_debuffs.py

Measure the debuffs of a raid's encounter files on the pulls in the event store: how long each lasts, and how much more a
hit does to a player who has one. These are the figures behind ``lasts_s`` and ``worsens`` in a mechanic's ``replay``
block (``docs/encounter/replay-fields.md``). It calls no API and writes nothing.

    uv run python scripts/data/measure_debuffs.py config/encounters/53-the_venomous_abyss
        [--encounter 3420] [--hit 1277105:1277101] [--also <data folder>] [--nights]

``--also`` adds the pulls of another data folder, such as one the recorded reports were ingested into or a copy of a
hosted store's ``events/``. A pull in more than one folder counts once. ``--nights`` prints each length per night too, to see whether
a hotfix changed it.

- ``lengths``: per debuff and difficulty, the debuffs nothing disturbed, the length most of them share and how many have
  it, their shortest and longest, and how the others ended. A debuff that was dispelled, refreshed, gained a stack, was
  up as the pull began, or ended with a death or the pull is disturbed. A length is worth writing with at least
  ``ENOUGH`` debuffs that share it and none much longer.
- ``hits``: per difficulty, the median hit on players with the debuff and without it, and the median share of it taken, for
  every ``worsens`` in the files and each ``--hit <debuff ID>:<hit ID>``. The hit that applies the debuff doesn't count
  as one with it, and hits an immunity stopped are left out.
"""

from __future__ import annotations

import argparse
import statistics
import sys
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import NamedTuple

import polars as pl
import yaml

from khadbot import wiring
from khadbot.encounter.analysis.debuff_ends import DISPEL_MATCH_MS
from khadbot.encounter.analysis.debuffs import DebuffSpan, debuff_spans
from khadbot.encounter.analysis.dispels import friendly_dispel_rows
from khadbot.encounter.annotate import is_hit, type_is
from khadbot.encounter.annotate.failures import AURA_REMOVED_BY_MS
from khadbot.encounter.config_files import EncounterFile, load_encounter_view, pull_day
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.models import Pull
from khadbot.encounter.scene.vulnerable import HIT_TYPE_IMMUNE, SELF_MS
from khadbot.storage import local_blob_store

DIFFICULTIES = {3: "normal", 4: "heroic", 5: "mythic"}
ENOUGH = 10  # debuffs that must share a length before it is written down
SAME_MS = 250  # lengths this close together are one length
PULL_END_MS = 500  # a removal this close to the pull's end is the end of the pull's
UNDISTURBED = "undisturbed"


class Length(NamedTuple):
    ability_id: int
    ended: str  # UNDISTURBED, or what cut it short or drew it out
    ms: int


class Hit(NamedTuple):
    aura_id: int
    hit_id: int
    stacks: int  # of the debuff, before the hit
    before: int  # damage before mitigation
    taken: int  # what it cost the player: health, absorbs and overkill


# ---------------------------------------------------------------------------
# One pull
# ---------------------------------------------------------------------------


def _near(times: Sequence[int], t: int, within: int) -> bool:
    """Whether one of ``times`` (in order) is at most ``within`` ms from ``t``."""
    return bisect_right(times, t + within) > bisect_left(times, t - within)


def _times(rows: pl.DataFrame, *keys: str) -> dict[tuple[int, ...], list[int]]:
    out: dict[tuple[int, ...], list[int]] = defaultdict(list)
    for t, *key in rows.sort("t_ms").select("t_ms", *keys).iter_rows():
        out[tuple(key)].append(t)
    return out


def lengths(pull: Pull, events: pl.DataFrame, ability_ids: Iterable[int]) -> list[Length]:
    """Every debuff of ``ability_ids`` on the pull's players, with how long it lasted and how it ended."""
    ids = sorted(set(ability_ids))
    spans = debuff_spans(events, pull.friendly_player_ids, ids, pull.duration_ms)
    dispels = _times(friendly_dispel_rows(events), "target_id", "extra_ability_id")
    deaths = _times(events.filter(type_is("death")), "target_id")
    refreshes = _times(
        events.filter(type_is("refreshdebuff", "applydebuffstack") & pl.col("ability_id").is_in(ids)),
        "target_id",
        "ability_id",
    )

    def ended(span: DebuffSpan) -> str:
        key = (span.player_id, span.ability_id)
        if span.end_seq is None or span.end_ms >= pull.duration_ms - PULL_END_MS:
            return "pull ended"
        if span.start_ms == 0:
            return "up at the pull"
        if _near(dispels.get(key, ()), span.end_ms, DISPEL_MATCH_MS):
            return "dispelled"
        if _near(deaths.get((span.player_id,), ()), span.end_ms, AURA_REMOVED_BY_MS):
            return "died"
        if any(span.start_ms < t <= span.end_ms for t in refreshes.get(key, ())):
            return "refreshed"
        return UNDISTURBED

    return [Length(s.ability_id, ended(s), s.end_ms - s.start_ms) for s in spans]


def hits(pull: Pull, events: pl.DataFrame, pairs: Iterable[tuple[int, int]]) -> list[Hit]:
    """Every hit of each (debuff, hit) pair on the pull's players, with the stacks of the debuff they had before it."""
    wanted = sorted(set(pairs))
    auras = [aura for aura, _ in wanted]
    held: dict[tuple[int, int], list[DebuffSpan]] = defaultdict(list)
    for span in debuff_spans(events, pull.friendly_player_ids, auras, pull.duration_ms):
        held[(span.player_id, span.ability_id)].append(span)

    def stacks(player: int, aura: int, t: int) -> int:
        at = t - SELF_MS  # a row nearer the hit is the hit's own
        for span in held.get((player, aura), ()):
            if span.start_ms < at <= span.end_ms:
                return next((s.n for s in reversed(span.stacks) if s.t_ms < at), 1)
        return 0

    rows = events.filter(
        is_hit()
        & pl.col("ability_id").is_in([hit for _, hit in wanted])
        & pl.col("target_id").is_in(pull.friendly_player_ids)
        & (pl.col("hit_type").fill_null(0) != HIT_TYPE_IMMUNE)
    ).select(
        "t_ms",
        "target_id",
        "ability_id",
        pl.col("unmitigated").fill_null(0),
        pl.sum_horizontal(pl.col("amount", "absorbed", "overkill").fill_null(0)),
    )
    return [
        Hit(aura, ability, stacks(player, aura, t), before, taken)
        for t, player, ability, before, taken in rows.iter_rows()
        for aura, hit in wanted
        if hit == ability
    ]


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


def shared_length(ms: Sequence[int]) -> tuple[int, int]:
    """The length most of ``ms`` share, within ``SAME_MS`` of each other: their median, and how many they are."""
    ordered = sorted(ms)
    runs = [ordered[i : bisect_right(ordered, first + SAME_MS)] for i, first in enumerate(ordered)]
    most = max(runs, key=len)
    return round(statistics.median(most)), len(most)


def length_line(found: Sequence[Length]) -> str:
    alone = [f.ms for f in found if f.ended == UNDISTURBED]
    others = Counter(f.ended for f in found if f.ended != UNDISTURBED)
    tail = ", ".join(f"{n} {ended}" for ended, n in others.most_common())
    if not alone:
        return f"none undisturbed | {tail}"
    ms, n = shared_length(alone)
    few = "" if n >= ENOUGH else "  TOO FEW"
    spread = f"{min(alone) / 1000:.1f} to {max(alone) / 1000:.1f}"
    return f"{ms / 1000:6.2f} s shared by {n} of {len(alone)} ({spread}){few} | {tail or 'no others'}"


def hit_line(found: Sequence[Hit]) -> str:
    """
    Hits by the stacks held: how many, the median before mitigation against the one without the debuff, and the median
    share of each hit that got through. The share is what a debuff that raises damage taken moves.
    """
    by_stack: dict[int, list[Hit]] = defaultdict(list)
    for hit in found:
        if hit.before:
            by_stack[hit.stacks].append(hit)
    clean = statistics.median(h.before for h in by_stack[0]) if by_stack[0] else 0
    parts = [f"without: {len(by_stack[0])} hits"]
    if by_stack[0]:
        parts[0] += f", {_share(by_stack[0]):.2f} taken"
    for n in sorted(k for k in by_stack if k):
        mine = by_stack[n]
        before = f"{statistics.median(h.before for h in mine) / clean:.2f}x before, " if clean else ""
        parts.append(f"at {n}: {len(mine)} hits, {before}{_share(mine):.2f} taken")
    return " | ".join(parts)


def _share(found: Sequence[Hit]) -> float:
    return statistics.median(h.taken / h.before for h in found)


def pulls_of(
    folder: Path, encounter: int | None, also: Sequence[Path] = ()
) -> Iterator[tuple[Pull, EncounterFile, pl.DataFrame, str]]:
    """
    Every stored pull of the folder's encounters, with its difficulty's file, from the data folder and ``also``, and the day it
    was played (as ``pull_day`` counts), blank without the report's metadata.
    """
    ids = {yaml.safe_load(p.read_text(encoding="utf-8"))["encounter_id"] for p in folder.glob("*.yaml")}
    seen: set[str] = set()
    for blobs in (wiring.blob_store(), *(local_blob_store(root) for root in also)):
        store, raw = wiring.event_store(blobs), RawPageCache(blobs)
        for code in sorted(store.reports()):
            began = (raw.report_meta(code) or {}).get("startTime")
            for pull in store.pulls(code):
                if pull.encounter_id not in ids or encounter not in (None, pull.encounter_id) or pull.pull_key in seen:
                    continue
                view = load_encounter_view(pull.encounter_id, pull.difficulty, folder.parent)
                if view is not None:
                    seen.add(pull.pull_key)
                    day = pull_day(began, pull.start_ms).isoformat() if began is not None else ""
                    yield pull, view, store.events(pull.pull_key), day


def authored_pairs(view: EncounterFile) -> set[tuple[int, int]]:
    """Every (debuff, hit) a ``worsens`` of the file names."""
    debuffs = [d for m in view.mechanics if m.replay is not None for d in m.replay.debuffs]
    return {(d.ability_id, hit) for d in debuffs for hit in d.worsens or ()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[1])
    parser.add_argument("folder", type=Path, help="a raid's folder of encounter files")
    parser.add_argument("--encounter", type=int, help="only this encounter ID")
    parser.add_argument("--hit", action="append", default=[], help="<debuff ID>:<hit ID>, also measured")
    parser.add_argument("--also", action="append", default=[], type=Path, help="another data folder to read")
    parser.add_argument("--nights", action="store_true", help="each length per night too")
    args = parser.parse_args(argv)
    extra = {(int(aura), int(hit)) for aura, _, hit in (h.partition(":") for h in args.hit)}

    names: dict[tuple[int, int], str] = {}
    bosses: dict[int, str] = {}
    pulls: Counter[tuple[int, int]] = Counter()
    long: dict[tuple[int, int, int], list[Length]] = defaultdict(list)
    nightly: dict[tuple[int, int, int], dict[str, list[Length]]] = defaultdict(lambda: defaultdict(list))
    hard: dict[tuple[int, int, int, int], list[Hit]] = defaultdict(list)
    for pull, view, events, day in pulls_of(args.folder, args.encounter, args.also):
        boss, difficulty = pull.encounter_id, pull.difficulty or 0
        bosses[boss] = view.name
        pulls[(boss, difficulty)] += 1
        names |= {(boss, i): m.name for m in view.mechanics for i in m.ability_ids}
        for length in lengths(pull, events, [i for m in view.mechanics for i in m.ability_ids]):
            long[(boss, length.ability_id, difficulty)].append(length)
            nightly[(boss, length.ability_id, difficulty)][day].append(length)
        if pairs := authored_pairs(view) | extra:
            for hit in hits(pull, events, pairs):
                hard[(boss, hit.aura_id, hit.hit_id, difficulty)].append(hit)

    for boss, name in sorted(bosses.items()):
        counts = ", ".join(f"{n} {DIFFICULTIES.get(d, d)}" for (b, d), n in sorted(pulls.items()) if b == boss)
        print(f"\n== {name} ({boss}): {counts} pulls")
        for (b, ability, difficulty), found in sorted(long.items()):
            if b == boss:
                label = f"{names[(b, ability)]} {ability}"
                print(f"  {label:42} {DIFFICULTIES.get(difficulty, difficulty):7} {length_line(found)}")
                for day, part in sorted(nightly[(b, ability, difficulty)].items()) if args.nights else ():
                    print(f"    {day:48} {length_line(part)}")
        for (b, aura, hit_id, difficulty), struck in sorted(hard.items()):
            if b == boss:
                label = f"hit {hit_id} with {names.get((b, aura), 'debuff')} {aura}"
                print(f"  {label:42} {DIFFICULTIES.get(difficulty, difficulty):7} {hit_line(struck)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
