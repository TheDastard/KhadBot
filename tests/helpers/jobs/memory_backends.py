"""
tests/helpers/jobs/memory_backends.py

In-memory stand-ins for the hosted ``jobs`` stores, for unit tests only: the ``jobs`` table (``MemoryJobBackend``),
the WCL budget row (``MemoryBudgetBackend``), the ``watches`` table (``MemoryWatchBackend``), the usage ledger
(``MemoryUsageLedger``), the workers' heartbeat rows (``MemoryWorkerStore``) and the row prune's deletes
(``MemoryPruneStore``). The state rules stay in ``khadbot.jobs`` and run unchanged over these; each backend only keeps
rows in a dict and answers the same queries as its Postgres counterpart. The contract suites in
``tests/helpers/jobs/*_contract.py`` run against both, so a difference from Postgres fails a test.

Like Postgres, an insert of a key that already exists raises (``DuplicateKeyError``), and the ``watches`` table holds
one active watch per report. Memory transactions do not roll back; no store rule raises after it writes.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Collection, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime
from typing import Any

from helpers.auth.memory_store import MemoryAuthStore
from helpers.memory_tables import DuplicateKeyError
from khadbot.jobs.budget import BudgetState
from khadbot.jobs.budget_store import BudgetTx
from khadbot.jobs.health import WorkerRecord
from khadbot.jobs.status import JobKind, JobRecord, JobState, JobTx
from khadbot.jobs.usage import NO_KEY, GroupBy, UsageEntry, UsageKind, UsageTotal
from khadbot.jobs.watch_store import WatchRecord, WatchStore, WatchTx

# ---------------------------------------------------------------------------
# jobs
# ---------------------------------------------------------------------------


class MemoryJobBackend:
    """The ``jobs`` table in a dict, with the same queries and announcements as ``PostgresJobBackend``."""

    def __init__(self) -> None:
        self.rows: dict[str, JobRecord] = {}
        self._lock = threading.RLock()
        self._subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[str]]] = []

    @contextmanager
    def transaction(self, *, job_id: str | None = None, report: str | None = None) -> Iterator[JobTx]:
        with self._lock:
            yield _MemoryJobTx(self)

    def cancel_requested(self, job_id: str) -> bool:
        with self._lock:
            rec = self.rows.get(job_id)
            return rec is not None and rec.cancel_requested

    @asynccontextmanager
    async def listen(self) -> AsyncIterator[AsyncIterator[str]]:
        queue: asyncio.Queue[str] = asyncio.Queue()
        entry = (asyncio.get_running_loop(), queue)
        self._subscribers.append(entry)

        async def events() -> AsyncIterator[str]:
            while True:
                yield await queue.get()

        try:
            yield events()
        finally:
            self._subscribers.remove(entry)

    def announce(self, job_id: str) -> None:
        for loop, queue in list(self._subscribers):
            loop.call_soon_threadsafe(queue.put_nowait, job_id)


class _MemoryJobTx:
    def __init__(self, backend: MemoryJobBackend) -> None:
        self._backend = backend

    def _active(self, kind: JobKind, **match: str) -> list[JobRecord]:
        rows = [
            r
            for r in self._backend.rows.values()
            if r.kind is kind and r.active and all(getattr(r, k) == v for k, v in match.items())
        ]
        return sorted(rows, key=lambda r: r.created_at)

    def load(self, job_id: str) -> JobRecord | None:
        return self._backend.rows.get(job_id)

    def insert(self, rec: JobRecord) -> None:
        if rec.id in self._backend.rows:
            raise DuplicateKeyError(rec.id)
        self._backend.rows[rec.id] = rec
        self._backend.announce(rec.id)

    def save(self, rec: JobRecord) -> None:
        if rec.id in self._backend.rows:  # an UPDATE of a missing row changes nothing
            self._backend.rows[rec.id] = rec
        self._backend.announce(rec.id)

    def active_ingests(self, report_code: str) -> list[JobRecord]:
        return self._active(JobKind.INGEST, report_code=report_code)

    def active_visitor_ingests(self) -> int:
        return sum(1 for r in self._active(JobKind.INGEST) if r.requested_by is None and r.spec.get("visitor") is True)

    def active_reviews(self, pull_key: str) -> list[JobRecord]:
        return self._active(JobKind.REVIEW, pull_key=pull_key)

    def reviews_since(self, user_id: str, since: datetime) -> list[datetime]:
        return sorted(
            r.created_at
            for r in self._backend.rows.values()
            if r.kind is JobKind.REVIEW
            and r.requested_by == user_id
            and r.created_at >= since
            and r.state is not JobState.FAILED
            and (r.state is not JobState.CANCELLED or r.started_at is not None)
        )

    def active_process(self, report_code: str) -> list[JobRecord]:
        return self._active(JobKind.PROCESS, report_code=report_code)

    def children(self, parent_id: str) -> list[JobRecord]:
        rows = [r for r in self._backend.rows.values() if r.parent_id == parent_id]
        return sorted(rows, key=lambda r: r.created_at)


# ---------------------------------------------------------------------------
# WCL budget
# ---------------------------------------------------------------------------


class MemoryBudgetBackend:
    """The budget state in memory, one writer at a time. ``guilds`` maps report codes to WCL guild IDs."""

    def __init__(self, guilds: dict[str, str] | None = None) -> None:
        self.state: BudgetState | None = None
        self.guilds = dict(guilds or {})
        self._lock = threading.RLock()

    @contextmanager
    def transaction(self) -> Iterator[BudgetTx]:
        with self._lock:
            yield _MemoryBudgetTx(self)

    def guild_of(self, report_code: str) -> str | None:
        return self.guilds.get(report_code)


class _MemoryBudgetTx:
    def __init__(self, backend: MemoryBudgetBackend) -> None:
        self._backend = backend

    def load(self) -> BudgetState | None:
        return self._backend.state

    def save(self, state: BudgetState) -> None:
        self._backend.state = state


# ---------------------------------------------------------------------------
# watches
# ---------------------------------------------------------------------------


class MemoryWatchBackend:
    """The ``watches`` table in a dict, with the same queries as ``PostgresWatchBackend``."""

    def __init__(self) -> None:
        self.rows: dict[str, WatchRecord] = {}
        self._lock = threading.RLock()

    @contextmanager
    def transaction(
        self, *, report: str | None = None, watch_id: str | None = None, user: str | None = None
    ) -> Iterator[WatchTx]:
        with self._lock:
            yield _MemoryWatchTx(self)


class _MemoryWatchTx:
    def __init__(self, backend: MemoryWatchBackend) -> None:
        self._rows = backend.rows

    def load(self, watch_id: str) -> WatchRecord | None:
        return self._rows.get(watch_id)

    def insert(self, rec: WatchRecord) -> None:
        if rec.id in self._rows:
            raise DuplicateKeyError(rec.id)
        if rec.active and self.active_for(rec.report_code) is not None:  # the watches_one_active index
            raise DuplicateKeyError(rec.report_code)
        self._rows[rec.id] = rec

    def save(self, rec: WatchRecord) -> None:
        if rec.id in self._rows:  # an UPDATE of a missing row changes nothing
            self._rows[rec.id] = rec

    def active_for(self, report_code: str) -> WatchRecord | None:
        return next((r for r in self._rows.values() if r.report_code == report_code and r.active), None)

    def latest_for(self, report_code: str, user_id: str) -> WatchRecord | None:
        rows = [r for r in self._rows.values() if r.report_code == report_code and r.user_id == user_id]
        return max(rows, key=lambda r: r.started_at, default=None)

    def active_of(self, user_id: str) -> list[WatchRecord]:
        rows = [r for r in self._rows.values() if r.user_id == user_id and r.active]
        return sorted(rows, key=lambda r: r.started_at, reverse=True)


def memory_watch_store() -> WatchStore:
    """A ``WatchStore`` over a fresh ``MemoryWatchBackend``: what ``JobQueue`` takes in a unit test."""
    return WatchStore(MemoryWatchBackend())


# ---------------------------------------------------------------------------
# Usage ledger
# ---------------------------------------------------------------------------


class MemoryUsageLedger:
    """The ledger in memory. ``guilds`` maps report codes to WCL guild IDs, as ``reports.guild_id`` does."""

    def __init__(self, guilds: dict[str, int] | None = None) -> None:
        self.entries: list[UsageEntry] = []
        self.guilds = dict(guilds or {})
        self._lock = threading.Lock()

    def record(self, entry: UsageEntry) -> bool:
        if entry.guild_id is None and entry.report_code in self.guilds:
            entry = entry.model_copy(update={"guild_id": self.guilds[entry.report_code]})
        with self._lock:
            if entry.kind is UsageKind.WCL and entry.job_id is not None:
                same = (entry.job_id, entry.run)
                if any(e.kind is UsageKind.WCL and (e.job_id, e.run) == same for e in self.entries):
                    return False
            self.entries.append(entry)
        return True

    def totals(self, since: datetime, by: GroupBy) -> list[UsageTotal]:
        groups: dict[str, list[UsageEntry]] = {}
        with self._lock:
            rows = [e for e in self.entries if e.at >= since]
        for e in rows:
            if by == "kind":
                key = e.kind.value
            elif by == "user":
                key = e.user_id or NO_KEY
            else:
                key = str(e.guild_id) if e.guild_id is not None else NO_KEY
            groups.setdefault(key, []).append(e)
        out = [
            UsageTotal(
                key=key,
                calls=len(es),
                wcl_points=sum(e.wcl_points or 0.0 for e in es),
                input_tokens=sum(e.input_tokens or 0 for e in es),
                cached_input_tokens=sum(e.cached_input_tokens or 0 for e in es),
                output_tokens=sum(e.output_tokens or 0 for e in es),
                cost_usd=sum(e.cost_usd or 0.0 for e in es),
            )
            for key, es in groups.items()
        ]
        return sorted(out, key=lambda t: (-t.cost_usd, -t.wcl_points, t.key))


# ---------------------------------------------------------------------------
# Worker heartbeats
# ---------------------------------------------------------------------------


class MemoryWorkerStore:
    """The ``worker_heartbeats`` table, as ``db.PostgresWorkerStore``."""

    def __init__(self) -> None:
        self.rows: dict[str, WorkerRecord] = {}

    def upsert(self, record: WorkerRecord) -> None:
        self.rows[record.id] = record

    def remove(self, worker_id: str) -> None:
        self.rows.pop(worker_id, None)

    def list_rows(self) -> list[dict[str, Any]]:
        ordered = sorted(self.rows.values(), key=lambda r: r.id)
        ordered.sort(key=lambda r: r.last_seen_at, reverse=True)
        return [r.model_dump() for r in ordered]


# ---------------------------------------------------------------------------
# Row prune
# ---------------------------------------------------------------------------


def _ended(rec: JobRecord) -> datetime:
    return rec.finished_at or rec.updated_at


class MemoryPruneStore:
    """
    The prune's deletes over a ``MemoryJobBackend``, a ``MemoryAuthStore`` and a ``MemoryWorkerStore``, as
    ``db.PostgresPruneStore``. ``pulls`` stands in for the read-model ``pulls`` rows: (report, fight) -> when the row
    was projected; ``gone`` for the ``reports`` rows' ``gone_at`` (a report with a pull and no entry is not gone).
    """

    def __init__(self, jobs: MemoryJobBackend, auth: MemoryAuthStore, workers: MemoryWorkerStore | None = None) -> None:
        self.jobs = jobs
        self.auth = auth
        self.workers = workers or MemoryWorkerStore()
        self.pulls: dict[tuple[str, int], datetime] = {}
        self.gone: dict[str, datetime] = {}

    def delete_finished_jobs(self, before: datetime) -> int:
        with self.jobs.transaction():
            rows = self.jobs.rows

            def old(rec: JobRecord) -> bool:
                return not rec.active and _ended(rec) < before

            doomed = [
                rec.id
                for rec in rows.values()
                if old(rec)
                and all(old(child) for child in rows.values() if child.parent_id == rec.id)
                and not (rec.parent_id in rows and rows[rec.parent_id].active)
            ]
            for job_id in doomed:
                del rows[job_id]
            return len(doomed)

    def delete_expired_sessions(self, now: datetime) -> int:
        expired = [h for h, s in self.auth.sessions.items() if s.expires_at <= now]
        for id_hash in expired:
            del self.auth.sessions[id_hash]
        return len(expired)

    def delete_expired_login_states(self, now: datetime) -> int:
        expired = [h for h, s in self.auth.login_states.items() if s.expires_at <= now]
        for state_hash in expired:
            del self.auth.login_states[state_hash]
        return len(expired)

    def delete_unseen_workers(self, before: datetime) -> int:
        unseen = [worker_id for worker_id, r in self.workers.rows.items() if r.last_seen_at < before]
        for worker_id in unseen:
            del self.workers.rows[worker_id]
        return len(unseen)

    def pull_reports(self) -> list[str]:
        return sorted({code for code, _ in self.pulls})

    def delete_left_pulls(self, report_code: str, fight_ids: Collection[int], listed_at: datetime) -> int:
        left = [
            key
            for key, projected_at in self.pulls.items()
            if key[0] == report_code and key[1] not in fight_ids and projected_at < listed_at
        ]
        for key in left:
            del self.pulls[key]
        return len(left)

    def mark_report_gone(self, report_code: str, at: datetime) -> bool:
        if report_code not in self.pull_reports() or report_code in self.gone:
            return False
        self.gone[report_code] = at
        return True

    def gone_reports(self) -> list[tuple[str, datetime]]:
        return sorted(self.gone.items())

    def clear_report_gone(self, report_code: str, gone_at: datetime) -> bool:
        if self.gone.get(report_code) != gone_at:
            return False
        del self.gone[report_code]
        return True

    def delete_gone_report(self, report_code: str, gone_at: datetime) -> int:
        if self.gone.get(report_code) != gone_at:
            return 0
        del self.gone[report_code]
        for key in [k for k in self.pulls if k[0] == report_code]:
            del self.pulls[key]
        return 1
