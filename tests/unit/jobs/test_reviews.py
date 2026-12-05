"""
tests/unit/jobs/test_reviews.py

Review jobs on the queue: the rolling quota, and a worker running one with the usage ledger writing a row per model
call with the job, user and model. Claiming a review against the quota is in the ``jobs`` store contract
(tests/helpers/jobs/store_contract.py).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from helpers.encounter.review_fakes import respond
from helpers.fake_scripts import USAGE, calls, fake_model
from helpers.jobs.memory_backends import MemoryJobBackend, MemoryUsageLedger, memory_watch_store
from helpers.jobs.synth_queue import synth_env
from procrastinate.testing import InMemoryConnector

from khadbot.config import QueueConfig, reset_config
from khadbot.encounter.findings import SqliteFindingsStore
from khadbot.jobs import ReviewPull
from khadbot.jobs.queue import JobQueue
from khadbot.jobs.reviews import REVIEW_WINDOW, quota_from
from khadbot.jobs.status import JobState, JobStore

NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
PULL = "SYNTH01:1"

# ---------------------------------------------------------------------------
# Quota
# ---------------------------------------------------------------------------


def test_a_quota_with_room_has_no_next_slot():
    q = quota_from([NOW, NOW + timedelta(hours=1)], limit=3)
    assert (q.limit, q.used, q.remaining, q.next_slot_at) == (3, 2, 1, None)


def test_a_full_quota_frees_a_slot_when_the_oldest_counted_review_ages_out():
    times = [NOW, NOW + timedelta(hours=1), NOW + timedelta(hours=2)]
    q = quota_from(times, limit=2)  # three counted against two: the second-oldest must age out
    assert (q.remaining, q.next_slot_at) == (0, NOW + timedelta(hours=1) + REVIEW_WINDOW)


def test_a_limit_of_zero_allows_nothing_and_never_frees():
    q = quota_from([], limit=0)
    assert (q.remaining, q.next_slot_at) == (0, None)


# ---------------------------------------------------------------------------
# A worker running a review
# ---------------------------------------------------------------------------


@pytest.fixture
def analyst(role_fakes, monkeypatch):
    monkeypatch.setenv("ANALYST_MODEL", "test-analyst")
    reset_config()
    model = fake_model(respond, model_name="test-analyst", usage=USAGE)
    role_fakes["analyst"] = model
    yield model
    reset_config()


@pytest.fixture
def queue_env(tmp_path, analyst):
    env = synth_env(tmp_path)
    env.context.findings = SqliteFindingsStore(tmp_path / "findings.sqlite")
    ledger = MemoryUsageLedger()
    backend = MemoryJobBackend()
    queue = JobQueue(
        JobStore(backend),
        InMemoryConnector(),
        watches=memory_watch_store(),
        config=QueueConfig(max_retries=1, retry_backoff_s=0, progress_interval_s=0.01),
        context_factory=lambda: env.context,
        usage=ledger,
    )
    return env, queue, backend, ledger


async def drain(queue):
    async with queue.open():
        await queue.run_worker(wait=False, listen_notify=False, install_signal_handlers=False)


async def ingest(env):
    from helpers.jobs.ingest import fetch_and_normalize

    from khadbot.jobs import IngestReport

    await fetch_and_normalize(IngestReport(code="SYNTH01", offline=True), env.context)


async def test_a_review_job_writes_findings_and_one_usage_row_per_model_call(queue_env, analyst):
    env, queue, backend, ledger = queue_env
    await ingest(env)
    spec = ReviewPull(pull_key=PULL, model="test-analyst")
    async with queue.open():
        queued = await queue.enqueue_review(spec, requested_by="u1", limit=5)
    assert queued.created and queued.quota.used == 1
    await drain(queue)

    row = backend.rows[queued.job.id]
    assert row.state is JobState.DONE and row.progress.pulls[PULL].fraction == 1.0
    assert [f.claim for pf in env.context.findings.for_pull(PULL) for f in pf.findings] == ["The pull was reviewed"]
    assert len(ledger.entries) == len(calls(analyst)) > 0
    for e in ledger.entries:
        assert (e.kind.value, e.model, e.user_id, e.job_id, e.report_code) == (
            "llm",
            "test-analyst",
            "u1",
            queued.job.id,
            "SYNTH01",
        )
        assert (e.input_tokens, e.cached_input_tokens, e.cache_write_tokens, e.output_tokens) == (1000, 400, 100, 200)
        assert e.cost_usd is None  # no price for the test model: tokens recorded, cost unknown


async def test_a_review_on_another_model_fails_before_any_model_call(queue_env, analyst):
    env, queue, backend, ledger = queue_env
    await ingest(env)
    async with queue.open():
        queued = await queue.enqueue_review(ReviewPull(pull_key=PULL, model="other"), requested_by="u1", limit=5)
    await drain(queue)
    row = backend.rows[queued.job.id]
    assert (row.state, row.error_code) == (JobState.FAILED, "model_mismatch")
    assert calls(analyst) == [] and ledger.entries == []
    assert await queue.store.reviews_since("u1", NOW) == []  # failed: the slot is back


async def test_enqueue_review_is_refused_over_the_limit(queue_env):
    env, queue, backend, ledger = queue_env
    async with queue.open():
        a = await queue.enqueue_review(ReviewPull(pull_key="SYNTH01:1"), requested_by="u1", limit=1)
        b = await queue.enqueue_review(ReviewPull(pull_key="SYNTH01:2"), requested_by="u1", limit=1)
    assert a.job is not None and b.job is None
    assert (b.quota.used, b.quota.remaining, b.quota.next_slot_at is not None) == (1, 0, True)
    assert len(backend.rows) == 1
