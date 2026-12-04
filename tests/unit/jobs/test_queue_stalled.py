"""
tests/unit/jobs/test_queue_stalled.py

``JobQueue.recover_stalled`` on procrastinate's in-memory connector: a worker that took a job and died (its heartbeat
stopped) leaves the procrastinate job ``doing`` and the ``jobs`` row ``running``. Recovery queues it again while it
has retries left, so the next worker finishes it; out of retries it fails as ``interrupted``; a cancelled one ends
``cancelled``; a live worker's jobs are left alone; an ingest's WCL reservation is settled. Postgres runs the
heartbeat query in tests/integration/hosted/test_queue_pg.py.
"""

from __future__ import annotations

import asyncio
import logging

import pytest
from helpers.jobs.budget import CountingWclClient, FakeReader, MovableClock, budget_config
from helpers.jobs.memory_backends import MemoryBudgetBackend, MemoryJobBackend, memory_watch_store
from helpers.jobs.synth_queue import synth_env
from procrastinate.testing import InMemoryConnector

from khadbot.config import QueueConfig
from khadbot.jobs import IngestReport
from khadbot.jobs.budget_store import BudgetManager
from khadbot.jobs.queue import JobQueue
from khadbot.jobs.status import JobState, JobStore

CONFIG = QueueConfig(max_retries=2, retry_backoff_s=0, progress_interval_s=0.01, stalled_after_s=60)


@pytest.fixture
def env(tmp_path):
    return synth_env(tmp_path)


def make(env, config: QueueConfig = CONFIG, budget: BudgetManager | None = None):
    jobs = MemoryJobBackend()
    connector = InMemoryConnector()
    queue = JobQueue(
        JobStore(jobs),
        connector,
        watches=memory_watch_store(),
        config=config,
        context_factory=lambda: env.context,
        budget=budget,
    )
    return queue, jobs, connector


async def take(queue: JobQueue, connector: InMemoryConnector, *, dies: bool = True) -> tuple[str, int]:
    """
    What a worker does when it picks a job up: procrastinate marks it ``doing`` under the worker and the row turns
    ``running``. ``dies`` then stops the worker's heartbeat for good (its row in ``procrastinate_workers`` is gone).
    """
    manager = queue.app.job_manager
    worker = await manager.register_worker()
    queue_job = await manager.fetch_job(queues=None, worker_id=worker)
    assert queue_job is not None and queue_job.id is not None
    job_id = queue_job.task_kwargs["job_id"]
    assert isinstance(job_id, str)
    assert await queue.store.begin(job_id) is not None
    if dies:
        connector.workers.pop(worker)
    return job_id, queue_job.id


async def drain(queue: JobQueue) -> None:
    async with queue.open():
        await queue.run_worker(wait=False, listen_notify=False, install_signal_handlers=False)


async def test_a_stalled_job_is_queued_again_and_the_next_worker_finishes_it(env):
    queue, jobs, connector = make(env)
    async with queue.open():
        await queue.enqueue(IngestReport(code="SYNTH01", offline=True, fights=[1]))
        job_id, queue_job_id = await take(queue, connector)
    await drain(queue)  # without recovery the next worker never takes it: it stays doing and running
    assert jobs.rows[job_id].state is JobState.RUNNING and connector.jobs[queue_job_id]["status"] == "doing"

    async with queue.open():
        (item,) = await queue.recover_stalled()

    assert (item.job_id, item.outcome, item.queue_job_id) == (job_id, "retrying", queue_job_id)
    row = jobs.rows[job_id]
    assert (row.state, row.error_code) == (JobState.QUEUED, "interrupted")
    assert connector.jobs[queue_job_id]["status"] == "todo" and connector.jobs[queue_job_id]["attempts"] == 1

    for _ in range(5):
        await drain(queue)  # the ingest, then its process jobs
    row = jobs.rows[job_id]
    assert row.state is JobState.DONE and row.attempts == 2 and row.error_code is None


async def test_a_job_out_of_retries_fails_as_interrupted(env):
    queue, jobs, connector = make(env, QueueConfig(max_retries=0, progress_interval_s=0.01, stalled_after_s=60))
    async with queue.open():
        await queue.enqueue(IngestReport(code="SYNTH01", offline=True, fights=[1]))
        job_id, queue_job_id = await take(queue, connector)
        (item,) = await queue.recover_stalled()

    assert item.outcome == "failed"
    row = jobs.rows[job_id]
    assert (row.state, row.error_code) == (JobState.FAILED, "interrupted") and row.finished_at is not None
    assert connector.jobs[queue_job_id]["status"] == "failed"


async def test_a_job_cancelled_while_its_worker_was_dead_ends_cancelled(env):
    queue, jobs, connector = make(env)
    async with queue.open():
        await queue.enqueue(IngestReport(code="SYNTH01", offline=True, fights=[1]))
        job_id, queue_job_id = await take(queue, connector)
        await queue.store.request_cancel(job_id)  # flagged: a running job stops at its next page boundary
        (item,) = await queue.recover_stalled()

    assert item.outcome == "cancelled"
    assert jobs.rows[job_id].state is JobState.CANCELLED
    assert connector.jobs[queue_job_id]["status"] == "aborted"


async def test_a_live_workers_job_is_left_alone(env):
    queue, jobs, connector = make(env)
    async with queue.open():
        await queue.enqueue(IngestReport(code="SYNTH01", offline=True, fights=[1]))
        job_id, queue_job_id = await take(queue, connector, dies=False)
        assert await queue.recover_stalled() == []
    assert jobs.rows[job_id].state is JobState.RUNNING
    assert connector.jobs[queue_job_id]["status"] == "doing"


async def test_a_row_that_already_finished_is_not_touched(env):
    queue, jobs, connector = make(env)
    async with queue.open():
        await queue.enqueue(IngestReport(code="SYNTH01", offline=True, fights=[1]))
        job_id, queue_job_id = await take(queue, connector)
        await queue.store.finish(job_id, JobState.FAILED, error_code="wcl_error", error_message="no")  # then it died
        (item,) = await queue.recover_stalled()

    assert item.outcome == "retrying"  # procrastinate's job runs again and finds the row finished ("gone")
    assert (jobs.rows[job_id].state, jobs.rows[job_id].error_code) == (JobState.FAILED, "wcl_error")
    await drain(queue)
    assert jobs.rows[job_id].state is JobState.FAILED
    assert connector.jobs[queue_job_id]["status"] == "succeeded"


async def test_each_recovery_logs_job_recovered(env, caplog):
    caplog.set_level(logging.WARNING, logger="khadbot.jobs.queue")
    queue, _, connector = make(env)
    async with queue.open():
        await queue.enqueue(IngestReport(code="SYNTH01", offline=True, fights=[1]))
        job_id, _ = await take(queue, connector)
        await queue.recover_stalled()

    (line,) = [r for r in caplog.records if getattr(r, "event", None) == "job.recovered"]
    assert (line.outcome, line.error_code, line.job_kind, line.queue, line.attempt) == (
        "retrying",
        "interrupted",
        "ingest",
        "ingest",
        1,
    )
    assert line.levelno == logging.WARNING


async def test_a_stalled_online_ingest_settles_its_reservation_at_the_estimate(tmp_path):
    env = synth_env(tmp_path)
    env.context.client = CountingWclClient(15.0)  # type: ignore[assignment]
    reader = FakeReader(limit=1000, spent=0, reset_in_s=1800)
    manager = BudgetManager(MemoryBudgetBackend(), budget_config(), clock=MovableClock(), reader=reader)
    queue, jobs, connector = make(env, budget=manager)
    async with queue.open():
        job = (await queue.enqueue(IngestReport(code="SYNTH01", fights=[1]), requested_by="u")).job
        assert await queue._reserve_budget(job.id) is True  # what the dead worker's pick-up did before it began
        await take(queue, connector)
        await queue.recover_stalled()

    (reservation,) = (await manager.state()).reservations
    assert reservation.ask.job_id == job.id and reservation.settled
    assert reservation.actual == reservation.ask.points  # its spend is unknown: charged the estimate
    assert jobs.rows[job.id].state is JobState.QUEUED


async def test_the_periodic_pass_keeps_going_after_a_failed_one(env, monkeypatch, caplog):
    queue, _, _ = make(env)
    calls = 0

    async def recover() -> list:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("the database is away")
        return []

    monkeypatch.setattr(queue, "recover_stalled", recover)
    task = asyncio.create_task(queue.recover_stalled_every(0.001))
    while calls < 3:
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert any("Recovering stalled jobs failed" in r.getMessage() for r in caplog.records)
