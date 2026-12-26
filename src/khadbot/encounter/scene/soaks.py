"""
encounter/scene/soaks.py

Every occurrence of a mechanic players soak: who took it, whether too few or too many did, and how many were missed.

- A mechanic is a soak when its ``replay`` block has a ``soak``, or when its failure rule is ``soak_count_lt``. Nothing
  here knows a mechanic by name or ID.
- Too few in a landing is the failure ``annotate`` finds under the mechanic's own rule, never judged again here.
- Too many in a landing is the number hit against the file's ``max_players``. The log doesn't say which of them was the
  one too many, and a player who stood there and wasn't hit is not in the log at all, so neither is guessed.
- A miss is counted from its raid-wide hit: the most one player took. Where it was isn't recorded.
- The figures behind the windows below are in ``docs/encounter/replay-scene.md``.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import NamedTuple

import polars as pl
from pydantic import BaseModel, Field

from khadbot.encounter.analysis.positions import Sample
from khadbot.encounter.annotate import annotate, is_hit, type_is
from khadbot.encounter.config_files import EncounterFile, Mechanic
from khadbot.encounter.models import Ref, make_ref
from khadbot.encounter.scene.models import SceneGap, SceneSource, Spot
from khadbot.encounter.scene.places import samples_at, spot

SOAKS_VERSION = 1  # part of the scene's ETag: raise it when the same rows give another answer

LANDING_GAP_MS = 250  # hits of a shared soak further apart than this are two landings

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class SoakPlayer(BaseModel):
    """One player who soaked."""

    event_ref: Ref = Field(description="Evidence ref of the hit or debuff that shows it")
    player_id: int
    at: Spot | None = Field(description="Where they were; null without a recent position")
    killed: bool = Field(description="This hit was the killing blow")


class SoakLanding(BaseModel):
    """One orb taken by one player, or one hit shared by everyone in it."""

    t_ms: int = Field(description="ms from fight start")
    players: list[SoakPlayer] = Field(description="Who took it, in log order")
    short: bool = Field(description="Too few players took it, by the mechanic's own failure rule")
    over_soaked: bool = Field(
        description="More than `max_players` took it. The log doesn't say which of them was the one too many"
    )


class SoakMiss(BaseModel):
    """One that nobody soaked. The log records what it did to the raid, never where it was."""

    event_ref: Ref = Field(description="Evidence ref of one player's hit from it")
    t_ms: int = Field(description="When it hit the raid, ms from fight start")


class SceneSoak(BaseModel):
    """One occurrence of a mechanic players soak."""

    event_ref: Ref = Field(description="Evidence ref of its first row: the enemy's cast, else the first soak or miss")
    mechanic_id: str
    name: str
    shared: bool = Field(description="Whether one landing hits everyone in it; false when each is one player's own")
    needed: int | None = Field(description="The fewest players a landing needs, from the mechanic's failure rule")
    max_players: int | None = Field(description="The most players a landing should hit; null when more do no harm")
    start_ms: int = Field(description="ms from fight start: the enemy's cast, else the first soak or miss")
    end_ms: int = Field(description="ms from fight start: the last soak or miss")
    landings: list[SoakLanding]
    missed: list[SoakMiss] = Field(
        description="The ones nobody soaked, as many as the player hit most often by them. Fewer than really were when "
        "nobody lived to be hit by all of them"
    )


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Soak:
    """A soak mechanic of the pull's encounter file."""

    mech: Mechanic
    shared: bool
    taken: frozenset[int]  # the ability IDs whose rows show a soak
    by_debuff: bool
    missed: frozenset[int]  # the ability IDs of a miss's raid-wide hit
    needed: int | None
    max_players: int | None


class _Row(NamedTuple):
    t: int
    seq: int
    player: int
    killed: bool
    missed: bool  # a miss's hit on the raid, not a soak


@dataclass
class _Occurrence:
    start: tuple[int, int]  # (t_ms, seq) of its first row
    rows: list[_Row] = field(default_factory=list)


def _soaks(enc: EncounterFile) -> list[_Soak]:
    ids = {m.id: m.ability_ids for m in enc.mechanics}
    out: list[_Soak] = []
    for mech in enc.mechanics:
        rule, value = (mech.failure.rule, mech.failure.value) if mech.failure is not None else (None, None)
        soak = mech.replay.soak if mech.replay is not None else None
        if soak is None and rule != "soak_count_lt":
            continue
        taken = [soak.ability_id] if soak is not None else mech.ability_ids
        out.append(
            _Soak(
                mech=mech,
                shared=rule == "soak_count_lt" or bool(soak and soak.shared),
                taken=frozenset(taken),
                by_debuff=soak is not None and soak.taken_as == "debuff",
                missed=frozenset(ids[soak.missed]) if soak and soak.missed else frozenset(),
                needed=value if rule == "soak_count_lt" else None,
                max_players=soak.max_players if soak else None,
            )
        )
    return out


def _short(src: SceneSource, enc: EncounterFile, soaks: Iterable[_Soak]) -> set[int]:
    """Every hit of a cluster ``annotate`` finds too few players in, from an encounter file cut to these mechanics."""
    judged = [s.mech for s in soaks if s.needed is not None]
    if not judged:
        return set()
    cut = enc.model_copy(update={"mechanics": judged, "damage_windows": [], "burn_windows": []})
    events = src.events
    if not any(m.failure and m.failure.phases for m in judged):
        # Nothing but the mechanics' own rows decides the rule, and a cut frame is several times faster.
        events = events.filter(pl.col("ability_id").is_in([i for m in judged for i in m.ability_ids]))
    frame = annotate(src.pull, events, cut, list(src.actors.values())).frame
    failed = frame.filter(pl.col("is_failure")).select("mechanic_id", "cluster_id")
    return set(frame.join(failed, on=["mechanic_id", "cluster_id"], how="semi")["seq"].to_list())


def _rows(src: SceneSource, soaks: Sequence[_Soak]) -> dict[int, list[_Row]]:
    """Each soak's index and its players' rows: the soaks, and the misses' hits."""
    hits = {i for s in soaks for i in (s.missed if s.by_debuff else s.missed | s.taken)}
    debuffs = {i for s in soaks if s.by_debuff for i in s.taken}
    owner = {(i, False): n for n, s in enumerate(soaks) if not s.by_debuff for i in s.taken}
    owner |= {(i, True): n for n, s in enumerate(soaks) if s.by_debuff for i in s.taken}
    misses: dict[int, list[int]] = defaultdict(list)
    for n, s in enumerate(soaks):
        for i in s.missed:
            misses[i].append(n)
    rows = (
        src.events.filter(
            pl.col("target_id").is_in(src.pull.friendly_player_ids)
            & (
                (is_hit() & pl.col("ability_id").is_in(list(hits)))
                | (
                    type_is("applydebuff", "applydebuffstack", "refreshdebuff")
                    & pl.col("ability_id").is_in(list(debuffs))
                )
            )
        )
        # A new stack can log a refresh in its own millisecond; alone, a refresh is another orb.
        .filter(
            ~type_is("refreshdebuff")
            | ~type_is("applydebuff", "applydebuffstack").any().over("t_ms", "target_id", "ability_id")
        )
        .sort("seq")
        .select("t_ms", "seq", "target_id", "ability_id", type_is("damage"), pl.col("overkill").fill_null(0) > 0)
    )
    out: dict[int, list[_Row]] = defaultdict(list)
    for t, seq, player, ability, hit, killed in rows.iter_rows():
        soaked = owner.get((ability, not hit))
        if soaked is not None:
            out[soaked].append(_Row(t, seq, player, killed, missed=False))
        if hit:
            for n in misses.get(ability, ()):
                out[n].append(_Row(t, seq, player, killed, missed=True))
    return out


def _split(times: Sequence[int], gap_ms: int) -> list[slice]:
    """Runs of ``times`` (in order) whose gaps are at most ``gap_ms``."""
    ends = [i for i in range(1, len(times)) if times[i] - times[i - 1] > gap_ms]
    return [slice(a, b) for a, b in pairwise([0, *ends, len(times)])] if times else []


def _starts(src: SceneSource, soak: _Soak) -> list[tuple[int, int]]:
    """When an enemy cast the mechanic: ``(t_ms, seq)`` of the first cast row of each, a start and its finish as one."""
    casts = src.events.filter(
        type_is("begincast", "cast")
        & (pl.col("data_type") == "Casts")
        & ~pl.col("source_friendly")
        & pl.col("ability_id").is_in(soak.mech.ability_ids)
    ).sort("seq")
    rows = list(casts.select("t_ms", "seq").iter_rows())
    return [rows[run.start] for run in _split([t for t, _ in rows], soak.mech.cluster_window_ms)]


def _occurrences(src: SceneSource, soak: _Soak, rows: Sequence[_Row]) -> list[_Occurrence]:
    """
    The rows split by the enemy's casts: one belongs to the latest before it. Rows before any cast, or of a mechanic
    with none in the log, are split where the gap is longer than the mechanic's ``cluster_window_ms``.
    """
    starts = _starts(src, soak)
    first = bisect_left(rows, starts[0][0], key=lambda r: r.t) if starts else len(rows)
    before = [rows[run] for run in _split([r.t for r in rows[:first]], soak.mech.cluster_window_ms)]
    out = [_Occurrence((run[0].t, run[0].seq), list(run)) for run in before]
    by_cast = [_Occurrence(s) for s in starts]
    times = [t for t, _ in starts]
    for row in rows[first:]:
        by_cast[bisect_right(times, row.t) - 1].rows.append(row)
    return out + [o for o in by_cast if o.rows]


# ---------------------------------------------------------------------------
# The section
# ---------------------------------------------------------------------------


def _misses(src: SceneSource, rows: Iterable[_Row]) -> list[SoakMiss]:
    """One per hit of the player hit most often: each miss hits the raid once."""
    hits: dict[int, list[_Row]] = defaultdict(list)
    for row in rows:
        if row.missed:
            hits[row.player].append(row)
    most = max(hits.values(), key=len, default=[])
    return [SoakMiss(event_ref=make_ref(src.pull.pull_key, "event", r.seq), t_ms=r.t) for r in most]


def _landing(
    src: SceneSource, soak: _Soak, rows: Sequence[_Row], short: set[int], places: dict[tuple[int, int], Sample]
) -> SoakLanding:
    by_player: dict[int, list[_Row]] = defaultdict(list)
    for row in rows:
        by_player[row.player].append(row)
    return SoakLanding(
        t_ms=rows[0].t,
        players=[
            SoakPlayer(
                event_ref=make_ref(src.pull.pull_key, "event", mine[0].seq),
                player_id=player,
                at=spot(places.get((player, mine[0].t))),
                killed=any(r.killed for r in mine),
            )
            for player, mine in by_player.items()
        ],
        short=any(r.seq in short for r in rows),
        over_soaked=soak.max_players is not None and len(by_player) > soak.max_players,
    )


def build_soaks(src: SceneSource) -> tuple[list[SceneSoak], list[SceneGap]]:
    """The pull's soaks in log order, and the gap when rows they are read from were cut short."""
    soaks = _soaks(src.enc) if src.enc is not None else []
    if src.enc is None or not soaks:
        return [], []
    short = _short(src, src.enc, soaks)
    rows = _rows(src, soaks)
    places = samples_at(src, {(r.player, r.t) for mine in rows.values() for r in mine if not r.missed})
    found: list[tuple[int, SceneSoak]] = []
    for n, soak in enumerate(soaks):
        for occ in _occurrences(src, soak, rows.get(n, [])):
            taken = [r for r in occ.rows if not r.missed]
            runs = (
                _split([r.t for r in taken], LANDING_GAP_MS)
                if soak.shared
                else [slice(i, i + 1) for i in range(len(taken))]
            )
            row = SceneSoak(
                event_ref=make_ref(src.pull.pull_key, "event", occ.start[1]),
                mechanic_id=soak.mech.id,
                name=soak.mech.name,
                shared=soak.shared,
                needed=soak.needed,
                max_players=soak.max_players,
                start_ms=occ.start[0],
                end_ms=occ.rows[-1].t,
                landings=[_landing(src, soak, landing, short, places) for landing in (taken[run] for run in runs)],
                missed=_misses(src, occ.rows),
            )
            found.append((occ.start[1], row))
    out = [row for _, row in sorted(found, key=lambda f: f[0])]
    read = {"DamageTaken", "Casts-Enemies"} | ({"Debuffs"} if any(s.by_debuff for s in soaks) else set())
    return out, [SceneGap(section="soaks", reason="truncated", partial=bool(out))] if src.truncated & read else []


__all__ = ["SOAKS_VERSION", "SceneSoak", "SoakLanding", "SoakMiss", "SoakPlayer", "build_soaks"]
