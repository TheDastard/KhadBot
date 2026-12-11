"""
api/jobs.py

Hosted mode's ingest endpoints, over the Postgres job queue (``jobs.queue.JobQueue``). This router replaces the
single-process, in-memory job registry the first dashboard plan sketched: a job is a ``jobs`` row, so it survives an
API restart and runs in a worker, and any API instance can follow it.

Routes (all under ``/v1``; the two that change state need the CSRF header):

- ``POST /reports``: open pulls (or a whole report). Answers ``ready`` with no job when every pull asked for is already
  loaded (200); queues an ingest (202); or returns the queued or running ingest that already covers the request (200),
  whoever started it, so a second visitor opening a pull that is loading follows the first one's job. An ingest asked
  to cancel covers nothing, so a request it would have covered queues a new one. A signed-out
  visitor may open one pull of a report they can read, which is a public one: it loads on the app's token and counts
  against the visitors' shared budget allowance (``Ask.visitor``). Anything more (several pulls, a whole report)
  needs sign-in (401 ``not_signed_in``). The pull must be a boss fight of the report's metadata (404
  ``pull_not_found`` otherwise): the cached ``report.json`` when it lists the fight, else the metadata the report
  lookup serves (``api.raids.lookup.report_metadata``: fetched only when the cached copy is stale, on the visitors'
  allowance). A visitor's ingest that has not started within an hour expires (``jobs.queue.VISITOR_JOB_TTL``).
- ``GET /jobs/{id}``: the job's state, per-pull steps (download, prepare, analyse) and typed error.  Review jobs (``api/reviews.py``) are followed through the same two read routes.
- ``GET /jobs/{id}/events``: the same as a server-sent event stream.
- ``POST /jobs/{id}/cancel``: cancel an ingest or a review (signed in only). Pulls already written stay written;
  the raw page cache resumes. A review stops before its next model call and caches no findings.

Anyone who can read a job's report may read the job and its stream, signed in or not (the access rule every report
route uses, so losing access to a report ends it); only the user who started a job may cancel it (403
``not_your_job``), and only they see its points spent. A visitor's job has no owner: nobody may cancel it, and it
runs to the end once queued. A missing job, a process job and a job on a report the caller
cannot read all answer 404 ``job_not_found``.

Event stream
------------
``job.state`` (a ``Job``) is always the first event, so a client that reconnects gets the current state and nothing
is replayed. After that: ``pull.progress`` (a ``JobPull``) when a pull's stage, percentage or status changes,
``job.state`` when the job's state, stage, percentage or error changes, and, last, ``job.done`` (a ``Job``) or
``error`` (a ``JobFailure``) before the stream closes. A cancelled job ends with its ``job.state`` event alone.
Events carry increasing ``id`` values within one connection. An API process keeps at most
``KHADBOT_SSE_MAX_STREAMS`` streams open; the next answers 503 ``too_many_streams``. A comment line is sent every
``KHADBOT_SSE_KEEPALIVE_S`` seconds, and each one also re-reads the job, so a lost notification delays the stream by
at most that long. Each keepalive also checks again that the caller may read the job's report (their session, then
``ReportAccess``, which answers from its cached record until that record's re-check age runs out, so WCL is asked at
most once per re-check age, not per keepalive). When the answer is "not readable" the stream closes with no further
event, and a reconnecting client gets the 404. A check WCL cannot answer just now keeps the stream open until the next.

The stream subscribes to ``job_events`` (Postgres ``NOTIFY``) before it reads the job, so a change between the two
is not missed, and it reads the row again on every notification for the job.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from khadbot.api.budget import get_budget
from khadbot.api.deps import Caller, SignedIn, auth_service, csrf, require_readable
from khadbot.api.raids import lookup
from khadbot.api.schemas import (
    BudgetWaitBody,
    ErrorBody,
    IngestRequest,
    IngestResponse,
    Job,
    JobErrorCode,
    JobFailure,
    JobPull,
    JobState,
    JobStep,
    PullStatus,
    StepName,
    StepState,
    VisitorQueueFullBody,
)
from khadbot.api.views import ApiError, difficulty_name
from khadbot.auth.errors import AccessBudgetError, NotSignedInError, ReportNotFoundError, WclUnavailableError
from khadbot.auth.store import User
from khadbot.config import ApiConfig, QueueConfig
from khadbot.encounter.ingest.normalize import parse_report_meta
from khadbot.jobs.budget_store import BudgetManager
from khadbot.jobs.failures import ErrorCode
from khadbot.jobs.queue import JobQueue  # hosted only: this module is imported only when the app has a queue
from khadbot.jobs.specs import AppAuth, IngestReport, UserAuth
from khadbot.jobs.status import JobKind, JobRecord, JobStore, PullProgress, covering_ingest
from khadbot.jobs.status import JobState as StoredState
from khadbot.jobs.steps import pull_steps
from khadbot.wcl.reports import parse_report_source

logger = logging.getLogger(__name__)

VISITOR_RETRY_S = 30.0  # what a refused visitor is told to wait: about one pull's load
_TERMINAL = frozenset({StoredState.DONE, StoredState.FAILED, StoredState.CANCELLED})

# ---------------------------------------------------------------------------
# Parsing the request
# ---------------------------------------------------------------------------


def parse_source(source: str, fights: list[int] | None) -> tuple[str, list[int] | None]:
    """
    The report code and fight list an ingest request names.

    ``source`` is read by ``wcl.reports.parse_report_source``: a report code or a WCL report URL. The URL's focus
    fight (a positive ``fight=N``) is the one fight loaded, but only when ``fights`` is empty.

    Raises:
        ApiError: 400 ``bad_source`` (not a code or a WCL report URL) or ``bad_fights`` (an ID below 1).
    """
    try:
        parsed = parse_report_source(source)
    except ValueError:
        raise ApiError(
            400, "bad_source", "Enter a Warcraft Logs report code or a warcraftlogs.com report URL."
        ) from None
    chosen = list(dict.fromkeys(fights)) if fights else None
    if chosen is None and parsed.fight is not None:
        chosen = [parsed.fight]
    if chosen is not None and any(f < 1 for f in chosen):
        raise ApiError(400, "bad_fights", "Fight IDs start at 1.")
    return parsed.code, chosen


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

_CODES = {
    ErrorCode.SIGN_IN_REQUIRED.value: JobErrorCode.wcl_not_signed_in,
    ErrorCode.PRIVATE_REPORT.value: JobErrorCode.report_not_found,  # WCL does not tell private from missing
    ErrorCode.RATE_LIMITED.value: JobErrorCode.rate_limited,
    ErrorCode.NETWORK.value: JobErrorCode.wcl_unreachable,
    ErrorCode.WCL_ERROR.value: JobErrorCode.wcl_error,
    ErrorCode.NOT_IN_CACHE.value: JobErrorCode.not_in_cache,
    ErrorCode.PULLS_FAILED.value: JobErrorCode.pulls_failed,
    ErrorCode.INTERRUPTED.value: JobErrorCode.interrupted,
    ErrorCode.EXPIRED.value: JobErrorCode.expired,
    ErrorCode.MODEL_MISMATCH.value: JobErrorCode.model_mismatch,
    ErrorCode.NOT_INGESTED.value: JobErrorCode.pull_not_ingested,
}
_DEFAULT_MESSAGES = {
    JobErrorCode.wcl_not_signed_in: "Sign in to Warcraft Logs again, then start the ingest again.",
    JobErrorCode.report_not_found: "The report was not found, or it is private to another account.",
    JobErrorCode.rate_limited: "Warcraft Logs rate limited the requests.",
    JobErrorCode.wcl_unreachable: "Warcraft Logs could not be reached.",
    JobErrorCode.wcl_error: "Warcraft Logs answered with an error.",
    JobErrorCode.internal_error: "The ingest failed unexpectedly.",
}


EtaLookup = Callable[[JobRecord], Awaitable[float | None]]
"""Seconds until a waiting job is expected to get its WCL points, or None when there is no estimate."""


def budget_eta(manager: BudgetManager) -> EtaLookup:
    """The ETA lookup for jobs in ``waiting_budget``: the budget manager's estimate for the job, in seconds from now."""

    async def eta_s(rec: JobRecord) -> float | None:
        if rec.state is not StoredState.WAITING_BUDGET:
            return None
        wait = await manager.wait_of(rec.id)
        if wait is None:
            return None
        return max(0.0, (wait.eta - datetime.now(UTC)).total_seconds())

    return eta_s


def request_eta(request: Request) -> EtaLookup:
    """The ETA lookup for one request. The budget manager is fetched only for a job that is actually waiting."""

    async def eta_s(rec: JobRecord) -> float | None:
        if rec.state is not StoredState.WAITING_BUDGET:
            return None
        return await budget_eta(get_budget(request))(rec)

    return eta_s


def failure_for(rec: JobRecord, config: QueueConfig, now: datetime, *, eta_s: float | None = None) -> JobFailure | None:
    """
    The typed error a job shows: ``budget_wait`` while it waits for points (``eta_s`` from the budget manager); the
    last failure when it failed or is queued for a retry (``rate_limited`` then carries the seconds left of the
    retry's backoff); otherwise None.
    """
    if rec.state is StoredState.WAITING_BUDGET:
        return JobFailure(
            code=JobErrorCode.budget_wait,
            message="Waiting for Warcraft Logs points to be available.",
            eta_s=eta_s,
        )
    if rec.error_code is None or rec.state in (StoredState.DONE, StoredState.CANCELLED):
        return None
    code = _CODES.get(rec.error_code, JobErrorCode.internal_error)
    retry_after: float | None = None
    if code is JobErrorCode.rate_limited and rec.progress.retry_at is not None:
        # When the queue will try again (a queued job), or when WCL said to (a job that ran out of retries).
        retry_after = max(0.0, (rec.progress.retry_at - now).total_seconds())
    elif code is JobErrorCode.rate_limited and rec.state is StoredState.QUEUED:
        # No stored time: the queue waits backoff ** attempts seconds before the next try (jobs.queue's strategy).
        wait = float(config.retry_backoff_s) ** max(rec.attempts, 1)
        retry_after = max(0.0, wait - (now - rec.updated_at).total_seconds())
    default = _DEFAULT_MESSAGES.get(code, _DEFAULT_MESSAGES[JobErrorCode.internal_error])
    if rec.kind is JobKind.REVIEW and code is JobErrorCode.internal_error:
        default = "The review failed unexpectedly."
    # A private report reads like a missing one, and WCL's own error text stays in the logs: both show the default.
    fixed = code in (JobErrorCode.report_not_found, JobErrorCode.wcl_error)
    return JobFailure(
        code=code,
        message=default if fixed else (rec.error_message or default),
        retry_after_s=retry_after,
    )


def _pull_status(stage: str, state: str) -> PullStatus:
    if state == "failed":
        return PullStatus.failed
    if state == "cancelled":
        return PullStatus.cancelled
    if state == "done":
        return PullStatus.done
    if stage == "normalizing":
        return PullStatus.normalizing
    if stage in ("records", "project"):
        return PullStatus.processing
    return PullStatus.fetching


def _pull_view(key: str, rec: JobRecord) -> JobPull:
    """One pull of a job: from its progress entry, or, before it has reported, from the job's own state."""
    fight = key.rpartition(":")[2]
    progress: PullProgress | None = rec.progress.pulls.get(key)
    info = rec.progress.info.get(key)
    steps = pull_steps(progress, StoredState(rec.state.value), fetched=rec.awaiting_children)
    if progress is not None:
        stage, pct, status, message = (
            progress.stage,
            round(min(max(progress.fraction, 0.0), 1.0) * 100, 1),
            _pull_status(progress.stage, progress.state),
            progress.error,
        )
    else:
        running = rec.state is StoredState.RUNNING
        stage, pct, message = "", 0.0, None
        status = PullStatus.fetching if running else PullStatus.waiting
    return JobPull(
        pull_key=key,
        fight=int(fight) if fight.isdigit() else 0,
        encounter_id=info.encounter_id if info else None,
        encounter_name=info.encounter_name if info else None,
        difficulty=info.difficulty if info else None,
        difficulty_name=difficulty_name(info.difficulty) if info else None,
        steps=[JobStep(name=StepName(s.step.value), state=StepState(s.state.value), pct=s.pct) for s in steps],
        stage=stage,
        pct=pct,
        status=status,
        message=message,
    )


def _pull_keys(rec: JobRecord) -> list[str]:
    """Every pull the job covers: the fights it was asked for (before they report) and those that have reported."""
    keys = {f"{rec.report_code}:{f}" for f in (rec.spec.get("fights") or []) if isinstance(f, int)}
    keys.update(rec.progress.pulls)
    keys.update(rec.progress.info)
    return list(keys)


def job_view(
    rec: JobRecord,
    config: QueueConfig | None = None,
    now: datetime | None = None,
    *,
    eta_s: float | None = None,
    own: bool = True,
) -> Job:
    """
    The API's view of a job row. ``eta_s`` is the budget wait of a job in ``waiting_budget``. ``own`` says the viewer
    started the job: only they may cancel it and see its points spent.
    """
    done = rec.state is StoredState.DONE
    review = rec.kind is JobKind.REVIEW
    if review:  # a review reports one pull's progress; it has no download or prepare steps to list
        entry = rec.progress.pulls.get(rec.pull_key or "")
        pulls: list[JobPull] = []
        stage: str | None = "review"
        fraction = entry.fraction if entry is not None else 0.0
    else:
        pulls = sorted((_pull_view(k, rec) for k in _pull_keys(rec)), key=lambda p: (p.fight, p.pull_key))
        stage, fraction = rec.progress.stage, rec.progress.fraction
    return Job(
        id=rec.id,
        kind="review" if review else "ingest",
        report_code=rec.report_code,
        state=JobState(rec.state.value),
        stage=stage,
        pct=100.0 if done else round(min(max(fraction, 0.0), 1.0) * 100, 1),
        pulls=pulls,
        error=failure_for(rec, config or QueueConfig(), now or datetime.now(UTC), eta_s=eta_s),
        points_spent=rec.points_spent if own else None,
        cancel_requested=rec.cancel_requested,
        can_cancel=own and rec.active,
        created_at=rec.created_at,
        started_at=rec.started_at,
        finished_at=rec.finished_at,
        updated_at=rec.updated_at,
    )


# ---------------------------------------------------------------------------
# The event stream
# ---------------------------------------------------------------------------


def sse(event_id: int, event: str, data: BaseModel) -> str:
    """One server-sent event. The JSON is on one line, so ``data:`` needs no continuation lines."""
    return f"id: {event_id}\nevent: {event}\ndata: {data.model_dump_json()}\n\n"


def _changes(old: Job, new: Job) -> list[tuple[str, BaseModel]]:
    """The events that take a client from ``old`` to ``new``, ending with the terminal one."""
    out: list[tuple[str, BaseModel]] = []
    before = {p.pull_key: p for p in old.pulls}
    out.extend(("pull.progress", p) for p in new.pulls if before.get(p.pull_key) != p)
    if (old.state, old.stage, old.pct, old.error, old.cancel_requested) != (
        new.state,
        new.stage,
        new.pct,
        new.error,
        new.cancel_requested,
    ):
        out.append(("job.state", new))
    return [*out, *_terminal(new)]


def _terminal(job: Job) -> list[tuple[str, BaseModel]]:
    if job.state is JobState.done:
        return [("job.done", job)]
    if job.state is JobState.failed:
        failure = job.error or JobFailure(
            code=JobErrorCode.internal_error, message=_DEFAULT_MESSAGES[JobErrorCode.internal_error]
        )
        return [("error", failure)]
    return []


def _is_terminal(job: Job) -> bool:
    return job.state in (JobState.done, JobState.failed, JobState.cancelled)


async def event_stream(
    store: JobStore,
    job_id: str,
    *,
    keepalive_s: float,
    config: QueueConfig | None = None,
    eta: EtaLookup | None = None,
    own: bool = True,
    still_readable: Callable[[], Awaitable[bool]] | None = None,
) -> AsyncIterator[str]:
    """
    The job's server-sent events, as text chunks, until it ends. See the module docstring for the event order.
    ``still_readable`` runs at every keepalive; when it answers False the stream ends there.

    The subscription to ``job_events`` is opened before the first read of the job, and a pending wait for the next
    notification is never cancelled by a timeout (cancelling an async generator's wait would end it); it is kept
    until it completes, and cancelled only when the stream ends.
    """
    seq = 0

    async def view(rec: JobRecord) -> Job:
        return job_view(rec, config, eta_s=await eta(rec) if eta is not None else None, own=own)

    async with store.listen() as notices:
        pending: asyncio.Future[str] | None = None
        try:
            rec = await store.get(job_id)
            if rec is None:
                return
            current = await view(rec)
            seq += 1
            yield sse(seq, "job.state", current)
            for name, payload in _terminal(current):
                seq += 1
                yield sse(seq, name, payload)
            if _is_terminal(current):
                return
            while True:
                if pending is None:
                    pending = asyncio.ensure_future(anext(notices))
                done, _ = await asyncio.wait({pending}, timeout=keepalive_s)
                if done:
                    try:
                        notice = pending.result()
                    except StopAsyncIteration:
                        return  # the subscription ended; the client reconnects and gets the current state
                    pending = None
                    if notice != job_id:
                        continue
                else:
                    if still_readable is not None and not await still_readable():
                        return  # the caller lost access to the report
                    yield ": keepalive\n\n"
                rec = await store.get(job_id)
                if rec is None:
                    return
                latest = await view(rec)
                for name, payload in _changes(current, latest):
                    seq += 1
                    yield sse(seq, name, payload)
                current = latest
                if _is_terminal(current):
                    return
        finally:
            if pending is not None and not pending.done():
                pending.cancel()
            if pending is not None:
                with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration, Exception):
                    await pending


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


def get_queue(request: Request) -> JobQueue:
    queue: JobQueue = request.app.state.jobs
    return queue


Queue = Annotated[JobQueue, Depends(get_queue)]

_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorBody, "description": "Signing in is needed for this (not_signed_in)"},
    403: {"model": ErrorBody, "description": "CSRF check failed (csrf_failed), or not your job (not_your_job)"},
    404: {"model": ErrorBody, "description": "No such job, or a report you cannot read"},
    422: {"model": ErrorBody, "description": "Invalid body or parameter (bad_request)"},
    429: {
        "model": BudgetWaitBody,
        "description": "No WCL points free to check access to the report now (budget_exhausted); see wait_s",
    },
    503: {"model": ErrorBody, "description": "Warcraft Logs could not answer the access check (wcl_unavailable)"},
}
_READ_ERRORS = {k: v for k, v in _ERRORS.items() if k not in (401, 403)}  # a visitor may read a job

# The events route's response class is an event stream, which FastAPI would also name as the media type of its errors.
_JSON_ERRORS: dict[int | str, dict[str, Any]] = {
    status: {
        "description": r["description"],
        "content": {"application/json": {"schema": {"$ref": f"#/components/schemas/{r['model'].__name__}"}}},
    }
    for status, r in _READ_ERRORS.items()
}
_JSON_ERRORS[503] = {
    **_JSON_ERRORS[503],
    "description": "Warcraft Logs could not answer the access check (wcl_unavailable), or this server has too many "
    "job streams open (too_many_streams): read the job with GET /v1/jobs/{id} instead",
}

router = APIRouter(prefix="/v1", tags=["jobs"])


class EventStreamResponse(StreamingResponse):
    """A server-sent event stream (`text/event-stream`); the class names the media type in the OpenAPI document."""

    media_type = "text/event-stream"


async def _job_of_kind(queue: JobQueue, job_id: str, kinds: frozenset[JobKind]) -> JobRecord:
    """A job by ID. Jobs of other kinds (process jobs always) are internal and answer like a missing one."""
    rec = await queue.store.get(job_id)
    if rec is None or rec.kind not in kinds:
        raise ApiError(404, "job_not_found", "No such job.")
    return rec


_FOLLOWABLE = frozenset({JobKind.INGEST, JobKind.REVIEW})


async def _readable_job(
    request: Request, queue: JobQueue, job_id: str, kinds: frozenset[JobKind] = _FOLLOWABLE
) -> JobRecord:
    """A job the caller may follow: they can read its report (anyone who can may, not only who started it)."""
    rec = await _job_of_kind(queue, job_id, kinds)
    try:
        await require_readable(request, rec.report_code)
    except ReportNotFoundError:
        # The same answer as for no job at all: a job ID must not tell that its report exists once it is unreadable.
        raise ApiError(404, "job_not_found", "No such job.") from None
    return rec


def _written(request: Request, code: str, fights: list[int] | None) -> bool:
    """
    Whether every pull asked for is already loaded: in the event store with its records stored under the current
    inputs. A whole-report request (no fights) is never \"written\", since the report's pulls are not known without
    asking Warcraft Logs. Records built from older inputs (a records version bump, an edited encounter file) do not
    count, so the ingest's process job rebuilds them rather than the first read of the pull.
    """
    if not fights:
        return False
    data = request.app.state.ctx.data
    try:
        keys = {f"{code}:{f}" for f in fights}
        return data.records_stored_among(keys) == keys
    except Exception:  # noqa: BLE001 - not knowing means loading it
        logger.warning("Could not check whether the pulls of %s are loaded", code, exc_info=True)
        return False


@router.post(
    "/reports",
    response_model=IngestResponse,
    status_code=202,
    dependencies=[Depends(csrf)],
    responses={
        200: {
            "model": IngestResponse,
            "description": "Every pull asked for is already loaded (`ready`, no job), or a queued or running ingest "
            "already covers the request (`job`, whoever started it)",
        },
        **_ERRORS,
        400: {"model": ErrorBody, "description": "Not a report code or URL (bad_source, bad_fights)"},
        404: {
            "model": ErrorBody,
            "description": "A report you cannot read (report_not_found), or a signed-out visitor named a fight that is "
            "not a boss pull of the report (pull_not_found)",
        },
        429: {
            "model": BudgetWaitBody | VisitorQueueFullBody,
            "description": "No WCL points free to check access or read the report's pulls now (budget_exhausted, "
            "BudgetWaitBody), or too many signed-out visitors' pulls are loading (visitor_queue_full, "
            "VisitorQueueFullBody); each with wait_s",
        },
        503: {
            "model": ErrorBody,
            "description": "Warcraft Logs could not answer (wcl_unavailable), the job queue is down (queue_unavailable), "
            "or there is no report cache to check a visitor's pull against (lookup_unavailable)",
        },
    },
)
async def start_ingest(body: IngestRequest, request: Request, response: Response, user: Caller, queue: Queue) -> Any:
    """
    Open pulls of a report, or all of it. The caller must be able to read the report (404 `report_not_found`
    otherwise). A pull that is already loaded answers `ready` with no job. One that is loading answers the running job
    (200), also for a caller who did not start it: they may follow it but not cancel it. Otherwise a job is queued
    (202); it fetches with the caller's own Warcraft Logs token when they have one, else with the app's. A signed-out
    visitor may open one pull of a public report, on the app's token and the visitors' shared allowance of the
    budget; it must be a boss pull the report lists (404 `pull_not_found`), and it fails as `expired` if it has not
    started loading within an hour. A request for more needs sign-in (401 `not_signed_in`).
    """
    code, fights = parse_source(body.source, body.fights)
    if user is None and (fights is None or len(fights) != 1):
        raise NotSignedInError("Sign in with Warcraft Logs to load more than one pull at a time.")
    await require_readable(request, code)
    if _written(request, code, fights):
        response.status_code = 200
        return IngestResponse(ready=True, job=None)
    if user is None and fights is not None and (refusal := await _visitor_fight(request, code, fights[0])) is not None:
        return refusal
    spec = await _spec_for(request, user, code, fights)
    if user is None and (refusal := await _visitor_room(queue, spec)) is not None:
        return refusal
    try:
        queued = await queue.enqueue(spec, requested_by=user.id if user is not None else None)
    except Exception:
        logger.exception("Could not queue an ingest of report %s", code)
        raise ApiError(503, "queue_unavailable", "The job queue is unavailable; try again shortly.") from None
    if not queued.created:
        response.status_code = 200
    job = job_view(
        queued.job,
        queue.config,
        eta_s=await request_eta(request)(queued.job),
        own=_owns(user, queued.job),
    )
    return IngestResponse(ready=False, job=job)


def _boss_fights(code: str, meta: dict[str, Any] | None) -> set[int]:
    """The boss fights report metadata lists (trash fights are not pulls)."""
    if meta is None:
        return set()
    pulls, _ = parse_report_meta(code, meta)
    return {p.fight_id for p in pulls if p.encounter_id != 0}


async def _visitor_fight(request: Request, code: str, fight: int) -> JSONResponse | None:
    """
    Check that the fight a visitor names is a boss pull of the report: in its cached metadata, else in the metadata
    the report lookup serves (a WCL request only when the cached copy is stale). Returns the 429 `budget_exhausted`
    refusal when that request has no points.

    Raises:
        ApiError: 404 ``pull_not_found`` when the report lists no such boss fight; 503 when WCL cannot answer.
    """
    if auth_service(request) is None:
        return None  # an app built without sign-in (unit tests) checks neither access nor pulls
    ctx = request.app.state.ctx
    if ctx.raw is None:
        raise ApiError(503, "lookup_unavailable", "This server has no report cache to check the pull against.")
    cached = await asyncio.to_thread(ctx.raw.report_meta, code)
    if fight in _boss_fights(code, cached):
        return None
    config, clock = lookup.get_lookup_config(request), lookup.get_clock(request)
    if cached is not None and lookup.is_fresh(cached, clock(), config):
        raise ApiError(404, "pull_not_found", f"Report {code} has no boss pull {fight}.")
    try:
        meta = await lookup.report_metadata(
            request,
            code,
            None,
            ctx,
            get_budget(request),
            config,
            clock,
        )
    except lookup.BudgetWaitError as wait:
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(max(1, math.ceil(wait.wait_s))), "Cache-Control": "no-store"},
            content=BudgetWaitBody(
                code="budget_exhausted",
                message="Warcraft Logs has no points to spare right now. Try again shortly.",
                wait_s=wait.wait_s,
            ).model_dump(),
        )
    if fight not in _boss_fights(code, meta):
        raise ApiError(404, "pull_not_found", f"Report {code} has no boss pull {fight}.")
    return None


async def _visitor_room(queue: JobQueue, spec: IngestReport) -> JSONResponse | None:
    """
    The refusal for a visitor's new ingest (429 `visitor_queue_full`, with a wait to suggest), or None. Refused while ``KHADBOT_VISITOR_MAX_JOBS`` visitor ingests are
    already queued, running or waiting for points. A request an active ingest already covers passes: it queues nothing.
    """
    limit = ApiConfig().visitor_max_jobs
    if await queue.store.active_visitor_ingests() < limit:
        return None
    if covering_ingest(await queue.store.active_ingests(spec.code), spec) is not None:
        return None
    return JSONResponse(
        status_code=429,
        headers={"Retry-After": str(math.ceil(VISITOR_RETRY_S)), "Cache-Control": "no-store"},
        content=VisitorQueueFullBody(
            code="visitor_queue_full",
            message="Many pulls are being opened right now. Try again shortly, or sign in to open yours.",
            wait_s=VISITOR_RETRY_S,
        ).model_dump(),
    )


async def _spec_for(request: Request, user: User | None, code: str, fights: list[int] | None) -> IngestReport:
    """The ingest to queue: on the user's own WCL token when they have one, else the app's; a visitor's is marked."""
    if user is None:
        return IngestReport(code=code, fights=fights, auth=AppAuth(), visitor=True)
    service = request.app.state.auth
    auth = UserAuth(user_id=user.id) if await service.tokens.has_tokens(user.id) else AppAuth()
    return IngestReport(code=code, fights=fights, auth=auth)


def _owns(user: User | None, rec: JobRecord) -> bool:
    """Whether the caller started the job. A visitor owns nothing, and a job nobody requested has no owner."""
    return user is not None and rec.requested_by is not None and rec.requested_by == user.id


@router.get("/jobs/{job_id}", response_model=Job, responses=_READ_ERRORS)
async def get_job(job_id: str, request: Request, user: Caller, queue: Queue) -> Job:
    """
    An ingest or review job on a report you can read, signed in or not: its state, per-pull steps (ingests) and typed
    error.
    """
    rec = await _readable_job(request, queue, job_id)
    return job_view(rec, queue.config, eta_s=await request_eta(request)(rec), own=_owns(user, rec))


@router.post("/jobs/{job_id}/cancel", response_model=Job, dependencies=[Depends(csrf)], responses=_ERRORS)
async def cancel_job(job_id: str, request: Request, user: SignedIn, queue: Queue) -> Job:
    """
    Cancel an ingest or review you started (403 `not_your_job` for anyone else who follows it). A queued job is
    dropped at once; a running one shows `cancel_requested` until it stops: an ingest at its next page, a review before
    its next model call, with no findings cached. A finished job is returned unchanged.
    """
    rec = await _readable_job(request, queue, job_id)
    if rec.requested_by != user.id:
        raise ApiError(403, "not_your_job", "Only the person who started this can stop it.")
    cancelled = await queue.cancel(job_id)
    if cancelled is None:
        raise ApiError(404, "job_not_found", "No such job.")
    return job_view(cancelled, queue.config, eta_s=await request_eta(request)(cancelled), own=True)


def _access_recheck(request: Request, code: str) -> Callable[[], Awaitable[bool]]:
    """
    The keepalive's access check for a stream on report ``code``: the caller's session and the one access rule, as
    every report route applies them. Only a definite "not readable" ends the stream; a check WCL or the budget cannot
    answer now keeps it until the next keepalive.
    """

    async def still_readable() -> bool:
        try:
            await require_readable(request, code)
        except ReportNotFoundError:
            logger.info("A job stream on %s closed: the caller can no longer read the report", code)
            return False
        except (WclUnavailableError, AccessBudgetError):
            return True
        return True

    return still_readable


@router.get(
    "/jobs/{job_id}/events",
    response_model=None,
    response_class=EventStreamResponse,
    responses={
        200: {
            "description": "Server-sent events: `job.state` (a Job; always first), `pull.progress` (a JobPull), "
            "`job.done` (a Job) and `error` (a JobFailure). The stream closes after `job.done`, `error`, or a "
            "`job.state` whose state is `cancelled`.",
        },
        **_JSON_ERRORS,
    },
)
async def job_events(job_id: str, request: Request, user: Caller, queue: Queue) -> StreamingResponse:
    """
    Follow a job on a report you can read, signed in or not, as server-sent events. A reconnecting client gets the
    current state first.
    """
    rec = await _readable_job(request, queue, job_id)
    settings = ApiConfig()
    state = request.app.state
    if getattr(state, "job_streams", 0) >= settings.sse_max_streams:
        raise ApiError(
            503, "too_many_streams", "Too many live job streams are open. Read the job with GET /v1/jobs/{id} for now."
        )
    stream = event_stream(
        queue.store,
        job_id,
        keepalive_s=settings.sse_keepalive_s,
        config=queue.config,
        eta=request_eta(request),
        own=_owns(user, rec),
        still_readable=_access_recheck(request, rec.report_code),
    )

    async def counted() -> AsyncIterator[str]:
        state.job_streams = getattr(state, "job_streams", 0) + 1
        try:
            async for chunk in stream:
                yield chunk
        finally:
            state.job_streams -= 1

    return StreamingResponse(
        counted(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
