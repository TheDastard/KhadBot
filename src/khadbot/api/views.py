"""
api/views.py

Pure builders behind the read endpoints: the cached report metadata (``ApiContext.report_meta``), a report's boss
pulls (``boss_pulls``) and their grouping, the pull digest and timeline, capped event rows and cached findings with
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

from khadbot.api.schemas import (
    BurnMarker,
    CachedFindings,
    CooldownMarker,
    DeathMarker,
    DifficultyName,
    DispelMarker,
    EventsPage,
    FailureMarker,
    MechanicMarker,
    PhaseMarker,
    PullTimeline,
    WindowMarker,
)
from khadbot.encounter.analysis.cooldowns import cast_spans
from khadbot.encounter.analysis.dispels import dispels
from khadbot.encounter.analysis.mechanics import mechanic_clusters, unclustered_failures
from khadbot.encounter.analysis.per_second import per_second
from khadbot.encounter.config_files import (
    WCL_DIFFICULTY,
    CooldownRegistry,
    FriendlyDamageRegistry,
    encfile_hash,
    load_encounter_view,
)
from khadbot.encounter.digest import PullRecords
from khadbot.encounter.evidence import EncounterData, event_row
from khadbot.encounter.findings import FindingsStore
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.ingest.normalize import parse_report_meta
from khadbot.encounter.models import BurnWindowUse, Pull, PullDigest, make_ref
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
    made with it, because the ``EncounterData`` LRU is not thread-safe. ``read_source`` (Postgres through a
    connection pool) and ``raw`` (blob reads, as ``report_meta`` and ``ordinals`` make) need no lock, so routes that read
    only those don't take it.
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


def full_digest(r: PullRecords) -> PullDigest:
    """
    The digest with its capped lists replaced by every record (``?full=true``): every death, mechanic, cooldown cast
    of each category, damage window and burn window, in time order (deaths and mechanics in the digest's own order).
    """
    mechanics = sorted(r.mechanics, key=lambda m: (-m.failures, -m.damage_taken))
    return r.digest.model_copy(
        update={
            "deaths": sorted(r.deaths, key=lambda d: (d.after_cutoff, d.t_ms)),
            "mechanics": mechanics,
            "defensive_cooldowns": [c for c in r.cooldowns if c.category == "defensive"],
            "offensive_cooldowns": [c for c in r.cooldowns if c.category == "offensive"],
            "utility_cooldowns": [c for c in r.cooldowns if c.category == "utility"],
            "coverage_windows": list(r.windows),
            "burn_windows": list(r.burns),
        }
    )


def timeline(r: PullRecords, registries: Sequence[CooldownRegistry], friendly: FriendlyDamageRegistry) -> PullTimeline:
    """
    The pull's markers. Cooldown markers add each cast's target, role, effect end and recipient (``cast_spans``),
    computed here from the annotated frame and the cooldown files the records were built with; so are the
    failures outside clusters, the dispels and the per-second damage taken and healing (``friendly``, the registry
    the records were built with, says which damage is left out).
    """
    key = r.pull.pull_key
    enc = r.enc
    phase_names = {p.id: p.name for p in enc.phases} if enc else {}
    mech_names = {m.id: m.name for m in enc.mechanics} if enc else {}
    window_names = {w.id: w.name for w in enc.damage_windows} if enc else {}
    burn_names = {b.id: b.name for b in enc.burn_windows} if enc else {}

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
                )
            )
    mechanics.sort(key=lambda m: (m.t_ms, m.mechanic_id))
    spans = cast_spans(r.annotated, registries, r.actors)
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
                t_ms=d.t_ms, name=d.name, after_cutoff=d.after_cutoff, ref=d.ref, personals_ready=d.personals_ready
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
        failures=failure_markers(r, refs),
        dispels=[DispelMarker(**d._asdict()) for d in dispels(r.annotated, r.actors, r.abilities)],
        damage_taken_per_s=series.damage_taken,
        healing_per_s=series.healing,
    )


def failure_markers(r: PullRecords, refs: dict[str, str]) -> list[FailureMarker]:
    """
    The failures outside clusters of the mechanics in ``refs`` (mechanic ID to its ``mech`` ref), in log order, each
    numbered within its mechanic as the mechanic's ``failure_rows`` number it, with the event ref of its own row.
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
            )
        )
    return out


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


def events_page(
    r: PullRecords,
    t_from_ms: int,
    t_to_ms: int,
    *,
    actor: str | None = None,
    ability_id: int | None = None,
    types: list[str] | None = None,
) -> EventsPage:
    """Annotated event rows in ``[t_from_ms, t_to_ms]`` (at most 30 s), filtered, in ``seq`` order, capped at 200."""
    if t_to_ms < t_from_ms:
        raise ApiError(400, "bad_window", "t_to_ms must not be before t_from_ms.")
    if t_to_ms - t_from_ms > MAX_EVENT_WINDOW_MS:
        raise ApiError(
            400,
            "bad_window",
            f"Window is {t_to_ms - t_from_ms:,} ms; the maximum is {MAX_EVENT_WINDOW_MS:,} ms.",
        )
    frame = r.annotated.frame.filter(pl.col("t_ms").is_between(t_from_ms, t_to_ms))
    if actor:
        actor_id = _actor_id(r, actor)
        frame = frame.filter((pl.col("source_id") == actor_id) | (pl.col("target_id") == actor_id))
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


def _actor_id(r: PullRecords, actor: str) -> int:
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
    current_enc = encfile_hash(load_encounter_view(pull.encounter_id, pull.difficulty, ctx.data.enc_root))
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
