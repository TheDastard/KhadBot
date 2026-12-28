"""
api/views.py

Pure builders behind the read endpoints: the cached report metadata (``ApiContext.report_meta``), a report's boss
pulls (``boss_pulls``) and their grouping, the pull overview and timeline, capped event rows and cached findings with
their staleness. They read through ``EncounterData`` (records, cached in its LRU), the ``FindingsStore`` and the
raw page cache, and never call WCL or an LLM. The report list is ``deps.SqlReportDirectory``; the report detail
and night summary are in ``night.py``, which reads them from the read-model tables.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from threading import RLock
from typing import TYPE_CHECKING, Any, Protocol

import polars as pl

from khadbot.api.caster_roles import caster_roles
from khadbot.api.schemas import (
    BurnMarker,
    CachedFindings,
    CooldownMarker,
    DeathMarker,
    DifficultyName,
    DispelMarker,
    EventsPage,
    FailedHit,
    FailureMarker,
    MechanicMarker,
    PhaseMarker,
    Place,
    PullDeathBrief,
    PullOverview,
    PullTimeline,
    TankHoldMarker,
    TauntMarker,
    WindowMarker,
)
from khadbot.encounter.analysis.aggro import boss_bands, boss_taunts
from khadbot.encounter.analysis.cause_limits import DEFAULT_LIMITS
from khadbot.encounter.analysis.cooldown_met import cooldown_met
from khadbot.encounter.analysis.cooldowns import cast_spans
from khadbot.encounter.analysis.dispels import dispels
from khadbot.encounter.analysis.health import health_at
from khadbot.encounter.analysis.mechanics import mechanic_clusters, unclustered_failures
from khadbot.encounter.analysis.per_second import per_second
from khadbot.encounter.analysis.positions import Sample, to_world
from khadbot.encounter.annotate import is_hit
from khadbot.encounter.annotate.placement import PLAYER_POSITION_MAX_AGE_MS, PositionTracks
from khadbot.encounter.config_files import (
    WCL_DIFFICULTY,
    CooldownRegistry,
    CooldownSpecs,
    FriendlyDamageRegistry,
    ReplayView,
    encfile_hash,
    load_encounter_view,
    load_replay_view,
    pull_day,
)
from khadbot.encounter.digest import PullRecords, unregistered_damage
from khadbot.encounter.evidence import EncounterData, event_row
from khadbot.encounter.findings import FindingsStore
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.ingest.normalize import parse_report_meta
from khadbot.encounter.models import BurnWindowUse, PlayerBuild, Pull, make_ref
from khadbot.encounter.spec_roles import SpecRoles
from khadbot.encounter.store import empty_positions
from khadbot.storage import InvalidKeyError

if TYPE_CHECKING:
    from khadbot.api.night import SqlSource

PULL_CAP = 500  # pull summaries per group (report detail)
EVENT_ROW_CAP = 200
MAX_EVENT_WINDOW_MS = 30_000  # same as the analyst's query_events


class ApiError(Exception):
    """An error with a stable code; the app turns it into ``{code, message}`` with ``status``."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------


@dataclass
class ApiContext:
    """
    What the endpoints read from.

    ``lock`` serializes every use of ``data`` (``records``, ``pulls``, ``data.*``) and the cached-findings reads
    made with it, because the ``EncounterData`` LRU is not thread-safe (``data.night_key`` reads none of it).
    ``read_source`` (Postgres through a connection pool) and ``raw`` (blob reads, as ``report_meta`` and ``ordinals``
    make) need no lock, so routes that read only those don't take it.
    """

    data: EncounterData
    findings: FindingsStore
    # Where the report detail and night summary read from: the read-model tables.
    read_source: SqlSource
    raw: RawPageCache | None = None
    lock: RLock = field(default_factory=RLock)

    def report_meta(self, code: str) -> dict[str, Any] | None:
        """
        The cached report metadata (``raw/<code>/report.json``; no WCL request). None when there is no report cache,
        nothing is cached for the code, the code is no valid key, or the cached copy is not a readable JSON object.
        """
        if self.raw is None:
            return None
        try:
            return self.raw.report_meta(code)  # an unreadable copy is None there
        except InvalidKeyError:
            return None

    def report_meta_or_404(self, code: str) -> dict[str, Any]:
        """The cached report metadata (``report_meta``). Raises ``report_not_found`` when there is none."""
        meta = self.report_meta(code)
        if meta is None:
            raise ApiError(404, "report_not_found", f"Report {code} has no cached metadata.")
        return meta

    def report_start_ms(self, code: str) -> float | None:
        """
        When the report began (ms since 1970): from its cached metadata, or from the read models once that has expired.
        None when neither has it.
        """
        start = (self.report_meta(code) or {}).get("startTime")
        if isinstance(start, int | float):
            return start
        return self.read_source.start_ms(code)

    def replay_view(self, pull: Pull, began: float | None) -> ReplayView:
        """
        What the replay reads from the pull's encounter file, with the values of the day the pull was played;
        ``began`` is the report's start (``report_start_ms``), and without it they are those of now.
        """
        root = self.data.encounter_root_for(pull.encounter_id)
        day = pull_day(began, pull.start_ms) if began is not None else None
        return load_replay_view(pull.encounter_id, pull.difficulty, root, day)

    def fetched(self, code: str, fight: int) -> list[str]:
        """The fetch specs the pull's manifest names, sorted; empty without a manifest or a page cache."""
        manifest = self.raw.manifest(code, fight) if self.raw is not None else None
        return sorted(s.key for s in manifest.fetch_specs()) if manifest is not None else []

    def ordinals(self, code: str) -> dict[int, int]:
        """
        Each boss fight's ordinal within its encounter and difficulty in the whole report, from the cached report
        metadata (``report_meta``), so a loaded pull keeps the label the log search gives it. Empty when the metadata
        isn't cached or can't be read.
        """
        meta = self.report_meta(code)
        if not meta:
            return {}
        try:
            bosses = boss_pulls(code, meta)
        except Exception:  # noqa: BLE001 - labels fall back to the loaded pulls' own numbering
            return {}
        return {p.fight_id: i for _, members in group_pulls(bosses) for i, p in enumerate(members, start=1)}

    def pulls(self, code: str) -> list[Pull]:
        """The report's stored pulls in time order. Raises ``report_not_found``."""
        try:
            pulls = self.data.store.pulls(code)
        except InvalidKeyError:  # a code no store key can hold, such as "..", was never ingested
            pulls = []
        if not pulls:
            raise ApiError(404, "report_not_found", f"Report {code} has not been ingested.")
        return sorted(pulls, key=lambda p: (p.start_ms, p.fight_id))

    def records(self, code: str, fight: int) -> PullRecords:
        """Uncapped records for one pull. Raises ``report_not_found`` or ``pull_not_found``."""
        pulls = self.pulls(code)
        if not any(p.fight_id == fight for p in pulls):
            raise ApiError(404, "pull_not_found", f"Fight {fight} of report {code} has not been ingested.")
        return self.data.records(f"{code}:{fight}")


# ---------------------------------------------------------------------------
# Reports and groups
# ---------------------------------------------------------------------------

GroupKey = tuple[int, int | None]  # (encounter_id, difficulty)


class _Groupable(Protocol):
    @property
    def encounter_id(self) -> int: ...
    @property
    def difficulty(self) -> int | None: ...


def group_pulls[P: _Groupable](pulls: list[P]) -> list[tuple[GroupKey, list[P]]]:
    """Pulls (already in time order) grouped by encounter and difficulty, groups in the order first pulled."""
    groups: dict[GroupKey, list[P]] = {}
    for p in pulls:
        groups.setdefault((p.encounter_id, p.difficulty), []).append(p)
    return list(groups.items())


class _Rankable(Protocol):
    @property
    def kill(self) -> bool: ...
    @property
    def boss_pct(self) -> float | None: ...
    @property
    def boss_hp_pct(self) -> float | None: ...


def best_pull[P: _Rankable](pulls: Sequence[P]) -> P | None:
    """
    A group's best pull, from its pulls in time order: the first kill; with no kill, the wipe with the lowest fight %
    left (``boss_pct``), then the lowest boss health (``boss_hp_pct``), then the earliest. A missing figure ranks after
    any present one. None without pulls. Every best pull the API names (night summary, lookup, searches) is this one.
    """
    kill = next((p for p in pulls if p.kill), None)
    if kill is not None:
        return kill

    def key(p: P) -> tuple[float, float]:
        inf = float("inf")
        return (inf if p.boss_pct is None else p.boss_pct, inf if p.boss_hp_pct is None else p.boss_hp_pct)

    return min(pulls, key=key, default=None)  # min keeps the first of equals: the earliest pull


def boss_pulls(code: str, meta: dict[str, Any]) -> list[Pull]:
    """The boss pulls report metadata lists (trash fights are not pulls), in time order."""
    pulls, _ = parse_report_meta(code, meta)
    return sorted((p for p in pulls if p.encounter_id != 0), key=lambda p: (p.start_ms, p.fight_id))


def difficulty_name(difficulty: int | None) -> DifficultyName | None:
    return WCL_DIFFICULTY.get(difficulty) if difficulty is not None else None


# ---------------------------------------------------------------------------
# Pull views
# ---------------------------------------------------------------------------


def pull_overview(r: PullRecords, friendly: FriendlyDamageRegistry) -> PullOverview:
    """
    The pull's own facts and its uncapped lists. The digest is the analyst's, with lists cut short to fit a prompt, so
    only its uncut fields are read here.
    """
    unregistered, _ = unregistered_damage(r.annotated, r.enc, r.abilities, friendly)
    return PullOverview(
        pull_key=r.pull.pull_key,
        encounter_name=r.pull.encounter_name,
        outcome=r.digest.outcome,
        duration_ms=r.pull.duration_ms,
        phase_reached=r.digest.phase_reached,
        boss_pct=r.pull.boss_pct,
        boss_hp_pct=r.pull.boss_hp_pct,
        cutoff_ms=r.annotated.cutoff_ms,
        deaths=[
            PullDeathBrief(
                ref=d.ref,
                name=d.name,
                t_ms=d.t_ms,
                phase_id=d.phase_id,
                after_cutoff=d.after_cutoff,
                mechanic_ids=d.mechanic_ids,
            )
            for d in r.deaths
        ],
        windows=r.windows,
        unregistered=unregistered,
        coverage=r.digest.coverage,
        anomalies=r.digest.anomalies,
    )


def timeline(
    r: PullRecords,
    registries: Sequence[CooldownRegistry],
    friendly: FriendlyDamageRegistry,
    positions: pl.DataFrame | None = None,
    *,
    builds: Sequence[PlayerBuild] = (),
    roles: SpecRoles | None = None,
    specs: CooldownSpecs | None = None,
) -> PullTimeline:
    """
    The pull's markers. Cooldown markers add each cast's target, role, effect end and recipient (``cast_spans``),
    computed here from the annotated frame and the cooldown files the records were built with; so are the
    failures outside clusters, the dispels, the health each personal defensive was cast at (``health_at``), what each
    cast but a raid defensive's was up for (``cooldown_met``), and the per-second damage taken and healing
    (``friendly``, the registry the records were built with, says which damage is left out). ``positions`` (the pull's
    position table) places deaths, clusters and failures (``Places``); without it nothing is placed. ``builds``,
    ``roles`` and ``specs`` give each cast its caster's role (``caster_roles``).
    """
    key = r.pull.pull_key
    enc = r.enc
    phase_names = {p.id: p.name for p in enc.phases} if enc else {}
    mech_names = {m.id: m.name for m in enc.mechanics} if enc else {}
    window_names = {w.id: w.name for w in enc.damage_windows} if enc else {}
    burn_names = {b.id: b.name for b in enc.burn_windows} if enc else {}
    places = Places(r, empty_positions() if positions is None else positions)

    mechanics = []
    for stat in r.mechanics:
        for c in mechanic_clusters(r.annotated, stat.mechanic_id, r.actors):
            mechanics.append(
                MechanicMarker(
                    mechanic_id=stat.mechanic_id,
                    name=mech_names.get(stat.mechanic_id),
                    cluster=c.cluster,
                    t_ms=c.t_ms,
                    end_ms=c.end_ms,
                    hits=c.hits,
                    failures=c.failures,
                    failed_players=c.failed_players,
                    ref=stat.ref,
                    blame_state=c.blame_state,
                    place=places.first_hit(stat.mechanic_id, c.cluster),
                    failed_hits=places.failed_hits(stat.mechanic_id, c.cluster),
                )
            )
    mechanics.sort(key=lambda m: (m.t_ms, m.mechanic_id))
    spans = cast_spans(r.annotated, registries, r.actors)
    met = cooldown_met(r.cooldowns, spans, r.windows, r.burns, enc, r.annotated.cutoff_ms)
    holds, taunts = tank_markers(r)
    cast_roles = caster_roles([(c.spell_id, spans[c.ref].caster_id) for c in r.cooldowns], builds, roles, specs)
    personals = [c for c in r.cooldowns if c.category == "defensive" and spans[c.ref].target == "personal"]
    at_cast = health_at(
        r.annotated, [(spans[c.ref].caster_id, c.t_ms) for c in personals], DEFAULT_LIMITS.reading_age_ms
    )
    health_of = {c.ref: pct for c, pct in zip(personals, at_cast, strict=True)}
    refs = {m.mechanic_id: m.ref for m in r.mechanics}
    series = per_second(r.annotated, friendly)

    return PullTimeline(
        pull_key=key,
        duration_ms=r.pull.duration_ms,
        cutoff_ms=r.annotated.cutoff_ms,
        ref=make_ref(key, "pull"),
        phases=[
            PhaseMarker(id=s.phase_id, name=phase_names.get(s.phase_id), start_ms=s.start_ms, end_ms=s.end_ms)
            for s in r.annotated.phases
        ],
        deaths=[
            DeathMarker(
                t_ms=d.t_ms,
                name=d.name,
                after_cutoff=d.after_cutoff,
                ref=d.ref,
                personals_ready=d.personals_ready,
                place=places.player(d.actor_id, d.t_ms),
            )
            for d in r.deaths
        ],
        mechanics=mechanics,
        cooldowns=[
            CooldownMarker(
                t_ms=c.t_ms,
                spell_id=c.spell_id,
                spell=c.spell_name,
                category=c.category,
                caster=c.caster,
                ref=c.ref,
                target=spans[c.ref].target,
                role=spans[c.ref].role,
                end_ms=spans[c.ref].end_ms,
                recipient=spans[c.ref].recipient,
                reached=spans[c.ref].reached,
                caster_role=cast_roles.get(spans[c.ref].caster_id),
                health_pct=health_of.get(c.ref),
                met=met.get(c.ref),
            )
            for c in r.cooldowns
        ],
        windows=[
            WindowMarker(
                t_ms=w.t_ms,
                end_ms=w.end_ms,
                window_id=w.window_id,
                name=window_names.get(w.window_id),
                occurrence=w.occurrence,
                covered=w.covered,
                defensive_cooldowns_active=w.defensive_cooldowns_active,
                defensive_cooldowns_late=w.defensive_cooldowns_late,
                ready_unused=w.ready_unused,
                spent_before=w.spent_before,
                ref=w.ref,
            )
            for w in sorted(r.windows, key=lambda w: (w.t_ms, w.window_id))
        ],
        burns=burn_markers(r.burns, burn_names),
        failures=failure_markers(r, refs, places),
        dispels=[DispelMarker(**d._asdict()) for d in dispels(r.annotated, r.actors, r.abilities)],
        tank_holds=holds,
        taunts=taunts,
        damage_taken_per_s=series.damage_taken,
        healing_per_s=series.healing,
    )


def failure_markers(r: PullRecords, refs: dict[str, str], places: Places) -> list[FailureMarker]:
    """
    The failures outside clusters of the mechanics in ``refs`` (mechanic ID to its ``mech`` ref), in log order, each
    numbered within its mechanic as the mechanic's ``failure_rows`` number it, with the event ref of its own row and
    its place (``Places.row``).
    """
    numbers: Counter[str] = Counter()
    out = []
    for f in unclustered_failures(r.annotated, r.actors):
        if f.mechanic_id not in refs:
            continue
        numbers[f.mechanic_id] += 1
        out.append(
            FailureMarker(
                t_ms=f.t_ms,
                mechanic_id=f.mechanic_id,
                player=f.player,
                target=f.target,
                ref=refs[f.mechanic_id],
                failure=numbers[f.mechanic_id],
                event_ref=make_ref(r.pull.pull_key, "event", f.seq),
                place=places.row(f.seq),
            )
        )
    return out


# ---------------------------------------------------------------------------
# Places
# ---------------------------------------------------------------------------

# The unit whose position a row of each data type carries (docs/wcl/positions.md): the player hit on a DamageTaken
# row, the caster on a Casts row. Buffs, Debuffs and Deaths rows carry none, and a Healing row's sample may be the
# target's or the healer's, which the stored row doesn't say, so rows of those types are never placed.
_ROW_UNIT = {"DamageTaken": ("target_id", "target_instance"), "Casts": ("source_id", "source_instance")}

_FAILED_HIT_COLUMNS = (
    "seq", "t_ms", "mechanic_id", "cluster_id", "target_id", "blamed_id", "range_dist_yd", "range_pos_age_ms",
    "range_x", "range_y", "range_map_id", "blame_dist_yd", "blame_pos_age_ms", "blame_x", "blame_y", "blame_map_id",
)  # fmt: skip


def place_of(s: Sample | None) -> Place | None:
    """A sample as a ``Place`` in world yards; None without a sample or when it names no map."""
    if s is None or s.map_id is None:
        return None
    return _place(s.x, s.y, s.map_id, s.age_ms)


def _place(x: int | None, y: int | None, map_id: int | None, age_ms: int | None) -> Place | None:
    if x is None or y is None or map_id is None or age_ms is None:
        return None
    world_x, world_y = to_world(x, y)
    return Place(x=world_x, y=world_y, uimap_id=map_id, sample_age_ms=age_ms)


class Places:
    """
    Where the timeline's markers took place, from the pull's position table and the annotation; nothing measured
    again and nothing interpolated.

    A row is placed by its own position: the sample of the unit its data type carries (``_ROW_UNIT``) taken in the
    row's own millisecond, so ``sample_age_ms`` is 0. A death row carries none, so a death takes the player's latest
    sample at or before it, at most ``PLAYER_POSITION_MAX_AGE_MS`` old (the limit the position rules use). A failed
    hit judged by a ``range`` or by ``nearest_carrier`` blame also carries the distance and the charged player's
    sample annotation recorded (``range_*`` and ``blame_*`` columns, frame.py).
    """

    def __init__(self, r: PullRecords, positions: pl.DataFrame) -> None:
        frame = r.annotated.frame
        self._names = {a.actor_id: a.name for a in r.actors}
        self._key = r.pull.pull_key
        mechs = r.enc.mechanics if r.enc else []
        self._judged = {
            m.id: "range" if m.failure.range is not None else "nearest_carrier"
            for m in mechs
            if m.failure is not None
            and (
                m.failure.range is not None or (m.failure.blame is not None and m.failure.blame.by == "nearest_carrier")
            )
        }
        hits = frame.filter(is_hit() & pl.col("mechanic_id").is_not_null()).sort("seq")
        failures = frame.filter(pl.col("is_failure") & pl.col("mechanic_id").is_not_null())
        self._rows: dict[int, dict[str, Any]] = {
            row["seq"]: row
            for row in pl.concat([hits, failures.filter(~is_hit().fill_null(False))])
            .select("seq", "t_ms", "data_type", "source_id", "source_instance", "target_id", "target_instance")
            .with_columns(pl.col("data_type").cast(pl.Utf8))
            .iter_rows(named=True)
        }
        self._first: dict[tuple[str, int], int] = {}
        for seq, mech, cluster in hits.select("seq", "mechanic_id", "cluster_id").rows():
            self._first.setdefault((mech, cluster), seq)
        self._failed: dict[tuple[str, int], list[dict[str, Any]]] = {}
        for row in hits.filter(pl.col("is_failure")).select(_FAILED_HIT_COLUMNS).iter_rows(named=True):
            self._failed.setdefault((row["mechanic_id"], row["cluster_id"]), []).append(row)
        units = {row[c] for row in self._rows.values() for c in ("source_id", "target_id") if row[c] is not None}
        self._tracks = PositionTracks(positions, units | {d.actor_id for d in r.deaths})

    def row(self, seq: int) -> Place | None:
        """Where a hit or failure row took place: its own position, or None when it carries none."""
        row = self._rows.get(seq)
        unit = _ROW_UNIT.get(row["data_type"]) if row else None
        if row is None or unit is None or row[unit[0]] is None:
            return None
        return place_of(self._tracks.at((row[unit[0]], row[unit[1]]), row["t_ms"], 0))

    def player(self, actor_id: int, t_ms: int) -> Place | None:
        """A player's latest sample at or before ``t_ms``, at most ``PLAYER_POSITION_MAX_AGE_MS`` old."""
        return place_of(self._tracks.at((actor_id, None), t_ms, PLAYER_POSITION_MAX_AGE_MS))

    def first_hit(self, mechanic_id: str, cluster: int) -> Place | None:
        """Where a cluster's first hit landed."""
        seq = self._first.get((mechanic_id, cluster))
        return None if seq is None else self.row(seq)

    def failed_hits(self, mechanic_id: str, cluster: int) -> list[FailedHit]:
        """The cluster's failed hits, each placed by its own row and, under a position rule, the rule's own figures."""
        judged = self._judged.get(mechanic_id)
        out = []
        for f in self._failed.get((mechanic_id, cluster), []):
            dist: float | None = None
            blamed_place = None
            if judged == "range":
                dist = f["range_dist_yd"]
                if f["blamed_id"] is not None and f["blamed_id"] == f["target_id"]:
                    blamed_place = _place(f["range_x"], f["range_y"], f["range_map_id"], f["range_pos_age_ms"])
            elif judged == "nearest_carrier":
                dist = f["blame_dist_yd"]
                blamed_place = _place(f["blame_x"], f["blame_y"], f["blame_map_id"], f["blame_pos_age_ms"])
            out.append(
                FailedHit(
                    event_ref=make_ref(self._key, "event", f["seq"]),
                    t_ms=f["t_ms"],
                    target=self._name(f["target_id"]) or "",
                    player=self._name(f["blamed_id"]),
                    place=self.row(f["seq"]),
                    # Float32 in the frame; round so the marker holds annotation's 0.1-yard value.
                    distance_yd=round(dist, 1) if dist is not None else None,
                    blamed_place=blamed_place,
                )
            )
        return out

    def _name(self, actor_id: int | None) -> str | None:
        return self._names.get(actor_id, f"actor-{actor_id}") if actor_id is not None and actor_id >= 0 else None


def burn_markers(burns: Sequence[BurnWindowUse], names: dict[str, str]) -> list[BurnMarker]:
    """The timeline's burn-window markers, in time order, each named from the encounter file (``names`` by id)."""
    return [
        BurnMarker(
            burn_id=b.burn_id,
            name=names.get(b.burn_id),
            occurrence=b.occurrence,
            start_ms=b.start_ms,
            end_ms=b.end_ms,
            stakes=b.stakes,
            offensives_used=b.offensives_used,
            held=b.held,
            spent_before=b.spent_before,
            ref=b.ref,
        )
        for b in sorted(burns, key=lambda b: (b.start_ms, b.burn_id, b.occurrence))
    ]


def tank_markers(r: PullRecords) -> tuple[list[TankHoldMarker], list[TauntMarker]]:
    """The timeline's spans of who held each boss, per boss and then in time order, and the taunts that landed."""
    key = r.pull.pull_key
    names = {a.actor_id: a.name for a in r.actors}
    bands = boss_bands(r.annotated, r.actors)

    def name(actor_id: int) -> str:
        return names.get(actor_id, f"actor-{actor_id}")

    holds = [
        TankHoldMarker(
            npc_id=b.npc_id,
            npc_instance=b.npc_instance,
            npc=name(b.npc_id),
            player_id=b.player_id,
            player=name(b.player_id),
            start_ms=b.start_ms,
            end_ms=b.end_ms,
            start=b.start,
            swings=b.swings,
            ref=make_ref(key, "event", b.seq),
        )
        for b in sorted(bands, key=lambda b: (b.npc_id, b.npc_instance or 0, b.start_ms, b.seq))
    ]
    taunts = [
        TauntMarker(
            t_ms=t.t_ms,
            npc_id=t.npc_id,
            npc_instance=t.npc_instance,
            npc=name(t.npc_id),
            player_id=t.player_id,
            player=name(t.player_id),
            ref=make_ref(key, "event", t.seq),
        )
        for t in boss_taunts(r.annotated, {b.npc_id for b in bands})
    ]
    return holds, taunts


def check_window(t_from_ms: int, t_to_ms: int) -> None:
    """A time window a route reads rows from: in order and at most 30 s. Raises ``bad_window``."""
    if t_to_ms < t_from_ms:
        raise ApiError(400, "bad_window", "t_to_ms must not be before t_from_ms.")
    if t_to_ms - t_from_ms > MAX_EVENT_WINDOW_MS:
        raise ApiError(
            400,
            "bad_window",
            f"Window is {t_to_ms - t_from_ms:,} ms; the maximum is {MAX_EVENT_WINDOW_MS:,} ms.",
        )


def events_page(
    r: PullRecords,
    t_from_ms: int,
    t_to_ms: int,
    *,
    actor: str | None = None,
    target: str | None = None,
    ability_id: int | None = None,
    types: list[str] | None = None,
) -> EventsPage:
    """Annotated event rows in ``[t_from_ms, t_to_ms]`` (at most 30 s), filtered, in ``seq`` order, capped at 200."""
    check_window(t_from_ms, t_to_ms)
    frame = r.annotated.frame.filter(pl.col("t_ms").is_between(t_from_ms, t_to_ms))
    if actor:
        actor_id = find_actor(r, actor)
        frame = frame.filter((pl.col("source_id") == actor_id) | (pl.col("target_id") == actor_id))
    if target:
        frame = frame.filter(pl.col("target_id") == find_actor(r, target))
    if ability_id is not None:
        frame = frame.filter(pl.col("ability_id") == ability_id)
    note = None
    if types:
        present = sorted(set(frame["type"].cast(pl.Utf8).unique().to_list()))
        frame = frame.filter(pl.col("type").cast(pl.Utf8).is_in(types))
        if frame.is_empty():
            note = f"No events of those types in the window. Types present: {', '.join(present) or 'none'}."
    total = frame.height
    rows = [event_row(r, row) for row in frame.sort("seq").head(EVENT_ROW_CAP).iter_rows(named=True)]
    if total > EVENT_ROW_CAP:
        note = f"Showing the first {EVENT_ROW_CAP} of {total:,} rows; narrow the window or filter."
    return EventsPage(
        rows=rows, refs=[row["ref"] for row in rows], truncated=total > EVENT_ROW_CAP, total=total, note=note
    )


def find_actor(r: PullRecords, actor: str) -> int:
    """An actor by name (case-insensitive) or numeric ID. Raises ``unknown_actor``."""
    wanted = actor.strip()
    if wanted.lstrip("-").isdigit() and any(a.actor_id == int(wanted) for a in r.actors):
        return int(wanted)
    match = next((a for a in r.actors if a.name.casefold() == wanted.casefold()), None)
    if match is None:
        raise ApiError(400, "unknown_actor", f"No actor named {actor!r} in {r.pull.pull_key}.")
    return match.actor_id


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------


def cached_findings(ctx: ApiContext, pull: Pull) -> list[CachedFindings]:
    """The pull's cached findings, newest first, each marked stale if its events or encounter file changed."""
    stored = ctx.findings.for_pull(pull.pull_key)  # a store that holds nothing answers [] without being created
    if not stored:
        return []
    events_hash = ctx.data.store.events_hash(pull.pull_key) or ""
    current_enc = encfile_hash(
        load_encounter_view(pull.encounter_id, pull.difficulty, ctx.data.encounter_root_for(pull.encounter_id))
    )
    out = []
    for pf in stored:
        produced = pf.produced_by
        stale = findings_stale(
            produced.events_hashes.get(pull.pull_key), produced.encfile_hash, events_hash, current_enc
        )
        out.append(CachedFindings(**pf.model_dump(), stale=stale))
    return out


def findings_stale(
    produced_events_hash: str | None, produced_encfile_hash: str | None, events_hash: str, encfile_hash: str
) -> bool:
    """A findings set is stale if the pull's events changed since, or its encounter file did (when it had one)."""
    return produced_events_hash != events_hash or (
        produced_encfile_hash is not None and produced_encfile_hash != encfile_hash
    )
