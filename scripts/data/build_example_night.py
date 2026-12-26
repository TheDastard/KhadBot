"""
scripts/data/build_example_night.py

Build the example night, the small plain-git copy of one real progression night that tests read
(``tests/fixtures/encounter/example_night/``), from the pulls stored in a local data directory. No network.

    uv run python scripts/data/build_example_night.py --data-dir .khadbot_data

It reads only the events, positions, actors and builds under ``<data-dir>/events`` and writes nothing there: the
records are rebuilt with the code and ``config/`` of this checkout, never taken from the stored ``records/`` blobs. Run
it again when the records' format changes (``RECORDS_VERSION``) or an encounter file or registry edit should reach the
copy. The report and its fights are fixed here; no other report's data may go into the folder.

A player's role comes from the spec in their stored build. Without builds it comes from the log: a tank took at least
a tenth of the boss's melee swings over the night, a healer did at least a tenth of the healing on others, over the
night or in the pull (which catches a healer who came late or changed spec).
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

import orjson
import polars as pl

from khadbot.encounter.analysis.aggro import boss_bands, boss_taunts
from khadbot.encounter.analysis.burn_results import set_openings
from khadbot.encounter.analysis.cooldowns import cast_spans
from khadbot.encounter.analysis.death_verdicts import DeathFacts, death_facts
from khadbot.encounter.analysis.mechanics import mechanic_clusters, unclustered_failures
from khadbot.encounter.analysis.occurrences import mechanic_occurrences
from khadbot.encounter.analysis.per_second import per_second
from khadbot.encounter.analysis.pull_facts import gather, pull_facts
from khadbot.encounter.analysis.tank_hits import defensives_up
from khadbot.encounter.annotate import DYING_MS, shows_alive, type_is
from khadbot.encounter.config_files import FriendlyDamageRegistry, load_friendly_damage
from khadbot.encounter.digest import PullRecords, build_pull_records
from khadbot.encounter.evidence import EncounterData
from khadbot.encounter.records_store import StoredRecords
from khadbot.encounter.spec_roles import load_spec_roles
from khadbot.encounter.store import ParquetEventStore
from khadbot.storage import atomic_write, local_blob_store

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))  # the files' models live with their loader

from helpers.encounter.example_night import (  # noqa: E402
    CAST_SCHEMA,
    CLUSTER_FIELDS,
    EXAMPLE_NIGHT_CODE,
    EXAMPLE_NIGHT_DIR,
    CastRow,
    NightFacts,
    NightFailure,
    NightHealth,
    NightLife,
    NightOccurrences,
    NightPlayer,
    NightPull,
    NightViewFile,
    NightViews,
    RaidCastRow,
    pull_path,
    views_path,
)

FIGHTS = (1, 2, 6, 7, 9, 11, 16, 18, 21, 22, 23, 24, 26, 27, 28, 29, 30)
ROLE_SHARE = 0.1
CAST_MECHANICS = ("malignance",)  # whose casts the night keeps

# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------


def boss_swings(r: PullRecords) -> Counter[int]:
    """How many of the boss's melee swings each player took (the Threat stream has one cast row per swing)."""
    bosses = [x.actor_id for x in r.actors if x.kind == "boss"]
    rows = r.annotated.frame.filter(
        (pl.col("data_type").cast(pl.Utf8) == "Threat")
        & type_is("cast")
        & pl.col("source_id").is_in(bosses)
        & pl.col("target_id").is_in(r.pull.friendly_player_ids)
    )
    return Counter(rows["target_id"].to_list())


def healing_on_others(r: PullRecords) -> Counter[int]:
    """Each player's healing on anyone but themselves."""
    rows = r.annotated.frame.filter(
        type_is("heal")
        & pl.col("source_id").is_in(r.pull.friendly_player_ids)
        & (pl.col("source_id") != pl.col("target_id"))
    )
    return Counter(dict(rows.group_by("source_id").agg(pl.col("amount").fill_null(0).sum()).rows()))


def top_shares(counts: Counter[int]) -> set[int]:
    """Who has at least ``ROLE_SHARE`` of the total."""
    return {i for i, n in counts.items() if n >= ROLE_SHARE * counts.total() > 0}


def players(r: PullRecords, specs: dict[int, int], tanks: set[int], healers: set[int]) -> list[NightPlayer]:
    """The pull's players. ``tanks`` and ``healers`` are the log's answer for those without a stored build."""
    actors = {x.actor_id: x for x in r.actors}
    registry = load_spec_roles()
    out = []
    for i in sorted(r.pull.friendly_player_ids):
        role = registry.role(specs.get(i))
        by_log = "tank" if i in tanks else "healer" if i in healers else "damage"
        out.append(
            NightPlayer(
                actor_id=i,
                name=actors[i].name,
                class_name=actors[i].sub_type,
                role=role or by_log,
                role_source="build" if role else "log",
            )
        )
    return out


# ---------------------------------------------------------------------------
# Health and lives
# ---------------------------------------------------------------------------


def health(r: PullRecords) -> list[NightHealth]:
    """Each player's lowest reading per second."""
    rows = (
        r.annotated.frame.filter(
            type_is("damage", "heal")
            & pl.col("target_id").is_in(r.pull.friendly_player_ids)
            & pl.col("hp_pct").is_not_null()
        )
        .group_by("target_id", pl.col("t_ms") // 1000)
        .agg(pl.col("hp_pct").min())
    )
    seconds = r.pull.duration_ms // 1000 + 1
    lows: dict[int, list[float | None]] = {i: [None] * seconds for i in sorted(r.pull.friendly_player_ids)}
    for actor_id, second, low in rows.rows():
        lows[actor_id][second] = round(low, 1)
    return [NightHealth(actor_id=i, low_pct=low) for i, low in lows.items()]


def lives(r: PullRecords) -> list[NightLife]:
    ids = r.pull.friendly_player_ids
    frame = r.annotated.frame.sort("seq")
    resurrected: dict[int, list[int]] = defaultdict(list)
    acted: dict[int, list[int]] = defaultdict(list)
    for t, i in frame.filter(type_is("resurrect") & pl.col("target_id").is_in(ids)).select("t_ms", "target_id").rows():
        resurrected[i].append(t)
    casts = frame.filter(type_is("cast", "begincast") & shows_alive(ids))
    for t, i in casts.select("t_ms", "source_id").rows():
        acted[i].append(t)

    def after(times: list[int], t_ms: int) -> int | None:
        return min((t for t in times if t > t_ms + DYING_MS), default=None)

    return [
        NightLife(
            actor_id=d.actor_id,
            died_ms=d.t_ms,
            resurrected_ms=after(resurrected[d.actor_id], d.t_ms),
            acted_ms=after(acted[d.actor_id], d.t_ms),
        )
        for d in r.deaths
    ]


# ---------------------------------------------------------------------------
# Occurrences
# ---------------------------------------------------------------------------


def occurrences(r: PullRecords) -> list[NightOccurrences]:
    """Every authored mechanic's clusters of hits, as compact rows."""
    out = []
    for m in r.enc.mechanics if r.enc else []:
        clusters = mechanic_clusters(r.annotated, m.id, r.actors)
        if any(c.blame_state for c in clusters):
            raise SystemExit(f"{m.id} blames a player per cluster, which CLUSTER_FIELDS leaves out; add the fields")
        rows = []
        for c in clusters:
            first, *rest = (getattr(c, name) for name in CLUSTER_FIELDS)
            rows.append((first, int(c.event_ref.rsplit(":", 1)[1]), *rest))
        if rows:
            out.append(NightOccurrences(mechanic_id=m.id, rows=rows))
    return out


# ---------------------------------------------------------------------------
# Casts
# ---------------------------------------------------------------------------


def casts(r: PullRecords) -> list[CastRow]:
    """
    The casts of ``CAST_MECHANICS``, and the deaths, removals and interrupts of the units casting them: what says
    whether a cast completed, was stopped or was still going.
    """
    frame = r.annotated.frame.sort("seq")
    cast_rows = frame.filter(
        type_is("begincast", "cast") & ~pl.col("source_friendly") & pl.col("mechanic_id").is_in(CAST_MECHANICS)
    )
    units = cast_rows.select(target_id="source_id", unit=pl.col("source_instance").fill_null(1)).unique()
    stops = (
        frame.filter(type_is("death", "destroy", "interrupt") & ~pl.col("target_friendly"))
        .with_columns(unit=pl.col("target_instance").fill_null(1))
        .join(units, on=["target_id", "unit"], how="semi")
        .drop("unit")
    )
    rows = pl.concat([cast_rows, stops]).sort("seq")
    return rows.select(pl.col(name).cast(kind) for name, kind in CAST_SCHEMA.items()).rows()


def raid_casts(r: PullRecords, data: EncounterData) -> list[RaidCastRow]:
    """Every cast of a raid-wide defensive cooldown, with who cast it and when its effect ended."""
    spans = cast_spans(r.annotated, data.cooldown_registries(), r.actors)
    return [
        (c.ref, s.caster_id, s.end_ms)
        for c in r.cooldowns
        if c.category == "defensive" and (s := spans[c.ref]).target == "raid" and s.caster_id is not None
    ]


# ---------------------------------------------------------------------------
# What the burn windows and tanks views read
# ---------------------------------------------------------------------------


def views_of(r: PullRecords, data: EncounterData) -> NightViews:
    """Who held the pull's bosses, the taunts on them, the defensives a tank view looks for and the set openings."""
    bands = boss_bands(r.annotated, r.actors)
    names = {x.actor_id: x.name for x in r.actors}
    bosses = sorted({b.npc_id for b in bands})
    return NightViews(
        fight_id=r.pull.fight_id,
        bands=bands,
        taunts=boss_taunts(r.annotated, set(bosses)),
        bosses={i: names[i] for i in bosses},
        defensives=defensives_up(r, data.cooldown_registries()[0]),
        set_openings=set_openings(r.annotated, r.enc.burn_windows if r.enc else []),
    )


# ---------------------------------------------------------------------------
# What the wipe rule reads
# ---------------------------------------------------------------------------


def cause_facts(r: PullRecords, friendly: FriendlyDamageRegistry) -> NightFacts:
    """The part of ``pull_facts`` that only the events hold. Without positions, so no death is off the platform."""
    f = pull_facts(r, friendly)
    if f.boss_gains:
        raise SystemExit(f"{r.pull.pull_key} has bosses gaining {sorted(f.boss_gains)}, which NightFacts leaves out")
    used = {
        *(k for d in f.deaths for k in (d.killer, *d.fatal, *d.last)),
        *(x.source for x in (*f.failures, *f.windows)),
        *(k for x in f.stretches for k in x),
    }
    return NightFacts(
        tanks=sorted(f.tanks),
        sources=[
            (s.key, s.name, s.mechanic_id, s.window_id, list(s.ability_ids))
            for s in sorted(f.sources.values(), key=lambda s: s.key)
            if s.key in used
        ],
        window_sources={w.window_id: w.source for w in f.windows},
        deaths=[(d.killer, dict(d.fatal), dict(d.last), d.unexplained) for d in f.deaths],
        failures=[
            (
                x.source,
                x.t_ms,
                [int(ref.rsplit(":", 1)[1]) for ref in x.refs],
                sorted(x.blamed),
                x.raid,
                sorted(x.hit),
                round(x.mean_pct, 1),
            )
            for x in f.failures
        ],  # fmt: skip
        stretches=[{k: round(v, 2) for k, v in sorted(x.items())} for x in f.stretches],
    )


# ---------------------------------------------------------------------------
# What a death's verdict reads
# ---------------------------------------------------------------------------


def verdict_facts(r: PullRecords, friendly: FriendlyDamageRegistry, data: EncounterData) -> list[DeathFacts]:
    """``death_facts``, its hits rounded to a thousandth of a percent."""
    g = gather(r, friendly)
    found = death_facts(r, pull_facts(r, friendly, gathered=g), g, data.availability(r))
    return [replace(f, bar=tuple(replace(h, pct=round(h.pct, 3)) for h in f.bar)) for f in found]


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


def build(data_dir: Path) -> tuple[list[NightPull], NightViewFile]:
    """
    Every pull of the night, and what its views read, from the events stored under ``data_dir``.

    Raises:
        SystemExit: when a fight is not stored there.
    """
    store = ParquetEventStore(local_blob_store(data_dir))
    stored = store.stored_pulls(EXAMPLE_NIGHT_CODE)
    if missing := [f for f in FIGHTS if f not in stored]:
        raise SystemExit(f"{data_dir} has no stored events for {EXAMPLE_NIGHT_CODE} fights {missing}; nothing written")
    night = [build_pull_records(f"{EXAMPLE_NIGHT_CODE}:{f}", store) for f in FIGHTS]
    healing = [healing_on_others(r) for r in night]
    tanks = top_shares(sum((boss_swings(r) for r in night), Counter()))
    healers = top_shares(sum(healing, Counter()))
    friendly = load_friendly_damage()
    data = EncounterData(store)
    out, held = [], []
    for r, healed in zip(night, healing, strict=True):
        builds = store.builds(r.pull.pull_key) or []
        seconds = per_second(r.annotated, friendly)
        out.append(
            NightPull(
                pull=r.pull,
                players=players(
                    r, {b.actor_id: b.spec_id for b in builds if b.spec_id}, tanks, healers | top_shares(healed)
                ),
                records=StoredRecords.of(r),
                occurrences=occurrences(r),
                failures=[NightFailure(**f._asdict()) for f in unclustered_failures(r.annotated, r.actors)],
                lives=lives(r),
                health=health(r),
                cause_facts=cause_facts(r, friendly),
                death_facts=verdict_facts(r, friendly, data),
                casts=casts(r),
                mechanic_occurrences=mechanic_occurrences(r),
                raid_casts=raid_casts(r, data),
                damage_per_s=seconds.damage_taken,
                healing_per_s=seconds.healing,
                full_health={p: round(full) for p, full in sorted(gather(r, friendly).full_health.items())},
            )
        )
        held.append(views_of(r, data))
    return out, NightViewFile(pulls=held)


def _write(model: NightPull | NightViewFile, path: Path) -> int:
    data = orjson.dumps(model.model_dump(mode="json"), option=orjson.OPT_APPEND_NEWLINE)
    atomic_write(path, data)
    return len(data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, required=True, help="local data directory; only read")
    parser.add_argument("--out", type=Path, default=EXAMPLE_NIGHT_DIR, help="folder to write (default: the fixture)")
    args = parser.parse_args()
    pulls, tanks = build(args.data_dir)
    total = sum(_write(p, pull_path(p.pull.fight_id, args.out)) for p in pulls)
    total += _write(tanks, views_path(args.out))
    print(f"{len(FIGHTS)} pulls, {total:,} bytes in {args.out}")


if __name__ == "__main__":
    main()
