"""
jobs/run.py

The job functions: ``run_ingest_report``, ``run_process_pull`` and ``run_review_pull`` do the work a job spec
names, report progress through a ``Progress``, and can be run twice (the second run writes nothing new). The CLI
calls them directly; the queue calls them through ``run_job``.

Everything a job needs beyond its spec comes from a ``JobContext``: the stores, the WCL client and the token
resolver. A spec never holds a token; ``TokenResolver`` turns its ``auth`` into a WCL token provider when the job
runs: in hosted mode ``UserTokenResolver`` loads a signed-in user's own token; local mode resolves app auth only.

The ingest job only fetches: it writes raw pages and one fetch manifest per pull, never the event store. The
process job normalizes the pages its pull's manifest names into the event store (or keeps the stored events when the
pages expired), then builds the records. The queue runs a process job for every pull an ingest leaves ready; the CLI
runs them one after another.

Progress sequence per job (pull-level events carry the pull key; job-level events carry None). Several pulls of one
ingest are fetched at once, so their "fetched" events interleave:

    IngestReport   ("ingest", None, 0), then per pull what ``fetch_report`` reports ("fetched <spec>", fraction of
                   the pull's specs done), then ("ingest", None, 1)
    ProcessPull    ("normalizing", pull, 0), ("normalizing", pull, 1), ("records", pull, 0), ("records", pull, 1),
                   then, with a read-model projector, ("project", pull, 0), ("project", pull, 1)
    ReviewPull     ("review", pull, 0), then one event as each model call starts, creeping towards 0.95 as the
                   analyst's step budget is used, then ("review", pull, 1)

The review's events before each model call are its cancellation checkpoints: a ``Progress`` that raises there (the
queue's ``ProgressWriter`` raises ``JobCancelled`` once a cancel was requested) stops the review before that call, so
no findings are cached. Each finished call's usage is recorded as it ends, before the next checkpoint. Once the
analysis has returned, the review is complete and its last event never stops it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from langchain_core.callbacks import AsyncCallbackHandler
from pydantic import BaseModel

from khadbot import llm_factory, wiring
from khadbot.auth.errors import WclSignInRequiredError, WclUnavailableError
from khadbot.encounter.analysis.night import PullNight
from khadbot.encounter.analyst import ModelMismatchError, UsageCallback, review_pull
from khadbot.encounter.analyst.graph import STEP_BUDGETS
from khadbot.encounter.config_files import (
    fetch_filter_inputs,
    load_all_encounters,
    load_cooldowns,
    load_replay_auras,
)
from khadbot.encounter.digest import PullRecords
from khadbot.encounter.evidence import EncounterData
from khadbot.encounter.findings import FindingsStore
from khadbot.encounter.ingest import EventsOutcome, add_replay_auras, fetch_report, process_pull_events
from khadbot.encounter.ingest.fetch import RawPageCache, TokenProvider
from khadbot.encounter.models import IngestResult, Pull, PullFindings
from khadbot.encounter.records_store import ReadModelProjector
from khadbot.encounter.store import EventStore
from khadbot.jobs.progress import JobCancelled, NullProgress, Progress, PullDescriber, PullInfo
from khadbot.jobs.specs import AppAuth, Auth, IngestReport, JobSpec, ProcessPull, ReviewPull, UserAuth
from khadbot.jobs.usage import UsageLedger, record_llm_usage
from khadbot.wcl.client import WarcraftLogsClient

logger = logging.getLogger(__name__)

__all__ = [
    "JobContext",
    "JobError",
    "LocalTokenResolver",
    "ModelMismatchError",
    "ProcessPullResult",
    "TransientJobError",
    "ReviewPullResult",
    "TokenResolver",
    "UserAuthUnavailableError",
    "UserTokenResolver",
    "UserTokenSource",
    "default_filter_kwargs",
    "default_token_resolver",
    "process_specs_for",
    "run_ingest_report",
    "run_job",
    "run_process_pull",
    "run_review_pull",
]

# ---------------------------------------------------------------------------
# Errors and results
# ---------------------------------------------------------------------------


class JobError(Exception):
    """A job could not run; the message is safe to show the user."""


class TransientJobError(JobError):
    """
    A job failed for a reason that may pass (a sign-in that could not be renewed just now); the queue retries it.
    ``retry_after_s`` is the wait the service asked for (WCL's ``Retry-After``), when it gave one.
    """

    def __init__(self, message: str = "", retry_after_s: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class UserAuthUnavailableError(JobError):
    """A job asked for a signed-in user's WCL token and this deployment has no way to resolve one."""


class ProcessPullResult(BaseModel):
    pull_key: str
    # "written" (normalized and stored), "unchanged" (normalized; already stored as is) or "kept" (no fetched pages
    # to normalize, such as expired raw pages; the stored events were used as they are)
    events: EventsOutcome
    records_written: bool  # False when the records were already stored (a repeat run)
    projected: bool  # the read models were projected (hosted mode with a projector)


class ReviewPullResult(BaseModel):
    pull_key: str
    findings: PullFindings
    cached: bool  # the findings came from the findings store: no model call was made
    partial: bool  # the analysis was partial or unstructured, so it was not cached


# ---------------------------------------------------------------------------
# Token resolution
# ---------------------------------------------------------------------------


class TokenResolver(Protocol):
    """Turns a spec's ``auth`` into the ``TokenProvider`` ingest fetches with (None means the app token)."""

    async def provider_for(self, auth: Auth) -> TokenProvider | None: ...


class LocalTokenResolver:
    """Local mode: there are no signed-in users, so only app auth resolves."""

    async def provider_for(self, auth: Auth) -> TokenProvider | None:
        if isinstance(auth, AppAuth):
            return None
        raise UserAuthUnavailableError(
            f"Cannot fetch as user '{auth.user_id}': local mode has no signed-in users. Use app auth."
        )


class UserTokenSource(Protocol):
    """Signed-in users' WCL access tokens (``auth.tokens.WclTokens``): loaded and refreshed when asked."""

    async def access_token(self, user_id: str, *, force_refresh: bool = False) -> str: ...


class UserTokenResolver:
    """
    Resolves ``UserAuth`` to the user's own WCL token, loaded (and refreshed if expired) on every request ingest
    makes, so a long job never runs on a stale token and the token never sits in the job's payload.

    Args:
        tokens: Builds the token source on first use. None from it means this deployment has no signed-in
            users, as in local mode. App auth never calls it.
    """

    def __init__(self, tokens: Callable[[], UserTokenSource | None]) -> None:
        self._factory = tokens
        self._source: UserTokenSource | None = None

    def _tokens(self, auth: UserAuth) -> UserTokenSource:
        if self._source is None:
            self._source = self._factory()
        if self._source is None:
            raise UserAuthUnavailableError(
                f"Cannot fetch as user '{auth.user_id}': local mode has no signed-in users. Use app auth."
            )
        return self._source

    async def provider_for(self, auth: Auth) -> TokenProvider | None:
        """
        None for app auth; for user auth, a provider that returns the user's current access token.

        Raises:
            UserAuthUnavailableError: The user has no usable WCL sign-in (never signed in, or it was revoked), or
                this deployment has no signed-in users. Raised before the job does any work.
            JobError: WCL could not renew the sign-in just now; the job can be retried.
        """
        if isinstance(auth, AppAuth):
            return None
        source = self._tokens(auth)
        user_id = auth.user_id
        await _user_token(source, user_id)  # fail before any work when the sign-in is unusable

        async def provider() -> str:
            return await _user_token(source, user_id)

        return provider


async def _user_token(source: UserTokenSource, user_id: str) -> str:
    try:
        return await source.access_token(user_id)
    except WclSignInRequiredError:
        raise UserAuthUnavailableError(
            f"User '{user_id}' has no usable Warcraft Logs sign-in; they need to sign in again."
        ) from None
    except WclUnavailableError:
        raise TransientJobError(
            "Warcraft Logs could not renew the user's sign-in just now; retry the job later."
        ) from None


def default_token_resolver() -> TokenResolver:
    """The configured resolver: users' own tokens in hosted mode (built on the first ``UserAuth``), else app only."""
    return UserTokenResolver(wiring.user_tokens)


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------


def default_filter_kwargs() -> dict:
    """Fetch-filter inputs from the cooldown registries, every authored encounter file and the replay aura list."""
    return fetch_filter_inputs(
        load_cooldowns("defensive"),
        load_cooldowns("offensive"),
        load_all_encounters(),
        utility=load_cooldowns("utility"),
        replay=load_replay_auras(),
    )


@dataclass
class JobContext:
    """
    What the job functions run against. Every field left None is built on first use from the configuration, so a
    caller names only what it replaces (tests: stores, client, filters; the worker: the resolver and projector).
    """

    data: EncounterData | None = None  # records, annotation cache and event store the analysis reads
    store: EventStore | None = None  # what ingest reads (a metadata refresh); None is the wired event store
    cache: RawPageCache | None = None  # where ingest writes raw pages and process reads them; None is the wired cache
    findings: FindingsStore | None = None
    client: WarcraftLogsClient | None = None  # None: ingest opens one from the app credentials when it needs WCL
    filters: Callable[[], Mapping[str, Any]] = default_filter_kwargs
    batch: bool = True  # the small specs of several pulls in one request each (fetch_batches)
    resolver: TokenResolver = field(default_factory=lambda: default_token_resolver())
    projector: ReadModelProjector | None = field(default_factory=wiring.read_model_projector)
    # Where a review writes each model call's tokens, and whom the rows are for (``jobs.usage``). The queue fills
    # these in from the job row; the CLI leaves them None.
    usage: UsageLedger | None = None
    job_id: str | None = None
    user_id: str | None = None
    # Called with the WCL points an ingest measured when its fetch ends, also when it raises: the queue settles the
    # budget and writes the ledger from it, so a failed or cancelled ingest is still accounted for.
    on_wcl_points: Callable[[float], None] | None = None
    # Called once just before an ingest's first WCL request: a run that fails without it spent no points.
    on_wcl_start: Callable[[], None] | None = None

    def encounter_data(self) -> EncounterData:
        if self.data is None:
            self.data = wiring.encounter_data()
        return self.data

    def event_store(self) -> EventStore:
        if self.store is None:
            self.store = wiring.event_store()
        return self.store

    def raw_cache(self) -> RawPageCache:
        if self.cache is None:
            self.cache = wiring.raw_cache()
        return self.cache

    def findings_store(self) -> FindingsStore:
        if self.findings is None:
            self.findings = wiring.findings_store()
        return self.findings


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------


async def run_ingest_report(
    spec: IngestReport, ctx: JobContext | None = None, progress: Progress | None = None
) -> IngestResult:
    """
    Fetch the raw pages of the report named by ``spec`` and write each completed pull's fetch manifest; nothing is
    normalized here. Every pull in the result's ``pulls`` and ``skipped`` is ready to process: ``pulls`` had pages or
    a manifest written by this run, ``skipped`` were already fetched with the same specs. A queue enqueues a
    ``ProcessPull`` for each (``process_specs_for``). A repeat run with every page cached makes no WCL request and
    writes nothing. Raises ``UserAuthUnavailableError`` before any work when the token cannot be resolved.
    """
    ctx = ctx or JobContext()
    progress = progress or NullProgress()
    token_provider = await ctx.resolver.provider_for(spec.auth)
    progress.report("ingest", None, 0.0)
    if spec.replay_auras == "only":
        result = await _run_replay_auras(spec, ctx, token_provider)
        progress.report("ingest", None, 1.0)
        return result

    def describe(pulls: Sequence[Pull]) -> None:
        if isinstance(progress, PullDescriber):
            progress.describe(
                [
                    PullInfo(
                        pull_key=p.pull_key,
                        encounter_id=p.encounter_id,
                        encounter_name=p.encounter_name,
                        difficulty=p.difficulty,
                    )
                    for p in pulls
                ]
            )

    fetched = await fetch_report(
        spec.code,
        spec.fights,
        store=ctx.event_store(),
        cache=ctx.raw_cache(),
        client=ctx.client,
        offline=spec.offline,
        refresh_meta=spec.refresh_meta,
        progress=lambda pull, stage, pct: progress.report(stage, pull, pct),
        token_provider=token_provider,
        batch=ctx.batch,
        on_pulls=describe,
        on_points_spent=ctx.on_wcl_points,
        on_wcl_start=ctx.on_wcl_start,
        replay_auras=spec.replay_auras == "with",
        **ctx.filters(),
    )
    progress.report("ingest", None, 1.0)
    return IngestResult(
        report_code=spec.code,
        pulls=fetched.written,
        skipped=fetched.cached,
        failed=fetched.failed,
        points_spent=fetched.points_spent,
    )


async def _run_replay_auras(spec: IngestReport, ctx: JobContext, token_provider: TokenProvider | None) -> IngestResult:
    """
    Add the replay aura tables to the pulls of ``spec`` that a live watch's ingests loaded without them
    (``add_replay_auras``). The result names no pull, so nothing is processed after it, and a request that fails fails
    nothing: the pull goes on reading as not recorded.
    """
    filters = ctx.filters()
    added = await add_replay_auras(
        spec.code,
        spec.fights,
        cache=ctx.raw_cache(),
        store=ctx.event_store(),
        control_spell_ids=filters.get("control_spell_ids"),
        movement_spell_ids=filters.get("movement_spell_ids"),
        client=ctx.client,
        token_provider=token_provider,
        pending_only=True,
        on_points_spent=ctx.on_wcl_points,
        on_wcl_start=ctx.on_wcl_start,
    )
    return IngestResult(report_code=spec.code, pulls=[], skipped=[], failed={}, points_spent=added.points_spent)


def process_specs_for(result: IngestResult) -> list[ProcessPull]:
    """The ``ProcessPull`` specs to run after an ingest job: one per ready pull, newly fetched or not."""
    return [ProcessPull(pull_key=key) for key in [*result.pulls, *result.skipped]]


async def run_process_pull(
    spec: ProcessPull, ctx: JobContext | None = None, progress: Progress | None = None
) -> ProcessPullResult:
    """
    Normalize the pull's fetched raw pages into the event store, annotate it, build its records and store them; with
    a read-model projector, project its read models.

    Normalizing reads the pages the pull's fetch manifest names (never pages derived from the authored files now) and
    writes the event store only when the result differs from what is stored. Without fetched pages (raw pages
    expired, or a pull fetched before manifests existed) the stored events are final. Normalizing and building run in
    worker threads. A repeat run finds the events, the annotation and the records stored and writes nothing. Raises
    ``PullNotFetchedError`` (a ``KeyError``) when the pull has neither fetched pages nor stored events.
    """
    ctx = ctx or JobContext()
    progress = progress or NullProgress()
    data = ctx.encounter_data()
    code = spec.pull_key.rpartition(":")[0]
    progress.report("normalizing", spec.pull_key, 0.0)
    events = await asyncio.to_thread(process_pull_events, data.store, ctx.raw_cache(), spec.pull_key)
    progress.report("normalizing", spec.pull_key, 1.0)
    stored = _stored_records(data, code)
    progress.report("records", spec.pull_key, 0.0)
    records = await asyncio.to_thread(data.records, spec.pull_key)
    progress.report("records", spec.pull_key, 1.0)
    projected = False
    if ctx.projector is not None:
        progress.report("project", spec.pull_key, 0.0)
        await ctx.projector.project(records, await asyncio.to_thread(_night, data, records))
        progress.report("project", spec.pull_key, 1.0)
        projected = True
    return ProcessPullResult(
        pull_key=spec.pull_key,
        events=events,
        records_written=_stored_records(data, code) != stored,
        projected=projected,
    )


def _night(data: EncounterData, records: PullRecords) -> PullNight | None:
    """
    The night view's data for a pull, or None when it can't be worked out: the pull's records and its other read-model
    rows are not lost to it, and the next projection tries again.
    """
    try:
        return data.night(records)
    except Exception:
        logger.exception("Could not work out the night data of %s", records.pull.pull_key)
        return None


def _stored_records(data: EncounterData, code: str) -> set[str]:
    return set(data.records_store.keys(code)) if data.records_store is not None else set()


class _BeforeModelCall(AsyncCallbackHandler):
    """
    Calls ``check`` as each model call starts. What it raises (``JobCancelled``, a ``BaseException``) propagates out
    of the model call before the model is asked, and out of the analysis, which catches only ``Exception``.
    """

    raise_error = True
    run_inline = False  # gathered with the other handlers, so each still runs; ``gather`` raises what ``check`` did

    def __init__(self, check: Callable[[], None]) -> None:
        self._check = check

    async def on_chat_model_start(self, serialized: dict[str, Any], messages: Any, **kwargs: Any) -> None:
        self._check()

    async def on_llm_start(self, serialized: dict[str, Any], prompts: Any, **kwargs: Any) -> None:
        self._check()


async def run_review_pull(
    spec: ReviewPull, ctx: JobContext | None = None, progress: Progress | None = None
) -> ReviewPullResult:
    """
    Run the analyst's standard review of one pull and cache the findings, or return the cached ones (no model call,
    nothing written). Raises ``KeyError`` for a pull that is not ingested and ``ModelMismatchError`` when
    ``spec.model`` is not the configured analyst model. Raises ``JobCancelled`` from ``progress`` before a model call
    once the job was cancelled; nothing is cached then.
    """
    ctx = ctx or JobContext()
    progress = progress or NullProgress()
    progress.report("review", spec.pull_key, 0.0)
    calls = 0
    budget = STEP_BUDGETS[spec.depth] + 1  # the rounds the analyst may use, and the final submission

    def before_call() -> None:  # the checkpoint: a cancelled job's progress raises here, before the call
        progress.report("review", spec.pull_key, min(0.95, calls / budget))

    async def on_call(model: str, usage: Mapping[str, Any]) -> None:
        nonlocal calls
        calls += 1
        if ctx.usage is not None:
            await record_llm_usage(
                ctx.usage,
                model=model,
                usage=usage,
                job_id=ctx.job_id,
                user_id=ctx.user_id,
                report_code=spec.pull_key.rpartition(":")[0],
            )

    callback = UsageCallback(on_call, default_model=spec.model or llm_factory.resolve_model(role="analyst").model)
    out = await review_pull(
        spec.pull_key,
        depth=spec.depth,
        store=ctx.encounter_data(),
        findings=ctx.findings_store(),
        expected_model_id=spec.model,
        callbacks=[callback, _BeforeModelCall(before_call)],
    )
    with contextlib.suppress(JobCancelled):  # the findings are cached: a cancel asked for now comes too late
        progress.report("review", spec.pull_key, 1.0)
    return ReviewPullResult(pull_key=spec.pull_key, findings=out.findings, cached=out.cached, partial=out.partial)


async def run_job(
    spec: JobSpec, ctx: JobContext | None = None, progress: Progress | None = None
) -> IngestResult | ProcessPullResult | ReviewPullResult:
    """Run the job function a spec names."""
    if isinstance(spec, IngestReport):
        return await run_ingest_report(spec, ctx, progress)
    if isinstance(spec, ProcessPull):
        return await run_process_pull(spec, ctx, progress)
    return await run_review_pull(spec, ctx, progress)
