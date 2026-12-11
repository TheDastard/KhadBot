"""
tests/unit/jobs/test_queue_usage.py

An ingest job writes its measured WCL points to the usage ledger when it settles, the same figure the WCL budget
settles to, also when it failed or was cancelled; every run that spent points writes its own row, a run the queue
retries included; offline ingests and process
jobs write nothing; a failing ledger never changes how the job ended.
"""

from __future__ import annotations

import pytest
from helpers.jobs.budget import CountingWclClient, FakeReader, MovableClock, budget_config
from helpers.jobs.memory_backends import MemoryBudgetBackend, MemoryJobBackend, MemoryUsageLedger, memory_watch_store
from helpers.jobs.synth_queue import synth_env
from procrastinate.testing import InMemoryConnector

from khadbot.config import QueueConfig
from khadbot.jobs import IngestReport
from khadbot.jobs.budget_store import BudgetManager
from khadbot.jobs.progress import JobCancelled
from khadbot.jobs.queue import JobQueue
from khadbot.jobs.status import JobState, JobStore
from khadbot.wcl.client import WarcraftLogsNetworkError

CONFIG = QueueConfig(max_retries=1, retry_backoff_s=0, progress_interval_s=0.01)
STEP = 15.0


@pytest.fixture
def env(tmp_path):
    env = synth_env(tmp_path)
    env.context.client = CountingWclClient(STEP)  # type: ignore[assignment]
    return env


def make(env, *, usage, budget=None):
    jobs = MemoryJobBackend()
    queue = JobQueue(
        JobStore(jobs),
        InMemoryConnector(),
        watches=memory_watch_store(),
        config=CONFIG,
        context_factory=lambda: env.context,
        usage=usage,
        budget=budget,
    )
    return queue, jobs


async def drain(queue: JobQueue) -> None:
    async with queue.open():
        await queue.run_worker(wait=False, listen_notify=False, install_signal_handlers=False)


async def test_an_online_ingest_writes_one_wcl_row_with_its_measured_points(env):
    ledger = MemoryUsageLedger()
    queue, jobs = make(env, usage=ledger)
    async with queue.open():
        job = (await queue.enqueue(IngestReport(code="SYNTH01", fights=[1]), requested_by="u1")).job
    await drain(queue)

    assert jobs.rows[job.id].points_spent == STEP
    (row,) = ledger.entries  # the process jobs spent nothing and wrote nothing
    assert (row.kind.value, row.wcl_points, row.job_id, row.run, row.user_id, row.report_code) == (
        "wcl",
        STEP,
        job.id,
        1,
        "u1",
        "SYNTH01",
    )
    assert row.guild_id is None  # nothing fills reports.guild_id yet


async def test_the_ledger_and_the_budget_settle_to_the_same_figure(env):
    ledger = MemoryUsageLedger()
    manager = BudgetManager(
        MemoryBudgetBackend(),
        budget_config(),
        clock=MovableClock(),
        reader=FakeReader(limit=1000, spent=0, reset_in_s=1800),
    )
    queue, _ = make(env, usage=ledger, budget=manager)
    async with queue.open():
        await queue.enqueue(IngestReport(code="SYNTH01", fights=[1]), requested_by="u1")
    await drain(queue)

    (reservation,) = (await manager.state()).reservations
    (row,) = ledger.entries
    assert row.wcl_points == reservation.actual == STEP


async def test_an_offline_ingest_spends_nothing_and_writes_nothing(env):
    ledger = MemoryUsageLedger()
    queue, _ = make(env, usage=ledger)
    async with queue.open():
        await queue.enqueue(IngestReport(code="SYNTH01", offline=True))
    await drain(queue)
    assert ledger.entries == []


async def test_a_failing_ledger_does_not_fail_the_job(env):
    class Broken(MemoryUsageLedger):
        def record(self, entry):
            raise RuntimeError("ledger down")

    queue, jobs = make(env, usage=Broken())
    async with queue.open():
        job = (await queue.enqueue(IngestReport(code="SYNTH01", fights=[1]))).job
    await drain(queue)
    assert jobs.rows[job.id].state is not JobState.FAILED and jobs.rows[job.id].points_spent == STEP


class FailingWclClient(CountingWclClient):
    """Measures ``STEP`` points like the counting stub, but every WCL query raises ``exc``."""

    def __init__(self, exc: BaseException) -> None:
        super().__init__(STEP)
        self.exc = exc

    async def query(self, *args, **kwargs):
        raise self.exc


def failing(env, exc: BaseException) -> IngestReport:
    """An ingest that fails on its first WCL query, after it measured the spend: a metadata refresh asks WCL."""
    env.context.client = FailingWclClient(exc)
    return IngestReport(code="SYNTH01", fights=[1], refresh_meta=True)


@pytest.mark.parametrize(
    ("exc", "state"),
    [(RuntimeError("boom"), JobState.FAILED), (JobCancelled(), JobState.CANCELLED)],
    ids=["failed", "cancelled"],
)
async def test_a_failed_or_cancelled_ingest_writes_the_points_it_spent(env, exc, state):
    spec = failing(env, exc)
    ledger = MemoryUsageLedger()
    queue, jobs = make(env, usage=ledger)
    async with queue.open():
        job = (await queue.enqueue(spec, requested_by="u1")).job
    await drain(queue)

    assert jobs.rows[job.id].state is state
    assert jobs.rows[job.id].points_spent == STEP
    (row,) = ledger.entries
    assert (row.wcl_points, row.job_id, row.user_id) == (STEP, job.id, "u1")


async def test_a_failed_ingest_settles_the_budget_to_its_measured_points(env):
    spec = failing(env, RuntimeError("boom"))
    ledger = MemoryUsageLedger()
    manager = BudgetManager(
        MemoryBudgetBackend(),
        budget_config(),
        clock=MovableClock(),
        reader=FakeReader(limit=1000, spent=0, reset_in_s=1800),
    )
    queue, _ = make(env, usage=ledger, budget=manager)
    async with queue.open():
        await queue.enqueue(spec, requested_by="u1")
    await drain(queue)

    (reservation,) = (await manager.state()).reservations
    (row,) = ledger.entries
    assert row.wcl_points == reservation.actual == STEP


async def test_each_run_of_a_retried_job_writes_its_own_row(env):
    spec = failing(env, WarcraftLogsNetworkError("down"))
    ledger = MemoryUsageLedger()
    queue, jobs = make(env, usage=ledger)  # one retry: two runs, both failing
    async with queue.open():
        job = (await queue.enqueue(spec)).job
    await drain(queue)
    assert jobs.rows[job.id].state is JobState.QUEUED  # the first run will be retried, and wrote its spend
    assert [(e.job_id, e.run, e.wcl_points) for e in ledger.entries] == [(job.id, 1, STEP)]
    await drain(queue)

    assert jobs.rows[job.id].state is JobState.FAILED and jobs.rows[job.id].attempts == 2
    assert [(e.run, e.wcl_points) for e in ledger.entries] == [(1, STEP), (2, STEP)]
