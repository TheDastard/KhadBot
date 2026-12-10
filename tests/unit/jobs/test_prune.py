"""
tests/unit/jobs/test_prune.py

The row prune: the prune store contract (tests/helpers/jobs/prune_contract.py) on the in-memory store, which Postgres
runs in tests/integration/hosted/test_prune_pg.py; the retention floor; and the queue's prune task (its schedule, what
it asks procrastinate to delete, and the rows it removes).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from helpers.auth.memory_store import MemoryAuthStore
from helpers.jobs.memory_backends import MemoryJobBackend, MemoryPruneStore, MemoryWorkerStore, memory_watch_store
from helpers.jobs.prune_contract import CUTOFF, DAY, PruneStoreContract, insert, job, remaining
from helpers.jobs.worker_store_contract import worker
from procrastinate.testing import InMemoryConnector

from khadbot.config import QueueConfig, RetentionConfig
from khadbot.jobs.prune import prune_rows
from khadbot.jobs.queue import CLEANUP_TASK, PRUNE_TASK, JobQueue
from khadbot.jobs.status import JobState, JobStore


@pytest.fixture
def job_backend() -> MemoryJobBackend:
    return MemoryJobBackend()


@pytest.fixture
def auth_store() -> MemoryAuthStore:
    return MemoryAuthStore()


@pytest.fixture
def worker_store() -> MemoryWorkerStore:
    return MemoryWorkerStore()


@pytest.fixture
def prune_store(job_backend, auth_store, worker_store) -> MemoryPruneStore:
    return MemoryPruneStore(job_backend, auth_store, worker_store)


class TestMemoryPruneStore(PruneStoreContract):
    pass


# ===========================================================================
# Retention floor
# ===========================================================================


def test_a_jobs_retention_under_a_day_is_refused(prune_store):
    with pytest.raises(ValueError, match="at least one day"):
        prune_rows(prune_store, jobs_retention=timedelta(hours=23))


def test_a_workers_retention_under_a_day_is_refused(prune_store):
    with pytest.raises(ValueError, match="workers retention period must be at least one day"):
        prune_rows(prune_store, jobs_retention=timedelta(days=30), workers_retention=timedelta(hours=23))


@pytest.mark.parametrize("field", ["jobs_days", "queue_jobs_days", "workers_days"])
def test_the_config_refuses_a_retention_under_a_day(field):
    with pytest.raises(ValueError, match="at least one day"):
        RetentionConfig(**{field: 0})


def test_the_defaults_keep_thirty_days_and_dead_workers_for_seven():
    config = RetentionConfig()
    assert (config.jobs_days, config.queue_jobs_days, config.workers_days, config.prune_cron) == (
        30,
        30,
        7,
        "47 3 * * *",
    )


# ===========================================================================
# The queue's prune task
# ===========================================================================


def make_queue(prune_store=None, cron: str = "47 3 * * *", jobs_days: int = 30, workers_days: int = 7) -> JobQueue:
    return JobQueue(
        JobStore(MemoryJobBackend()),
        InMemoryConnector(),
        watches=memory_watch_store(),
        config=QueueConfig(),
        retention=RetentionConfig(
            cleanup_cron="",
            prune_cron=cron,
            jobs_days=jobs_days,
            queue_jobs_days=7,
            workers_days=workers_days,
        ),
        prune=prune_store,
    )


class TestPruneTask:
    def test_the_prune_is_a_periodic_task_on_the_process_queue(self):
        queue = make_queue()
        periodic = list(queue.app.periodic_registry.periodic_tasks.values())
        assert [p.task.name for p in periodic] == [PRUNE_TASK]
        assert periodic[0].task.queue == "process"
        assert periodic[0].cron == "47 3 * * *"

    def test_an_empty_cron_turns_the_schedule_off(self):
        queue = make_queue(cron="")
        assert not queue.app.periodic_registry.periodic_tasks
        assert PRUNE_TASK in queue.app.tasks and CLEANUP_TASK in queue.app.tasks

    async def test_it_removes_every_kind_of_finished_queue_job_past_the_queue_retention(self, monkeypatch):
        queue = make_queue()
        calls: list[dict] = []

        async def record(**kwargs) -> None:
            calls.append(kwargs)

        monkeypatch.setattr(queue.app.job_manager, "delete_old_jobs", record)
        assert await queue.run_prune() is None  # no prune store: only procrastinate's jobs
        assert calls == [
            {"nb_hours": 7 * 24, "include_failed": True, "include_cancelled": True, "include_aborted": True}
        ]

    async def test_it_removes_finished_queue_jobs_from_the_connector(self):
        queue = make_queue()
        connector = queue.app.connector
        await queue.app.tasks[PRUNE_TASK].defer_async(timestamp=0)
        (queue_job_id,) = connector.jobs
        connector.jobs[queue_job_id]["status"] = "succeeded"
        for event in connector.events[queue_job_id]:
            event["at"] -= timedelta(days=8)
        await queue.run_prune()
        assert not connector.jobs

    async def test_it_prunes_old_jobs_rows(self, job_backend, prune_store):
        insert(
            job_backend, job("old", JobState.DONE, ended=CUTOFF - 365 * DAY), job("live", JobState.RUNNING, ended=None)
        )
        result = await make_queue(prune_store).run_prune()
        assert result is not None and result.jobs == 1
        assert remaining(job_backend, "old", "live") == {"live"}

    async def test_it_prunes_dead_workers_rows_after_the_workers_retention(
        self, job_backend, worker_store, prune_store
    ):
        now = datetime.now(UTC)
        worker_store.upsert(worker("dead", seen=now - 4 * DAY))
        worker_store.upsert(worker("live", seen=now))
        result = await make_queue(prune_store, workers_days=3).run_prune()
        assert result is not None and result.workers == 1
        assert set(worker_store.rows) == {"live:1"}
