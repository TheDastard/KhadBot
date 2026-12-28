"""
jobs/queue.py

The hosted job queue: a procrastinate app on the same Postgres, with a task per job kind on the ``ingest``,
``process`` and ``review`` queues. A task wraps the job function in ``jobs/run.py``; it adds what the CLI does not
need: the ``jobs`` row (``status``), progress and cancellation (``reporting``), typed failures and retries
(``failures``).

Rules the queue keeps:

- A job payload is the ``jobs`` row's ID. The spec, with a user ID and never a token, is in the row.
- One ingest runs per report. An ingest request returns the queued or running ingest that already covers it (one asked
  to cancel covers nothing); a procrastinate lock on the report code also stops two from running at once, and a
  queueing lock on the report and the request stops two identical ones from waiting.
- An ingest only fetches raw pages; it enqueues a ``ProcessPull`` for every pull it left ready (newly fetched or
  already cached), and finishes with them. The process job normalizes the pull and builds its records.
- Only WCL rate limits, network errors and a sign-in that could not be renewed are retried, with backoff. Anything
  else fails the job once with a typed code.
- A review (``enqueue_review``) is a ``review`` queue job that checks the user's rolling quota and returns an identical
  queued or running review (not one asked to cancel) instead of a second one; its model calls are written to the
  usage ledger, also when it was cancelled.
- A backfill's process jobs are queued at a lower priority than every other job (``enqueue_backfill``), once per pull.
- A live report watch (``jobs/watch.py``) polls on the ``watch`` queue: one task run is one poll, and it queues the
  next one. The ingests it queues carry ``live``, which lets them use the budget's headroom.
- The records cleanup (``jobs/retention.py``) runs on the ``process`` queue on a schedule any worker registers. So
  does the row prune (``jobs/prune.py``): old finished ``jobs`` rows, procrastinate's own old finished jobs (what its
  ``builtin:remove_old_jobs`` task runs), and expired sessions and sign-in states.
- Cancelling a queued job drops it; cancelling a running one stops an ingest at the next page boundary and a review
  before its next model call (``jobs/run.py``), with no findings cached. A cancelled ingest waiting for WCL points
  leaves the budget's line at once, so the jobs behind it move up.
- With a WCL budget (``jobs/budget_store.py``), an online ingest reserves its estimated points when a worker picks it
  up and settles to its measured spend when it ends: 0 when it ended before its first WCL request, the estimate when
  it reached WCL but could not measure. One that can't reserve goes to ``waiting_budget`` and is queued
  again when points free up, or at its next recheck time.
- A signed-out visitor's ingest that has not started within ``VISITOR_JOB_TTL`` of being queued fails as ``expired``
  when a worker picks it up, and gives up its place in the budget's line. While it waits for points its recheck is
  never later than that deadline, so it expires on time. Once started it runs to the end.
- An ingest's measured WCL points are written to the usage ledger (``jobs/usage.py``) when it settles, the same figure
  the budget settles to, also when it failed or was cancelled after it started fetching. Each run that spent points
  writes its own row, numbered by the job's ``attempts``, a run the queue retries included. Every job logs with its
  job, user, report and request IDs as context: the request ID is the one of the API request that queued it (or its
  parent ingest).
- Each run of a job logs one ``job.start`` when a worker picks it up and exactly one ``job.finish`` however it ends
  (``outcome``: done, failed, retrying, cancelled, interrupted, waiting_budget, gone, expired, awaiting_children), before any
  exception leaves the task. A run that ends normally takes its outcome and error code from the row it left, so an
  ingest whose pulls all failed logs ``failed`` (``pulls_failed``). An ingest still waiting for its process jobs logs
  ``awaiting_children``; the store logs its final state as ``job.settled`` when they finish (``jobs/status.py``).
  procrastinate's own line for a failed run keeps its text but loses the traceback, which ``job.finish`` carries.

This module needs the ``hosted`` dependency group; nothing in local mode imports it.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import signal
import time
import uuid
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import procrastinate
from procrastinate import exceptions as procrastinate_exceptions
from procrastinate.jobs import Status as QueueStatus
from procrastinate.retry import RetryDecision, RetryStrategy
from pydantic import TypeAdapter

from khadbot.config import DatabaseConfig, QueueConfig, RetentionConfig, WatchConfig
from khadbot.encounter.ingest.normalize import parse_report_meta
from khadbot.encounter.ingest.pipeline import estimate_replay_points
from khadbot.encounter.models import IngestResult
from khadbot.jobs import budget as budget_policy
from khadbot.jobs.backfill import BACKFILL_PRIORITY
from khadbot.jobs.budget import Admission, Ask
from khadbot.jobs.failures import ErrorCode, classify
from khadbot.jobs.progress import JobCancelled
from khadbot.jobs.prune import PruneResult, PruneStore, prune_rows
from khadbot.jobs.reporting import CancelFlag, CancellingRawCache, ProgressWriter
from khadbot.jobs.retention import CleanupResult, CleanupSources, cleanup_records
from khadbot.jobs.reviews import REVIEW_WINDOW, ReviewQuota, quota_from
from khadbot.jobs.run import JobContext, TransientJobError, default_token_resolver, run_job
from khadbot.jobs.specs import IngestReport, JobSpec, ProcessPull, ReviewPull, UserAuth
from khadbot.jobs.status import JobKind, JobRecord, JobState, JobStore, NewJob, PostgresJobBackend, covering_ingest
from khadbot.jobs.usage import UsageLedger, record_wcl_points
from khadbot.jobs.watch import WatchService
from khadbot.jobs.watch_store import PostgresWatchBackend, WatchRecord, WatchStore
from khadbot.logging_setup import log_context

if TYPE_CHECKING:
    from psycopg_pool import ConnectionPool

    from khadbot.encounter.ingest.fetch import RawPageCache
    from khadbot.jobs.budget_store import BudgetManager

logger = logging.getLogger(__name__)

_SPEC: TypeAdapter[JobSpec] = TypeAdapter(JobSpec)

QUEUE_NAMES = {JobKind.INGEST: "ingest", JobKind.PROCESS: "process", JobKind.REVIEW: "review"}
CLEANUP_TASK = "khadbot.cleanup_records"
PRUNE_TASK = "khadbot.prune_rows"
WATCH_QUEUE = "watch"
WATCH_TASK = "khadbot.watch_report"
TASK_NAMES = {
    JobKind.INGEST: "khadbot.ingest_report",
    JobKind.PROCESS: "khadbot.process_pull",
    JobKind.REVIEW: "khadbot.review_pull",
}
_JOB_TASKS = frozenset(TASK_NAMES.values())

VISITOR_JOB_TTL = timedelta(hours=1)  # how long a visitor's ingest may wait to start before it expires

# ---------------------------------------------------------------------------
# Retry
# ---------------------------------------------------------------------------


class RetryAfterStrategy(RetryStrategy):
    """The exponential backoff, but never sooner than the wait the service asked for (``retry_after_s``)."""

    def get_retry_decision(self, *, exception: BaseException, job: Any) -> RetryDecision | None:
        decision = super().get_retry_decision(exception=exception, job=job)
        hint = getattr(exception, "retry_after_s", None)
        if decision is None or hint is None:
            return decision
        floor = datetime.now(UTC) + timedelta(seconds=hint)
        if decision.retry_at is None or decision.retry_at < floor:
            decision.retry_at = floor
        return decision


# ---------------------------------------------------------------------------
# Job lifecycle log lines
# ---------------------------------------------------------------------------

_PROCRASTINATE_FAILURES = frozenset({"job_error", "job_error_retry", "job_aborted", "job_aborted_retry"})


class _DropFailureTraceback(logging.Filter):
    """
    Keep procrastinate's "Job ... ended with status: Error" lines but drop their traceback: the worker's own
    ``job.finish`` line logs the failure once, with the job's context and its typed error code.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(record, "action", None) in _PROCRASTINATE_FAILURES:
            record.exc_info = None
            record.exc_text = None
        return True


def _quiet_procrastinate_failures() -> None:
    """Install ``_DropFailureTraceback`` on procrastinate's worker logger, once per process."""
    worker_logger = logging.getLogger("procrastinate.worker")
    if not any(isinstance(f, _DropFailureTraceback) for f in worker_logger.filters):
        worker_logger.addFilter(_DropFailureTraceback())


_FINISH_LEVELS = {"failed": logging.ERROR, "retrying": logging.WARNING, "interrupted": logging.WARNING}


@dataclass
class _Run:
    """One run of a job, as its ``job.start`` and ``job.finish`` lines describe it. The task body sets the outcome."""

    job_id: str
    job_kind: str | None
    queue: str | None
    attempt: int
    started: float = field(default_factory=time.monotonic)
    outcome: str | None = None
    error_code: str | None = None
    points: float | None = None

    def end(self, outcome: str, error_code: str | None = None) -> None:
        self.outcome, self.error_code = outcome, error_code

    def end_as(self, row: JobRecord | None) -> None:
        """
        End a run that returned normally with what its row says: its final state and error code, or
        ``awaiting_children`` while an ingest waits for its process jobs. No row (deleted meanwhile) leaves ``done``.
        """
        if row is None:
            return
        if row.active:
            self.end("awaiting_children")
        else:
            self.end(row.state.value, row.error_code if row.state is not JobState.DONE else None)

    def _fields(self, event: str) -> dict[str, object]:
        return {"event": event, "job_kind": self.job_kind, "queue": self.queue, "attempt": self.attempt}

    def log_start(self) -> None:
        logger.info("Job %s started (attempt %d)", self.job_id, self.attempt, extra=self._fields("job.start"))

    def log_finish(self, exc: BaseException | None = None) -> None:
        """Write the run's one ``job.finish``. An exception the task body did not classify counts as a failure."""
        if self.outcome is None:
            if exc is None:
                self.end("done")
            elif isinstance(exc, asyncio.CancelledError):
                self.end("interrupted", ErrorCode.INTERRUPTED)
            else:
                self.end("failed", classify(exc).code if isinstance(exc, Exception) else ErrorCode.INTERNAL)
        outcome = self.outcome or "failed"
        logger.log(
            _FINISH_LEVELS.get(outcome, logging.INFO),
            "Job %s finished: %s%s",
            self.job_id,
            outcome,
            f" ({self.error_code})" if self.error_code else "",
            exc_info=exc if outcome == "failed" else None,
            extra={
                **self._fields("job.finish"),
                "outcome": outcome,
                "error_code": self.error_code,
                "duration_ms": round((time.monotonic() - self.started) * 1000),
                "points": self.points,
            },
        )


# ---------------------------------------------------------------------------
# Describing a spec
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StalledJob:
    """
    A job ``recover_stalled`` took back from a dead worker. ``job_id`` is the ``jobs`` row (None for the cleanup,
    prune and watch tasks, which have none); ``outcome`` is ``retrying``, ``failed`` or ``cancelled``.
    """

    queue_job_id: int | None
    task: str
    job_id: str | None
    outcome: str


def _outcome(retry: bool) -> str:
    return "retrying" if retry else "failed"


@dataclass(frozen=True)
class Enqueued:
    """The job an enqueue returned. ``created`` is False when an ingest already queued or running was returned."""

    job: JobRecord
    created: bool


def _describe(spec: JobSpec) -> tuple[JobKind, str, str | None]:
    """The job's kind, its report code and (process and review) its pull key."""
    if isinstance(spec, IngestReport):
        return JobKind.INGEST, spec.code, None
    kind = JobKind.PROCESS if isinstance(spec, ProcessPull) else JobKind.REVIEW
    return kind, spec.pull_key.rpartition(":")[0], spec.pull_key


def _locks(spec: JobSpec) -> tuple[str, str | None]:
    """(lock, queueing lock): jobs with one lock never run together; one queueing lock never waits twice."""
    if isinstance(spec, IngestReport):
        digest = hashlib.sha256(spec.model_dump_json(exclude={"auth", "visitor"}).encode()).hexdigest()[:12]
        return f"ingest:{spec.code}", f"ingest:{spec.code}:{digest}"
    if isinstance(spec, ProcessPull):
        return f"process:{spec.pull_key}", None
    return f"review:{spec.pull_key}", None


# ---------------------------------------------------------------------------
# Queue
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ReviewEnqueued:
    """
    The outcome of ``JobQueue.enqueue_review``: ``job`` is the review to follow (None when the user is over their
    quota), ``created`` says it was queued now rather than found already queued or running, and ``quota`` is the user's
    allowance afterwards.
    """

    job: JobRecord | None
    created: bool
    quota: ReviewQuota


class JobQueue:
    """
    The enqueue and cancel API, and the tasks a worker runs.

    Args:
        store: The ``jobs`` table.
        connector: procrastinate's connector (``PsycopgConnector`` in hosted mode, ``InMemoryConnector`` in tests).
        watches: The ``watches`` table live report watches run on.
        config: Retry and progress settings.
        context_factory: Builds the ``JobContext`` one job runs against. The default builds it from the configuration;
            tests pass a factory that returns fixture stores and a stub WCL client.
        budget: The WCL budget online ingests reserve points from; None runs every job without one.
        watch_config: Poll interval, quiet period and maximum length of a live report watch.
        usage: The usage ledger an ingest's measured WCL points are written to; None writes none.
        prune: The tables the row prune deletes from; None prunes only procrastinate's own jobs.
    """

    def __init__(
        self,
        store: JobStore,
        connector: Any,
        *,
        watches: WatchStore,
        config: QueueConfig | None = None,
        context_factory: Callable[[], JobContext] | None = None,
        retention: RetentionConfig | None = None,
        cleanup: CleanupSources | None = None,
        budget: BudgetManager | None = None,
        watch_config: WatchConfig | None = None,
        usage: UsageLedger | None = None,
        prune: PruneStore | None = None,
    ) -> None:
        self.store = store
        self.budget = budget
        self.usage = usage
        self.config = config or QueueConfig()
        self._context_factory = context_factory or JobContext
        self.app = procrastinate.App(connector=connector)
        _quiet_procrastinate_failures()
        retry = RetryAfterStrategy(
            max_attempts=self.config.max_retries,
            exponential_wait=self.config.retry_backoff_s,
            retry_exceptions=[TransientJobError],
        )
        for kind in JobKind:
            self._register(kind, retry)
        self._register_cleanup(retention or RetentionConfig(), cleanup or CleanupSources())
        self._register_prune(prune)
        self.watches = self._register_watch(watches, watch_config or WatchConfig())

    def _register(self, kind: JobKind, retry: RetryAfterStrategy) -> None:
        async def run(context: procrastinate.JobContext, job_id: str) -> None:
            await self._execute(context, job_id)

        self.app.task(name=TASK_NAMES[kind], queue=QUEUE_NAMES[kind], pass_context=True, retry=retry)(run)

    def _register_cleanup(self, retention: RetentionConfig, sources: CleanupSources) -> None:
        self._retention = retention
        self._cleanup_sources = sources

        async def run(timestamp: int) -> None:
            await self.run_cleanup()

        task = self.app.task(name=CLEANUP_TASK, queue=QUEUE_NAMES[JobKind.PROCESS], queueing_lock=CLEANUP_TASK)(run)
        if retention.cleanup_cron:
            self.app.periodic(cron=retention.cleanup_cron)(task)

    def _register_prune(self, store: PruneStore | None) -> None:
        self._prune_store = store

        async def run(timestamp: int) -> None:
            await self.run_prune()

        task = self.app.task(name=PRUNE_TASK, queue=QUEUE_NAMES[JobKind.PROCESS], queueing_lock=PRUNE_TASK)(run)
        if self._retention.prune_cron:
            self.app.periodic(cron=self._retention.prune_cron)(task)

    def _register_watch(self, store: WatchStore, config: WatchConfig) -> WatchService:
        """The live report watch: its task (one poll per run) and the service the API starts and stops watches with."""
        service = WatchService(
            store,
            enqueue=lambda spec, user_id: self.enqueue(spec, requested_by=user_id),
            schedule=self._schedule_poll,
            cancel_poll=self._cancel_poll,
            config=config,
            context_factory=self._context_factory,
            budget=self.budget,
            wake=self._wake,
            report_gone=self.mark_report_gone,
        )

        async def run(watch_id: str) -> None:
            await service.poll(watch_id)

        self.app.task(name=WATCH_TASK, queue=WATCH_QUEUE)(run)
        return service

    async def _schedule_poll(self, watch: WatchRecord, at: datetime | None) -> int:
        """Queue the watch's next poll at ``at`` (None: now). One poll waits per watch; one report polls at a time."""
        deferrer = self.app.tasks[WATCH_TASK].configure(
            lock=f"watch:{watch.report_code}", queueing_lock=f"watch:{watch.id}", schedule_at=at
        )
        try:
            return int(await deferrer.defer_async(watch_id=watch.id))
        except procrastinate_exceptions.AlreadyEnqueued:
            # A poll that did not come from the queue (or a lost reply) left one waiting: this one supersedes it.
            if watch.queue_job_id is not None:
                await self._cancel_poll(watch.queue_job_id)
            return int(await deferrer.defer_async(watch_id=watch.id))

    async def _cancel_poll(self, queue_job_id: int) -> None:
        await self.app.job_manager.cancel_job_by_id_async(queue_job_id)

    # -- enqueue and cancel ---------------------------------------------------

    async def enqueue(
        self, spec: JobSpec, *, requested_by: str | None = None, parent: JobRecord | None = None
    ) -> Enqueued:
        """
        Queue a job. An ingest that an ingest already queued or running covers returns that one (``created`` False).
        ``requested_by`` defaults to the spec's user, else the parent's.
        """
        kind, report, pull_key = _describe(spec)
        if isinstance(spec, IngestReport):
            auth_kind = spec.auth.kind
            if requested_by is None and isinstance(spec.auth, UserAuth):
                requested_by = spec.auth.user_id
        else:
            auth_kind = parent.auth_kind if parent else "app"
            requested_by = requested_by or (parent.requested_by if parent else None)
        new = NewJob(
            id=uuid.uuid4().hex,
            kind=kind,
            report_code=report,
            pull_key=pull_key,
            parent_id=parent.id if parent else None,
            requested_by=requested_by,
            auth_kind=auth_kind,
            spec=spec.model_dump(mode="json"),
        )
        if kind is JobKind.INGEST:
            job, created = await self.store.claim_ingest(new)
            if not created:
                return Enqueued(job, False)
        else:
            job = await self.store.create(new)
        try:
            await self._defer(job, spec)
        except procrastinate_exceptions.AlreadyEnqueued:
            if not isinstance(spec, IngestReport):  # only an ingest has a queueing lock to lose this race on
                raise
            covering = covering_ingest(await self.store.active_ingests(report), spec)
            if covering is not None:
                return Enqueued(covering, False)
            raise
        return Enqueued(job, True)

    async def enqueue_review(self, spec: ReviewPull, *, requested_by: str, limit: int) -> ReviewEnqueued:
        """
        Queue a review for ``requested_by`` unless they have used ``limit`` reviews in the last ``REVIEW_WINDOW``
        (``job`` None then). An identical review already queued or running is returned instead (``created`` False) and
        costs nothing, so a second user asking for the same pull follows the first one's job.
        """
        kind, report, pull_key = _describe(spec)
        new = NewJob(
            id=uuid.uuid4().hex,
            kind=kind,
            report_code=report,
            pull_key=pull_key,
            requested_by=requested_by,
            auth_kind="app",
            spec=spec.model_dump(mode="json"),
        )
        claim = await self.store.claim_review(new, limit=limit, since=datetime.now(UTC) - REVIEW_WINDOW)
        if claim.job is not None and claim.created:
            await self._defer(claim.job, spec)
        return ReviewEnqueued(claim.job, claim.created, quota_from(claim.counted, limit))

    async def _defer(self, job: JobRecord, spec: JobSpec) -> None:
        """Hand a created job row to procrastinate; a job that cannot be queued is finished as failed (or cancelled)."""
        lock, queueing_lock = _locks(spec)
        deferrer = self.app.tasks[TASK_NAMES[job.kind]].configure(lock=lock, queueing_lock=queueing_lock)
        try:
            queue_job_id = await deferrer.defer_async(job_id=job.id)
        except procrastinate_exceptions.AlreadyEnqueued:
            await self.store.finish(
                job.id, JobState.CANCELLED, error_code="already_queued", error_message="An identical job is queued."
            )
            raise
        except Exception:
            await self.store.finish(
                job.id, JobState.FAILED, error_code=ErrorCode.INTERNAL, error_message="The job could not be queued."
            )
            raise
        await self.store.set_queue_job_id(job.id, queue_job_id)

    async def enqueue_backfill(self, pull_key: str) -> Enqueued:
        """
        Queue a ``ProcessPull`` for a backfill at ``BACKFILL_PRIORITY``, app auth. A pull with a process job already
        queued or running returns that job (``created`` False), so queueing a backfill twice queues each pull once.
        """
        spec = ProcessPull(pull_key=pull_key)
        _, report, _ = _describe(spec)
        for active in await self.store.active_process(report):
            if active.pull_key == pull_key:
                return Enqueued(active, False)
        job = await self.store.create(
            NewJob(
                id=uuid.uuid4().hex,
                kind=JobKind.PROCESS,
                report_code=report,
                pull_key=pull_key,
                auth_kind="app",
                spec=spec.model_dump(mode="json"),
            )
        )
        lock, _ = _locks(spec)
        deferrer = self.app.tasks[TASK_NAMES[JobKind.PROCESS]].configure(
            lock=lock, queueing_lock=f"backfill:{pull_key}", priority=BACKFILL_PRIORITY
        )
        try:
            queue_job_id = await deferrer.defer_async(job_id=job.id)
        except procrastinate_exceptions.AlreadyEnqueued:  # another backfill queued it between the check and here
            gone = await self.store.finish(
                job.id, JobState.CANCELLED, error_code="already_queued", error_message="An identical job is queued."
            )
            existing = [a for a in await self.store.active_process(report) if a.pull_key == pull_key]
            return Enqueued(existing[0] if existing else (gone or job), False)
        except Exception:
            await self.store.finish(
                job.id, JobState.FAILED, error_code=ErrorCode.INTERNAL, error_message="The job could not be queued."
            )
            raise
        await self.store.set_queue_job_id(job.id, queue_job_id)
        return Enqueued(job, True)

    async def run_cleanup(self, *, dry_run: bool = False) -> CleanupResult | None:
        """
        Remove records no read-model row references and that are older than ``KHADBOT_RECORDS_MIN_AGE_DAYS``. None
        when this deployment has no read models to check against (nothing is removed without them).
        """
        index = self._cleanup_sources.index()
        if index is None:
            logger.info("Records cleanup skipped: no read-model index in this deployment")
            return None
        blobs = self._cleanup_sources.blobs()
        min_age = timedelta(days=self._retention.records_min_age_days)
        return await asyncio.to_thread(cleanup_records, blobs, index, min_age=min_age, dry_run=dry_run)

    async def run_prune(self) -> PruneResult | None:
        """
        Delete procrastinate's finished jobs older than ``KHADBOT_RETENTION_QUEUE_JOBS_DAYS`` (succeeded, failed,
        cancelled or aborted, as ``builtin:remove_old_jobs`` does with every ``remove_*`` flag on), then the old
        finished ``jobs`` rows, expired sessions and sign-in states, dead workers' rows and the read-model rows of
        pulls that left their report, judged by the job context's raw page cache (``jobs/prune.py``). None when this
        queue has no prune store (only procrastinate's jobs are pruned then).
        """
        await self.app.job_manager.delete_old_jobs(
            nb_hours=self._retention.queue_jobs_days * 24,
            include_failed=True,
            include_cancelled=True,
            include_aborted=True,
        )
        logger.info(
            "Queue prune: removed procrastinate jobs finished over %d days ago", self._retention.queue_jobs_days
        )
        if self._prune_store is None:
            return None
        raw: list[RawPageCache] = []

        def report_meta(code: str) -> dict | None:
            if not raw:  # built on the first report with read-model rows, so a prune with none needs no cache
                raw.append(self._context_factory().raw_cache())
            return raw[0].report_meta(code)

        return await asyncio.to_thread(
            prune_rows,
            self._prune_store,
            jobs_retention=timedelta(days=self._retention.jobs_days),
            workers_retention=timedelta(days=self._retention.workers_days),
            gone_retention=timedelta(days=self._retention.gone_reports_days),
            report_meta=report_meta,
        )

    async def mark_report_gone(self, report_code: str) -> None:
        """
        Record that WCL said ``report_code`` does not exist (``reports.gone_at``, ``jobs/prune.py``): report lists skip
        it from now on. Nothing happens without a prune store or a ``reports`` row; never raises.
        """
        if self._prune_store is None:
            return
        try:
            marked = await asyncio.to_thread(self._prune_store.mark_report_gone, report_code, datetime.now(UTC))
        except Exception:  # noqa: BLE001 - a missed mark only leaves the report listed until the next one
            logger.warning("Could not mark report %s as gone", report_code, exc_info=True)
            return
        if marked:
            logger.info("Report %s is gone from Warcraft Logs; it is no longer listed", report_code)

    async def cancel(self, job_id: str) -> JobRecord | None:
        """
        Cancel a job and the process jobs under it. Queued ones are dropped at once; a running one stops at its next
        page boundary, with written pulls kept (the raw page cache resumes). None if there is no such job.

        A dropped ingest also leaves the WCL budget's line at once (and gives back a reservation it was granted
        while waiting), so the jobs behind it move up and those that now fit are queued again.
        """
        job, dropped = await self.store.request_cancel(job_id)
        for gone in dropped:
            if gone.queue_job_id is not None:
                await self.app.job_manager.cancel_job_by_id_async(gone.queue_job_id)
        ingests = [gone.id for gone in dropped if gone.kind is JobKind.INGEST]
        if self.budget is not None and ingests:
            try:
                for gone_id in ingests:
                    await self.budget.release(gone_id)
                await self._wake(await self.budget.admit_waiting())
            except Exception:  # noqa: BLE001 - the cancel stands; the place is dropped when the line reaches it
                logger.warning("Could not take cancelled job %s out of the WCL budget's line", job_id, exc_info=True)
        return job

    # -- worker ---------------------------------------------------------------

    def open(self) -> Any:
        """Open the queue's connection pool: ``async with queue.open():``."""
        return self.app.open_async()

    async def run_worker(
        self,
        *,
        queues: list[str] | None = None,
        concurrency: int | None = None,
        wait: bool = True,
        listen_notify: bool = True,
        install_signal_handlers: bool = True,
    ) -> None:
        """Run jobs from ``queues`` (default ``QueueConfig.queues``) until stopped, or until idle when ``wait`` is off."""
        await self.app.run_worker_async(
            queues=queues or list(self.config.queues),
            concurrency=concurrency or self.config.concurrency,
            wait=wait,
            listen_notify=listen_notify,
            install_signal_handlers=install_signal_handlers,
            **({"shutdown_graceful_timeout": self.config.shutdown_timeout_s} if self.config.shutdown_timeout_s else {}),
            # A starting worker forgets workers this quiet, which marks their jobs stalled: the same limit as
            # recover_stalled, not procrastinate's 30 s, so a briefly busy worker keeps its jobs.
            stalled_worker_timeout=self.config.stalled_after_s,
            name="khadbot",
        )

    # -- stalled jobs ---------------------------------------------------------

    async def recover_stalled(self) -> list[StalledJob]:
        """
        Take back the jobs of workers that died (crash, out of memory, a hard ``--reload`` restart): procrastinate
        jobs still ``doing`` under a worker with no heartbeat for ``QueueConfig.stalled_after_s``. Each is queued
        again while it has retries left (``max_retries``, counted as procrastinate counts a job's attempts), or ends
        ``failed`` with ``interrupted``; its ``jobs`` row follows, a cancelled one ends ``cancelled``, and a WCL
        reservation it held is settled at its estimate. Safe with several workers recovering at once: procrastinate
        moves a job out of ``doing`` once, and the row changes only while it is ``running``.
        """
        manager = self.app.job_manager
        stalled = await manager.get_stalled_jobs(seconds_since_heartbeat=self.config.stalled_after_s)
        recovered: list[StalledJob] = []
        for queue_job in stalled:
            retry = queue_job.attempts < self.config.max_retries
            arg = queue_job.task_kwargs.get("job_id") if queue_job.task_name in _JOB_TASKS else None
            job_id = arg if isinstance(arg, str) else None
            try:
                outcome = await self._recover_row(job_id, retry) if job_id is not None else None
                if retry and outcome != "cancelled":
                    await manager.retry_job(queue_job)
                else:
                    status = QueueStatus.ABORTED if outcome == "cancelled" else QueueStatus.FAILED
                    await manager.finish_job(queue_job, status=status, delete_job=False)
            except Exception:  # noqa: BLE001 - another worker recovered it first, or the database is away
                logger.warning("Could not recover stalled queue job %s", queue_job.id, exc_info=True)
                continue
            item = StalledJob(
                queue_job_id=queue_job.id, task=queue_job.task_name, job_id=job_id, outcome=outcome or _outcome(retry)
            )
            recovered.append(item)
            self._log_recovered(item, queue_job)
        return recovered

    async def _recover_row(self, job_id: str, retry: bool) -> str | None:
        """Move a stalled job's row: queued again, failed as interrupted, or cancelled. None when it wasn't running."""
        row = await self.store.get(job_id)
        if row is None or row.state is not JobState.RUNNING or row.awaiting_children:
            return None  # finished or cancelled before its worker died, or its own run had already ended
        if row.kind is JobKind.INGEST and self.budget is not None:
            await self._settle_budget(job_id, None)  # it spent an unknown share: charge the estimate
        if row.cancel_requested:
            await self.store.finish(job_id, JobState.CANCELLED)
            return "cancelled"
        if retry:
            await self.store.requeue(job_id, ErrorCode.INTERRUPTED, "The worker stopped; the job is queued again.")
            return "retrying"
        await self.store.finish(
            job_id,
            JobState.FAILED,
            error_code=ErrorCode.INTERRUPTED,
            error_message="The worker stopped before the job finished; request it again.",
        )
        return "failed"

    def _log_recovered(self, item: StalledJob, queue_job: Any) -> None:
        kind = next((k.value for k, name in TASK_NAMES.items() if name == item.task), None)
        with log_context(job_id=item.job_id):
            logger.warning(
                "Stalled job %s (%s) recovered: %s",
                item.job_id or queue_job.id,
                item.task,
                item.outcome,
                extra={
                    "event": "job.recovered",
                    "job_kind": kind,
                    "queue": queue_job.queue,
                    "attempt": queue_job.attempts + 1,
                    "outcome": item.outcome,
                    "error_code": None if item.outcome == "cancelled" else ErrorCode.INTERRUPTED.value,
                },
            )

    async def recover_stalled_every(self, interval_s: float) -> None:
        """Run ``recover_stalled`` every ``interval_s`` seconds until cancelled; a failed pass is logged and skipped."""
        while True:
            await asyncio.sleep(interval_s)
            try:
                await self.recover_stalled()
            except Exception:  # noqa: BLE001 - the next pass tries again
                logger.warning("Recovering stalled jobs failed", exc_info=True)

    # -- the task body --------------------------------------------------------

    def _context(
        self,
        flag: CancelFlag,
        job: JobRecord,
        on_wcl_points: Callable[[float], None],
        on_wcl_start: Callable[[], None],
    ) -> JobContext:
        ctx = self._context_factory()
        return replace(
            ctx,
            cache=CancellingRawCache(ctx.raw_cache(), flag),
            usage=ctx.usage or self.usage,
            job_id=job.id,
            user_id=job.requested_by,
            on_wcl_points=on_wcl_points,
            on_wcl_start=on_wcl_start,
        )

    async def _execute(self, context: procrastinate.JobContext, job_id: str) -> None:
        row = await self.store.get(job_id)
        with log_context(
            request_id=row.request_id if row else None,
            job_id=job_id,
            user_id=row.requested_by if row else None,
            report_code=row.report_code if row else None,
            pull_key=row.pull_key if row else None,
        ):
            queue_job = context.job
            run = _Run(
                job_id=job_id,
                job_kind=row.kind.value if row else None,
                queue=queue_job.queue if queue_job else None,
                attempt=(queue_job.attempts if queue_job else 0) + 1,  # procrastinate counts earlier runs
            )
            run.log_start()
            try:
                await self._execute_job(context, job_id, run)
            except BaseException as exc:
                run.log_finish(exc)  # in the job's context, before procrastinate sees the exception
                raise
            run.log_finish()

    async def _execute_job(self, context: procrastinate.JobContext, job_id: str, run: _Run) -> None:
        if await self._expire_visitor(job_id):
            run.end("expired", ErrorCode.EXPIRED)
            return
        reserved = await self._reserve_budget(job_id)
        if reserved is None:
            run.end("waiting_budget")
            return  # waiting for WCL points: queued again when they free up
        job = await self.store.begin(job_id)
        if job is None:
            logger.info("Job %s is gone, finished or cancelled; not running it", job_id)
            run.end("gone")
            if reserved:
                await self._release_budget(job_id)
            return
        spec = _SPEC.validate_python(job.spec)
        flag = CancelFlag()
        writer = ProgressWriter(self.store, job_id, flag, self.config.progress_interval_s)
        result: object = None
        measured: list[float] = []  # the WCL points the ingest measured, also when it raised
        contacted: list[bool] = []  # set just before the ingest's first WCL request

        def spent() -> float | None:
            if isinstance(result, IngestResult):
                return result.points_spent
            if measured:
                return measured[-1]
            # An online ingest that ended before its first WCL request spent nothing; one that reached WCL but
            # could not measure is charged its estimate (None).
            online = isinstance(spec, IngestReport) and not spec.offline
            return 0.0 if online and not contacted else None

        try:
            async with writer:
                job_ctx = self._context(flag, job, measured.append, lambda: contacted.append(True))
                result = await run_job(spec, job_ctx, writer)
                if isinstance(result, IngestResult):
                    await self._queue_processing(job, result)
            if isinstance(result, IngestResult):  # finish once the last progress is written
                row = await self.store.finish(
                    job_id,
                    JobState.DONE,
                    points_spent=result.points_spent,
                    failed_pulls=result.failed,
                    awaiting_children=True,
                )
            else:
                row = await self.store.finish(job_id, JobState.DONE)
            run.end_as(row)
        except JobCancelled:
            run.end("cancelled")
            await self.store.finish(job_id, JobState.CANCELLED, points_spent=spent())
            raise procrastinate_exceptions.JobAborted from None
        except asyncio.CancelledError:
            # The worker is stopping and ran out of patience. The job's written data stays; ask for it again.
            run.end("interrupted", ErrorCode.INTERRUPTED)
            await asyncio.shield(
                self.store.finish(
                    job_id,
                    JobState.FAILED,
                    error_code=ErrorCode.INTERRUPTED,
                    error_message="The worker stopped before the job finished; request it again.",
                )
            )
            raise
        except Exception as exc:
            failure = classify(exc)
            hint = (
                datetime.now(UTC) + timedelta(seconds=failure.retry_after_s)
                if failure.retry_after_s is not None
                else None
            )
            if failure.retryable:
                transient = TransientJobError(failure.message, retry_after_s=failure.retry_after_s)
                retry_exc = context.task.get_retry_exception(transient, context.job)
                if retry_exc is not None:
                    when = retry_exc.retry_decision.retry_at  # the later of the backoff and WCL's hint
                    run.end("retrying", failure.code)
                    await self.store.requeue(job_id, failure.code, failure.message, when or hint)
                    raise transient from exc
            run.end("failed", failure.code)
            if failure.code is ErrorCode.REPORT_NOT_FOUND:
                await self.mark_report_gone(job.report_code)
            await self.store.finish(
                job_id,
                JobState.FAILED,
                error_code=failure.code,
                error_message=failure.message,
                points_spent=spent(),
                retry_at=hint,
            )
            raise
        finally:
            points = spent()
            run.points = points
            # Every run writes its own WCL row (a retried one too), keyed by the run number begin counted.
            await asyncio.shield(self._record_usage(job, points))
            if reserved:
                await asyncio.shield(self._settle_budget(job_id, points))

    async def _expire_visitor(self, job_id: str) -> bool:
        """
        Fail a visitor's ingest that has not started within ``VISITOR_JOB_TTL`` of being queued, as ``expired``, and
        drop its place in the budget's line. True when it expired; any other job is left alone.
        """
        job = await self.store.get(job_id)
        if job is None or job.kind is not JobKind.INGEST or job.state not in (JobState.QUEUED, JobState.WAITING_BUDGET):
            return False
        if not job.spec.get("visitor") or datetime.now(UTC) - job.created_at < VISITOR_JOB_TTL:
            return False
        if self.budget is not None:
            await self._release_budget(job_id)
        await self.store.finish(
            job_id,
            JobState.FAILED,
            error_code=ErrorCode.EXPIRED,
            error_message="This pull waited over an hour to start loading and was dropped. Open it again to retry.",
        )
        logger.info("Visitor ingest %s expired before it started", job_id)
        return True

    async def _record_usage(self, job: JobRecord, points: float | None) -> None:
        """
        Write this run's measured WCL points to the ledger: the figure the budget settles to, at the same point.
        ``job`` is the row ``begin`` returned, so ``job.attempts`` numbers this run.
        """
        if self.usage is None:
            return
        try:
            await record_wcl_points(
                self.usage,
                points,
                job_id=job.id,
                run=job.attempts,
                user_id=job.requested_by,
                report_code=job.report_code,
            )
        except Exception:  # noqa: BLE001 - the ledger must never change how the job ended
            logger.warning("Could not write the usage ledger for job %s", job.id, exc_info=True)

    async def _queue_processing(self, job: JobRecord, result: IngestResult) -> None:
        """
        Queue a ProcessPull per ready pull. Pulls that were already fetched are queued too: a cancelled earlier run
        may have fetched them without queueing them, and processing a processed pull writes nothing.
        """
        for key in [*result.pulls, *result.skipped]:
            await self.enqueue(ProcessPull(pull_key=key), parent=job)

    # -- the WCL budget (job pick-up path) -------------------------------------

    async def _reserve_budget(self, job_id: str) -> bool | None:
        """
        Before a job starts: reserve its WCL points. True when it holds a reservation, False when it needs none
        (no budget, not an online ingest, or no longer startable), None when it must wait: it is then in
        ``waiting_budget`` with a wake-up queued for its recheck time.
        """
        if self.budget is None:
            return False
        job = await self.store.get(job_id)
        if job is None or job.kind is not JobKind.INGEST or job.state not in (JobState.QUEUED, JobState.WAITING_BUDGET):
            return False
        spec = IngestReport.model_validate(job.spec)
        if spec.offline:
            return False  # reads the raw page cache only: no points
        admission = await self.budget.request(await self._ask(job, spec))
        await self._wake(admission, skip=job_id)
        if job_id in admission.granted:
            if job.state is JobState.WAITING_BUDGET and not await self.store.resume_from_budget(job_id):
                await self._release_budget(job_id)
                return False
            return True
        wait = admission.waits.get(job_id)
        if not await self.store.wait_for_budget(job_id):
            await self._release_budget(job_id)  # cancelled meanwhile
            return False
        recheck_at = wait.recheck_at if wait is not None else None
        if spec.visitor:  # recheck by its deadline at the latest, so it expires on time
            deadline = job.created_at + VISITOR_JOB_TTL
            recheck_at = min(recheck_at, deadline) if recheck_at is not None else deadline
        if wait is not None:
            logger.info("Job %s waits for WCL points (%s), place %d", job_id, wait.reason.value, wait.position)
        if recheck_at is not None:
            await self._defer_again(job_id, schedule_at=recheck_at)
        return None

    async def _ask(self, job: JobRecord, spec: IngestReport) -> Ask:
        """The budget request for an ingest: its estimate, who asked, the report's guild and whose token it uses."""
        assert self.budget is not None
        cfg = self.budget.config
        pulls = 0 if spec.refresh_meta else self._pull_count(spec)
        points = budget_policy.estimate_points(pulls, cfg)
        if spec.replay_auras == "only":
            points = estimate_replay_points(pulls) + cfg.points_per_job
        return Ask(
            job_id=job.id,
            report_code=job.report_code,
            user_id=job.requested_by,
            guild_id=await self.budget.guild_of(job.report_code),
            user_token=isinstance(spec.auth, UserAuth),
            points=points,
            live=spec.live,
            visitor=spec.visitor,
            asked_at=job.created_at,
        )

    def _pull_count(self, spec: IngestReport) -> int:
        """The pulls an ingest fetches: its fights, else the boss fights in cached metadata, else a raid night."""
        assert self.budget is not None
        if spec.fights is not None:
            return len(spec.fights)
        try:
            meta = self._context_factory().raw_cache().report_meta(spec.code)
            if meta is not None:
                return len(parse_report_meta(spec.code, meta)[0])
        except Exception:  # noqa: BLE001 - an estimate must never stop a job; fall back to the default
            logger.warning("Could not count the pulls of %s from cached metadata", spec.code, exc_info=True)
        return self.budget.config.default_pulls

    async def _settle_budget(self, job_id: str, spent: float | None) -> None:
        """After a job: charge its measured spend, take WCL's count, and queue the waiting jobs that now fit."""
        assert self.budget is not None
        try:
            await self.budget.settle(job_id, spent)
            await self.budget.sync()
            await self._wake(await self.budget.admit_waiting())
        except Exception:  # noqa: BLE001 - settling must never change how the job ended
            logger.warning("Could not settle the WCL budget for job %s", job_id, exc_info=True)

    async def _release_budget(self, job_id: str) -> None:
        assert self.budget is not None
        await self.budget.release(job_id)
        await self._wake(await self.budget.admit_waiting())

    async def _wake(self, admission: Admission, *, skip: str | None = None) -> None:
        """Queue again each waiting job the budget just granted; release the grant of one that was cancelled."""
        assert self.budget is not None
        for job_id in admission.granted:
            if job_id == skip:
                continue
            if not await self.store.resume_from_budget(job_id):
                await self.budget.release(job_id)
                continue
            await self._defer_again(job_id)

    async def _defer_again(self, job_id: str, *, schedule_at: datetime | None = None) -> None:
        """
        Queue a new run of a job that already has its row: now, or at ``schedule_at``. It keeps the report's lock
        but takes no queueing lock, so it can sit next to an earlier wake-up, which is cancelled.
        """
        job = await self.store.get(job_id)
        if job is None:
            return
        lock, _ = _locks(_SPEC.validate_python(job.spec))
        deferrer = self.app.tasks[TASK_NAMES[job.kind]].configure(lock=lock, schedule_at=schedule_at)
        queue_job_id = await deferrer.defer_async(job_id=job_id)
        await self.store.set_queue_job_id(job_id, queue_job_id)
        if job.queue_job_id is not None and job.queue_job_id != queue_job_id:
            try:
                await self.app.job_manager.cancel_job_by_id_async(job.queue_job_id)
            except Exception:  # noqa: BLE001 - an earlier wake-up that already ran or is running is harmless
                logger.debug("Could not cancel the earlier queue job of %s", job_id, exc_info=True)


# ---------------------------------------------------------------------------
# Hosted wiring
# ---------------------------------------------------------------------------


def build_queue(
    *,
    pool: ConnectionPool | None = None,
    database_url: str | None = None,
    config: QueueConfig | None = None,
    context_factory: Callable[[], JobContext] | None = None,
    retention: RetentionConfig | None = None,
    cleanup: CleanupSources | None = None,
    budget: BudgetManager | None = None,
    watch_config: WatchConfig | None = None,
    usage: UsageLedger | None = None,
    prune: PruneStore | None = None,
) -> JobQueue:
    """
    The queue on the configured Postgres. The ``jobs`` table uses the process-wide pool; procrastinate keeps its own
    async pool on the same ``DATABASE_URL`` (psycopg's sync pool cannot serve its async connector).
    """
    from khadbot.db import PostgresPruneStore, get_pool
    from khadbot.jobs.usage import PostgresUsageLedger

    cfg = config or QueueConfig()
    url = database_url or DatabaseConfig().database_url
    # procrastinate's pool checks each connection it hands out, as db/connect.py's does.
    connector = procrastinate.PsycopgConnector(conninfo=url, min_size=1, max_size=cfg.concurrency + 4)
    shared_pool = pool or get_pool()
    store = JobStore(PostgresJobBackend(shared_pool))
    return JobQueue(
        store,
        connector,
        config=cfg,
        context_factory=context_factory,
        retention=retention,
        cleanup=cleanup,
        budget=budget,
        watches=WatchStore(PostgresWatchBackend(pool or get_pool())),
        watch_config=watch_config,
        usage=usage or PostgresUsageLedger(shared_pool),
        prune=prune or PostgresPruneStore(shared_pool),
    )


class WorkerStoppedError(RuntimeError):
    """The worker stopped without SIGINT or SIGTERM: procrastinate stops it when a side task fails (lost database)."""


@contextlib.contextmanager
def _on_stop_signal(callback: Callable[[], None]) -> Iterator[None]:
    """
    Call ``callback`` on the first SIGINT or SIGTERM, then put the previous handlers back, so a second signal acts as
    it would have (Ctrl+C a second time interrupts at once). Uses the loop's handlers where the platform has them and
    ``signal.signal`` elsewhere (Windows). Does nothing off the main thread.
    """
    import threading

    if threading.current_thread() is not threading.main_thread():
        yield
        return
    loop = asyncio.get_running_loop()
    sigs = (signal.SIGINT, signal.SIGTERM)
    previous = {sig: signal.getsignal(sig) for sig in sigs}
    on_loop = True
    installed = True

    def uninstall() -> None:
        nonlocal installed
        if not installed:
            return
        installed = False
        for sig in sigs:
            if on_loop:
                loop.remove_signal_handler(sig)
            signal.signal(sig, previous[sig])

    def handle(*_: Any) -> None:
        uninstall()
        loop.call_soon_threadsafe(callback)

    try:
        for sig in sigs:
            loop.add_signal_handler(sig, handle)
    except NotImplementedError:  # Windows event loops have no signal handlers
        on_loop = False
        for sig in sigs:
            signal.signal(sig, handle)
    try:
        yield
    finally:
        uninstall()


async def run_until_signalled(run: Callable[[], Awaitable[None]]) -> None:
    """
    Run ``run`` (the worker) until SIGINT or SIGTERM, which cancel it: procrastinate then stops the worker gracefully
    (running jobs get ``shutdown_timeout_s``) and this returns.

    Raises:
        WorkerStoppedError: ``run`` returned without a signal. procrastinate's worker returns, rather than raising,
            when one of its side tasks fails, as its listener (reconnecting) and heartbeat do when they reach Postgres
            while it is down; the worker must then exit non-zero so the stack restarts it, not exit 0 and stay down.
    """
    task = asyncio.ensure_future(run())
    asked = False

    def stop() -> None:
        nonlocal asked
        asked = True
        task.cancel()

    with _on_stop_signal(stop):
        try:
            await task
        except asyncio.CancelledError:
            if not asked:
                raise
            return
    if not asked:
        message = "The worker stopped without being asked to (usually it lost its database connection)."
        logger.error(message)
        raise WorkerStoppedError(message)


async def serve_worker(queues: list[str] | None = None, concurrency: int | None = None) -> None:
    """
    Run a worker on the configured stores until it is stopped (SIGINT or SIGTERM). The ``worker`` subcommand.

    Raises:
        WorkerStoppedError: The worker stopped on its own (see ``run_until_signalled``).
    """
    from khadbot.db import PostgresWorkerStore, get_pool
    from khadbot.jobs.budget_store import build_budget_manager
    from khadbot.jobs.health import heartbeat

    resolver = default_token_resolver()  # one for the process: it builds the sign-in service on the first user job
    budget = build_budget_manager()
    queue = build_queue(context_factory=lambda: JobContext(resolver=resolver), budget=budget)
    await budget.sync()  # take WCL's count before the first job reserves
    served = queues or list(queue.config.queues)
    # The liveness file `main.py worker --check` reads, and the heartbeat row `main.py worker --list` reads.
    async with heartbeat(workers=PostgresWorkerStore(get_pool()), queues=served), queue.open():
        await queue.recover_stalled()  # the jobs of workers that died before this one started
        recovery = asyncio.create_task(queue.recover_stalled_every(queue.config.stalled_after_s / 2))
        try:
            await run_until_signalled(
                lambda: queue.run_worker(queues=queues, concurrency=concurrency, install_signal_handlers=False)
            )
        finally:
            recovery.cancel()


__all__ = [
    "Enqueued",
    "JobQueue",
    "ReviewEnqueued",
    "StalledJob",
    "WorkerStoppedError",
    "build_queue",
    "run_until_signalled",
    "serve_worker",
]
