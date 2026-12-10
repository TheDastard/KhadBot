"""
tests/integration/hosted/test_workers_pg.py

The worker heartbeat on real Postgres: the worker store contract (tests/helpers/jobs/worker_store_contract.py) on the
``worker_heartbeats`` table, and the heartbeat writing and then deleting the running worker's row through it.

The heartbeat test runs its coroutine on a selector event loop, which psycopg's async connections need on Windows.
"""

from __future__ import annotations

import asyncio

import pytest
from helpers.jobs.worker_store_contract import WorkerStoreContract

from khadbot.config import LoggingConfig
from khadbot.db import PostgresWorkerStore, migrate
from khadbot.jobs.health import heartbeat, list_workers


@pytest.fixture
def worker_store(pool) -> PostgresWorkerStore:
    migrate(pool)
    return PostgresWorkerStore(pool)


class TestPostgresWorkerStore(WorkerStoreContract):
    pass


def test_the_heartbeat_writes_and_deletes_its_row(worker_store, tmp_path):
    cfg = LoggingConfig(worker_health_file=str(tmp_path / "alive"), worker_heartbeat_s=0.05, worker_stale_s=5)

    async def go():
        async with heartbeat(cfg, workers=worker_store, queues=["ingest", "process"]):
            for _ in range(100):
                if rows := list_workers(worker_store):
                    return rows
                await asyncio.sleep(0.05)
        return []

    rows = asyncio.run(go(), loop_factory=asyncio.SelectorEventLoop)  # type: ignore[arg-type]
    assert [r.queues for r in rows] == [("ingest", "process")]
    assert list_workers(worker_store) == []
