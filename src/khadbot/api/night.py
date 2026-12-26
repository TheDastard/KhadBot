"""
api/night.py

The night summary and the report detail, built from per-pull inputs that ``SqlSource`` reads from the read-model
tables in Postgres (``db/queries.py``), which the process job projects from each pull's records
(``db/read_models.py``).

The night summary is deterministic aggregates over a whole report, one section per encounter and difficulty, each
with its KPIs, trend, mechanic table and a briefing built from fixed templates. Every value carries the refs it came
from. Every number in a briefing line appears in the records its refs resolve to, counting the refs themselves as
the analyst's verify step does (``analyst/verify.check_finding``): "on N of M pulls" cites N ``death`` refs and M
``pull`` refs. So a line never states a sum or a median, which no single record holds.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from khadbot.api.night_mechanics import cause_brief, night_state
from khadbot.api.schemas import (
    BestPull,
    BriefingLine,
    Coverage,
    FirstDeath,
    MostFailedMechanic,
    NightMechanic,
    NightSection,
    NightSummary,
    NightTotals,
    PullFirstDeath,
    PullSummary,
    ReportDetail,
    ReportGroup,
    TrendRow,
)
from khadbot.api.views import (
    PULL_CAP,
    ApiError,
    best_pull,
    difficulty_name,
    findings_stale,
    group_pulls,
)
from khadbot.encounter.models import make_ref

if TYPE_CHECKING:
    from psycopg_pool import ConnectionPool

    from khadbot.db.read_models import DeathRow, MechanicRow, OccurrenceRow, PlayerRow, PullRow

# ---------------------------------------------------------------------------
# Briefing templates
# ---------------------------------------------------------------------------

FIRST_DEATH_TEMPLATE = "{ability} killed the first player on {n} of {m} {pulls_word}."
MOST_FAILED_TEMPLATE = "{mechanic} was failed on {n} of {m} {pulls_word}, most on {label} ({failures} {failure_word})."
BEST_KILL_TEMPLATE = "Best pull: {label}, a kill{phase}."
BEST_WIPE_TEMPLATE = "Best pull: {label}, boss at {hp:.1f}% health{phase}."
BEST_WIPE_NO_HP_TEMPLATE = "Best pull: {label}, a wipe{phase}."
PHASE_CLAUSE = ", reached {phase}"
UNKNOWN_ABILITY = "An unknown ability"


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PullFacts:
    """
    What the report detail and night summary need from one pull: its read-model rows, as ``SqlSource`` reads them.

    The builders read the pull's fields from ``pull``, so a new ``pulls`` column reaches them with no copy here. The
    few properties below serve the API's shared helpers (``views.group_pulls``, ``views.best_pull``, ``numbered``).
    """

    pull: PullRow
    first_death: DeathRow | None  # the pull's earliest death, None without deaths
    mechanics: tuple[MechanicRow, ...]  # its mechanics with a hit or a failure, by mechanic ID

    @property
    def ref(self) -> str:
        return make_ref(self.pull.pull_key, "pull")

    @property
    def pull_key(self) -> str:
        return self.pull.pull_key

    @property
    def fight_id(self) -> int:
        return self.pull.fight_id

    @property
    def coverage(self) -> Coverage:
        return cast(Coverage, self.pull.coverage)

    @property
    def encounter_id(self) -> int:
        return self.pull.encounter_id

    @property
    def difficulty(self) -> int | None:
        return self.pull.difficulty

    @property
    def kill(self) -> bool:
        return self.pull.kill

    @property
    def boss_pct(self) -> float | None:
        return self.pull.boss_pct

    @property
    def boss_hp_pct(self) -> float | None:
        return self.pull.boss_hp_pct


@dataclass(frozen=True)
class FindingsState:
    """Whether a pull has cached findings (flagged ones left out), and whether any of them is stale."""

    available: bool
    stale: bool


def facts_from_rows(pull: PullRow, deaths: Iterable[DeathRow], mechanics: Iterable[MechanicRow]) -> PullFacts:
    """
    A pull's inputs from its read-model rows: its ``pulls`` row, and any subset of its death and mechanic rows
    that holds its first death and every mechanic with a hit or a failure.
    """
    return PullFacts(
        pull=pull,
        first_death=min(deaths, key=lambda x: x.n, default=None),
        mechanics=tuple(sorted(mechanics, key=lambda m: m.mechanic_id)),
    )


# ---------------------------------------------------------------------------
# Read models
# ---------------------------------------------------------------------------


class SqlSource:
    """
    Where the night summary and report detail read: per-pull inputs from the read-model tables and findings from
    the ``findings`` table, in Postgres. A pull that is not projected yet is not in its report, and a report with no
    projected pull is not found.

    ``pool`` defaults to the process-wide one (``db.get_pool``), opened on first use. ``queries`` answers the
    read-model queries (default ``db.queries``); the API's unit tests pass an in-memory stand-in.
    """

    def __init__(self, pool: ConnectionPool | None = None, queries: Any = None) -> None:
        self._pool = pool
        self._queries = queries

    @property
    def pool(self) -> ConnectionPool:
        if self._pool is None:
            from khadbot.db import get_pool  # hosted only: loads psycopg

            self._pool = get_pool()
        return self._pool

    @property
    def queries(self) -> Any:
        if self._queries is None:
            from khadbot.db import queries

            self._queries = queries
        return self._queries

    def title(self, code: str) -> str | None:
        with self.pool.connection() as conn:
            row = self.queries.report(conn, code)
        return row.title if row is not None else None

    def start_ms(self, code: str) -> int | None:
        """When the report began (ms since 1970); None when it isn't known."""
        with self.pool.connection() as conn:
            row = self.queries.report(conn, code)
        return row.start_time_ms if row is not None else None

    def pulls(self, code: str) -> list[PullFacts]:
        """The report's pulls in time order (start, then fight ID). Raises ``ApiError`` ``report_not_found``."""
        with self.pool.connection() as conn:
            rows = self.queries.report_rows(conn, code)
        if not rows.pulls:
            raise ApiError(404, "report_not_found", f"Report {code} has not been ingested.")
        deaths: dict[int, list[DeathRow]] = {}
        for d in rows.deaths:
            deaths.setdefault(d.fight_id, []).append(d)
        mechanics: dict[int, list[MechanicRow]] = {}
        for m in rows.mechanics:
            mechanics.setdefault(m.fight_id, []).append(m)
        return [facts_from_rows(p, deaths.get(p.fight_id, []), mechanics.get(p.fight_id, [])) for p in rows.pulls]

    def night_rows(self, code: str, fights: Sequence[int]) -> tuple[list[PlayerRow], list[OccurrenceRow]]:
        """The player and mechanic occurrence rows of ``fights``."""
        with self.pool.connection() as conn:
            players, occurrences = self.queries.night_rows(conn, code, fights)
        return players, occurrences

    def findings(self, pulls: Sequence[PullFacts]) -> dict[str, FindingsState]:
        """The cached-findings state of each of ``pulls``, by pull key."""
        with self.pool.connection() as conn:
            stored = self.queries.findings_hashes(conn, [f.pull_key for f in pulls])
        by_key = {f.pull_key: f for f in pulls}
        out = {key: FindingsState(available=False, stale=False) for key in by_key}
        for s in stored:
            f = by_key[s.pull_key]
            stale = findings_stale(s.events_hash, s.encfile_hash, f.pull.events_hash, f.pull.encfile_hash)
            out[s.pull_key] = FindingsState(available=True, stale=out[s.pull_key].stale or stale)
        return out


# ---------------------------------------------------------------------------
# Report detail
# ---------------------------------------------------------------------------


def summarize_pull(f: PullFacts, ordinal: int, night_key: str) -> PullSummary:
    """
    A pull's row in its group: the fields of what its ``pull`` ref resolves to, plus fight, ordinal, the first death
    and, when the pull's night data was worked out under ``night_key``, what ended it.
    """
    state = night_state(f.pull, night_key)
    death = f.first_death
    return PullSummary(
        cause_state=state,
        cause=cause_brief(f.pull, state),
        first_death=None if death is None else PullFirstDeath(t_ms=death.t_ms, name=death.name, ref=death.ref),
        fight=f.fight_id,
        ordinal=ordinal,
        label=f"P{ordinal}",
        outcome="kill" if f.kill else "wipe",
        duration_ms=f.pull.duration_ms,
        boss_pct=f.boss_pct,
        boss_hp_pct=f.boss_hp_pct,
        phase_reached=f.pull.phase_reached,
        deaths=f.pull.deaths,
        deaths_before_cutoff=f.pull.deaths_before_cutoff,
        coverage=f.coverage,
        anomalies=list(f.pull.anomalies),
        ref=f.ref,
    )


def numbered[P: PullFacts](members: list[P], ordinals: dict[int, int] | None) -> list[tuple[int, P]]:
    """
    A group's pulls with their ordinals: their place among every pull of the encounter and difficulty in the report
    (``ordinals``, from its cached metadata) when that names each of them, else their place among the loaded ones.
    """
    if ordinals and all(f.fight_id in ordinals for f in members):
        return [(ordinals[f.fight_id], f) for f in members]
    return list(enumerate(members, start=1))


def build_report_detail(
    source: SqlSource,
    code: str,
    night_key: Callable[[int, int | None], str],
    ordinals: dict[int, int] | None = None,
) -> ReportDetail:
    """
    The report's groups in the order first pulled, each with its pull summaries in time order. ``ordinals`` (fight to
    ordinal within its group, from the report's cached metadata) keeps each pull's label the log search's.
    ``night_key`` (encounter, difficulty) is the key a pull's night data would be worked out under now
    (``EncounterData.night_key``).
    """
    grouped = group_pulls(source.pulls(code))
    keys = {group: night_key(*group) for group, _ in grouped}
    groups = [
        ReportGroup(
            encounter_id=eid,
            encounter_name=members[0].pull.encounter_name,
            difficulty=diff,
            difficulty_name=difficulty_name(diff),
            pulls=[summarize_pull(f, i, keys[eid, diff]) for i, f in numbered(members, ordinals)[:PULL_CAP]],
            truncated=len(members) > PULL_CAP,
            total=len(members),
        )
        for (eid, diff), members in grouped
    ]
    return ReportDetail(code=code, title=source.title(code), groups=groups, truncated=False, total=len(groups))


# ---------------------------------------------------------------------------
# Section
# ---------------------------------------------------------------------------


def _first_death_key(r: PullFacts) -> tuple[int | None, str | None] | None:
    """(ability ID, name) of the pull's earliest death, or None without deaths."""
    if r.first_death is None:
        return None
    return r.first_death.killing_ability_id, r.first_death.killing_ability_name


def _best(members: list[tuple[int, PullFacts]]) -> tuple[int, PullFacts] | None:
    """The section's best pull with its ordinal, by the API's one rule (``views.best_pull``); members in time order."""
    best = best_pull([r for _, r in members])
    return next((m for m in members if m[1] is best), None)


def build_section(
    pulls: list[PullFacts], findings: dict[str, FindingsState], ordinals: dict[int, int] | None = None
) -> NightSection:
    """One section over ``pulls`` (one encounter and difficulty, in time order), labelled as ``numbered`` says."""
    members = numbered(pulls, ordinals)
    first = members[0][1]
    pull_refs = [r.ref for _, r in members]
    m = len(members)

    # --- most common first death ---
    keys = {i: _first_death_key(r) for i, r in members}
    counts = Counter(k for k in keys.values() if k is not None)
    top_key = None
    if counts:
        best_n = max(counts.values())
        top_key = next(k for k in keys.values() if k is not None and counts[k] == best_n)  # earliest pull wins ties
    first_death = None
    if top_key is not None:
        first_death = FirstDeath(
            ability_id=top_key[0],
            ability_name=top_key[1],
            pulls=counts[top_key],
            of_pulls=m,
            refs=[r.first_death.ref for i, r in members if keys[i] == top_key and r.first_death is not None],
            pull_refs=pull_refs,
        )

    # --- trend ---
    trend = [
        TrendRow(
            ordinal=i,
            label=f"P{i}",
            fight=r.fight_id,
            outcome="kill" if r.kill else "wipe",
            boss_hp_pct=0.0 if r.kill else r.boss_hp_pct,
            boss_pct=r.boss_pct,
            duration_ms=r.pull.duration_ms,
            deaths_before_cutoff=r.pull.deaths_before_cutoff,
            coverage=r.coverage,
            first_death_is_top=top_key is not None and keys[i] == top_key,
            ref=r.ref,
        )
        for i, r in members
    ]

    # --- mechanic table ---
    table: dict[str, NightMechanic] = {}
    per_pull_failures: dict[str, list[tuple[int, int, str]]] = {}  # mechanic -> [(ordinal, failures, ref)]
    for i, r in members:
        for stat in r.mechanics:
            if not (stat.hits or stat.failures):
                continue
            row = table.setdefault(
                stat.mechanic_id,
                NightMechanic(
                    mechanic_id=stat.mechanic_id,
                    name=stat.name if stat.name is not None else stat.mechanic_id,
                    failures=0,
                    hits=0,
                    damage_taken=0,
                    pulls_affected=0,
                    refs=[],
                ),
            )
            row.failures += stat.failures
            row.hits += stat.hits
            row.damage_taken += stat.damage_taken
            row.pulls_affected += 1
            row.refs.append(stat.ref)
            if stat.failures:
                per_pull_failures.setdefault(stat.mechanic_id, []).append((i, stat.failures, stat.ref))
    mechanics = sorted(table.values(), key=lambda x: (-x.failures, -x.damage_taken, x.mechanic_id))

    most_failed = None
    top_mech = next((x for x in mechanics if x.failures), None)
    if top_mech is not None:
        failed = per_pull_failures[top_mech.mechanic_id]
        most_failed = MostFailedMechanic(
            mechanic_id=top_mech.mechanic_id,
            name=top_mech.name,
            failures=top_mech.failures,
            pulls_failed=len(failed),
            refs=[ref for _, _, ref in failed],
        )

    # --- best pull ---
    best = None
    if (picked := _best(members)) is not None:
        i, r = picked
        best = BestPull(
            fight=r.fight_id,
            ordinal=i,
            label=f"P{i}",
            outcome="kill" if r.kill else "wipe",
            boss_hp_pct=r.boss_hp_pct,
            boss_pct=r.boss_pct,
            phase_reached=r.pull.phase_reached,
            phase_name=r.pull.phase_name,
            ref=r.ref,
        )

    # --- findings ---
    states = [findings[r.pull_key] for _, r in members]

    coverages = {r.coverage for _, r in members}
    coverage = "none" if not first.pull.has_encounter_file else ("partial" if "partial" in coverages else "full")
    kills = sum(1 for _, r in members if r.kill)
    return NightSection(
        encounter_id=first.encounter_id,
        encounter_name=first.pull.encounter_name,
        difficulty=first.difficulty,
        difficulty_name=difficulty_name(first.difficulty),
        coverage=coverage,
        pulls=m,
        kills=kills,
        wipes=m - kills,
        best_pull=best,
        most_failed_mechanic=most_failed,
        most_common_first_death=first_death,
        trend=trend,
        mechanics=mechanics,
        findings_available=sum(1 for s in states if s.available),
        findings_stale=sum(1 for s in states if s.stale),
        briefing=briefing(first_death, most_failed, per_pull_failures, best, pull_refs),
    )


# ---------------------------------------------------------------------------
# Briefing
# ---------------------------------------------------------------------------


def _plural(n: int, word: str) -> str:
    return word if n == 1 else f"{word}s"


def briefing(
    first_death: FirstDeath | None,
    most_failed: MostFailedMechanic | None,
    per_pull_failures: dict[str, list[tuple[int, int, str]]],
    best: BestPull | None,
    pull_refs: list[str],
) -> list[BriefingLine]:
    """The section's template lines in fixed order; a line whose value is missing is skipped."""
    lines: list[BriefingLine] = []
    m = len(pull_refs)
    if first_death is not None:
        ability = first_death.ability_name or (
            f"Ability {first_death.ability_id}" if first_death.ability_id else UNKNOWN_ABILITY
        )
        text = FIRST_DEATH_TEMPLATE.format(ability=ability, n=first_death.pulls, m=m, pulls_word=_plural(m, "pull"))
        lines.append(BriefingLine(kind="first_death", text=text, refs=[*first_death.refs, *pull_refs]))
    if most_failed is not None:
        failed = per_pull_failures[most_failed.mechanic_id]
        ordinal, failures, ref = max(failed, key=lambda f: (f[1], -f[0]))  # most failures; earlier pull on ties
        text = MOST_FAILED_TEMPLATE.format(
            mechanic=most_failed.name,
            n=most_failed.pulls_failed,
            m=m,
            pulls_word=_plural(m, "pull"),
            label=f"P{ordinal}",
            failures=failures,
            failure_word=_plural(failures, "failure"),
        )
        # The worst pull's mech ref holds its failure count; the other pulls' refs make up the N.
        lines.append(BriefingLine(kind="most_failed_mechanic", text=text, refs=[*most_failed.refs, *pull_refs]))
    if best is not None:
        phase_text = best.phase_name or best.phase_reached
        phase = PHASE_CLAUSE.format(phase=phase_text) if phase_text else ""
        if best.outcome == "kill":
            text = BEST_KILL_TEMPLATE.format(label=best.label, phase=phase)
        elif best.boss_hp_pct is not None:
            text = BEST_WIPE_TEMPLATE.format(label=best.label, hp=best.boss_hp_pct, phase=phase)
        else:
            text = BEST_WIPE_NO_HP_TEMPLATE.format(label=best.label, phase=phase)
        lines.append(BriefingLine(kind="best_pull", text=text, refs=[best.ref]))
    return lines


# ---------------------------------------------------------------------------
# Night
# ---------------------------------------------------------------------------


def build_night(source: SqlSource, code: str, ordinals: dict[int, int] | None = None) -> NightSummary:
    pulls = source.pulls(code)
    findings = source.findings(pulls)
    kills = sum(1 for p in pulls if p.kill)
    return NightSummary(
        code=code,
        title=source.title(code),
        totals=NightTotals(
            pulls=len(pulls), kills=kills, wipes=len(pulls) - kills, duration_ms=sum(p.pull.duration_ms for p in pulls)
        ),
        sections=[build_section(members, findings, ordinals) for _, members in group_pulls(pulls)],
    )
