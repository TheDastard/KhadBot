"""
tests/integration/hosted/test_prune_pg.py

The row prune on real Postgres: the prune store contract (tests/helpers/jobs/prune_contract.py) over the ``jobs``,
``sessions``, ``oauth_states`` and ``worker_heartbeats`` tables, a usage row that outlives its job with ``job_id`` set
to null, and the queue's prune task removing procrastinate's old finished jobs and keeping its young and unfinished
ones.

The queue test runs its coroutine on a selector event loop, which psycopg's async connections need on Windows.
"""

from __future__ import annotations

import asyncio

import pytest
from helpers.jobs.prune_contract import CUTOFF, DAY, PruneStoreContract, insert, job, remaining
from procrastinate import PsycopgConnector

from khadbot.auth.pg import PostgresAuthStore
from khadbot.config import QueueConfig, RetentionConfig
from khadbot.db import PostgresPruneStore, PostgresWorkerStore, migrate
from khadbot.jobs.queue import JobQueue
from khadbot.jobs.status import JobState, JobStore, PostgresJobBackend
from khadbot.jobs.usage import PostgresUsageLedger, wcl_entry
from khadbot.jobs.watch_store import PostgresWatchBackend, WatchStore


@pytest.fixture
def job_backend(pool) -> PostgresJobBackend:
    migrate(pool)
    return PostgresJobBackend(pool)


@pytest.fixture
def auth_store(job_backend, pool) -> PostgresAuthStore:
    return PostgresAuthStore(pool)


@pytest.fixture
def worker_store(job_backend, pool) -> PostgresWorkerStore:
    return PostgresWorkerStore(pool)


@pytest.fixture
def prune_store(job_backend, pool) -> PostgresPruneStore:
    return PostgresPruneStore(pool)


class TestPostgresPruneStore(PruneStoreContract):
    pass


def test_the_usage_ledger_keeps_a_pruned_jobs_rows(job_backend, prune_store, pool):
    insert(job_backend, job("old", JobState.DONE, ended=CUTOFF - DAY))
    assert PostgresUsageLedger(pool).record(wcl_entry(12.5, job_id="old", report_code="R1"))
    assert prune_store.delete_finished_jobs(CUTOFF) == 1
    assert remaining(job_backend, "old") == set()
    with pool.connection() as conn:
        assert conn.execute("SELECT job_id, wcl_points FROM usage").fetchall() == [(None, 12.5)]


def test_the_prune_task_removes_old_finished_queue_jobs(job_backend, prune_store, pool, database_url, schema_name):
    with pool.connection() as conn:
        for status, age_days in (("succeeded", 40), ("failed", 40), ("cancelled", 40), ("succeeded", 1), ("todo", 40)):
            # Queued, then moved to its status, as procrastinate does: its triggers log an event for each.
            (queue_job_id,) = conn.execute(
                "INSERT INTO procrastinate_jobs (queue_name, task_name) VALUES ('process', 't') RETURNING id"
            ).fetchone()
            if status != "todo":
                conn.execute("UPDATE procrastinate_jobs SET status = 'doing' WHERE id = %s", (queue_job_id,))
                conn.execute("UPDATE procrastinate_jobs SET status = %s WHERE id = %s", (status, queue_job_id))
            conn.execute("UPDATE procrastinate_events SET at = now() - make_interval(days => %s) WHERE job_id = %s",
                         (age_days, queue_job_id))  # fmt: skip
    queue = JobQueue(
        JobStore(job_backend),
        PsycopgConnector(
            conninfo=database_url, min_size=1, max_size=2, kwargs={"options": f"-c search_path={schema_name}"}
        ),
        watches=WatchStore(PostgresWatchBackend(pool)),
        config=QueueConfig(),
        retention=RetentionConfig(cleanup_cron="", prune_cron="", queue_jobs_days=30),
        prune=prune_store,
    )

    async def go():
        async with queue.open():
            return await queue.run_prune()

    result = asyncio.run(go(), loop_factory=asyncio.SelectorEventLoop)  # type: ignore[arg-type]
    assert result is not None
    with pool.connection() as conn:
        left = sorted(conn.execute("SELECT status::text FROM procrastinate_jobs").fetchall())
    assert left == [("succeeded",), ("todo",)]
