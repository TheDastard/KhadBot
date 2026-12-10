"""
tests/unit/jobs/test_health.py

Worker liveness: a fresh heartbeat file is alive, a stale or missing one is not, and the heartbeat keeps the file fresh
while a worker runs and removes it when the worker stops. The heartbeat row: the worker store contract
(tests/helpers/jobs/worker_store_contract.py) on the in-memory store, the row the heartbeat keeps fresh and deletes, a
failing database that leaves the file alone, and the ``worker --list`` table.
"""

from __future__ import annotations

import asyncio
import os
import socket
import time
from datetime import UTC, datetime, timedelta

import pytest
from helpers.jobs.memory_backends import MemoryWorkerStore
from helpers.jobs.worker_store_contract import NOW, WorkerStoreContract, worker

from khadbot.config import LoggingConfig
from khadbot.jobs.health import (
    WorkerRecord,
    beat,
    check_alive,
    format_workers,
    heartbeat,
    is_alive,
    list_workers,
    this_worker,
)


def test_a_fresh_file_is_alive_and_a_stale_or_missing_one_is_not(tmp_path):
    path = tmp_path / "alive"
    assert not is_alive(path, 60)
    beat(path)
    assert is_alive(path, 60)
    old = time.time() - 120
    os.utime(path, (old, old))
    assert not is_alive(path, 60)


async def test_the_heartbeat_keeps_the_file_fresh_and_removes_it_on_exit(tmp_path):
    cfg = LoggingConfig(worker_health_file=str(tmp_path / "alive"), worker_heartbeat_s=0.01, worker_stale_s=5)
    assert not check_alive(cfg)
    async with heartbeat(cfg):
        await asyncio.sleep(0.05)
        assert check_alive(cfg)
    assert not check_alive(cfg)
    assert not (tmp_path / "alive").exists()


# ===========================================================================
# The heartbeat row
# ===========================================================================


@pytest.fixture
def worker_store() -> MemoryWorkerStore:
    return MemoryWorkerStore()


class TestMemoryWorkerStore(WorkerStoreContract):
    pass


def test_this_worker_is_named_after_its_host_and_pid():
    row = this_worker(["ingest", "process"], "", now=NOW)
    assert row.id == f"{socket.gethostname()}:{os.getpid()}"
    assert (row.version, row.queues, row.started_at, row.last_seen_at) == (None, ("ingest", "process"), NOW, NOW)
    assert this_worker([], "abc123").version == "abc123"


async def next_row(store: MemoryWorkerStore, after: datetime | None) -> WorkerRecord:
    """The worker's row once it was seen after ``after`` (any row when None), waiting up to five seconds."""
    for _ in range(500):
        rows = list_workers(store)
        if rows and (after is None or rows[0].last_seen_at > after):
            return rows[0]
        await asyncio.sleep(0.01)
    raise AssertionError("the heartbeat wrote no fresh row")


async def test_the_heartbeat_keeps_the_row_fresh_and_removes_it_on_exit(tmp_path, worker_store):
    cfg = LoggingConfig(
        worker_health_file=str(tmp_path / "alive"), worker_heartbeat_s=0.01, worker_stale_s=5, version="abc123"
    )
    async with heartbeat(cfg, workers=worker_store, queues=["watch"]):
        first = await next_row(worker_store, None)
        row = await next_row(worker_store, first.last_seen_at)
        assert (row.version, row.queues, row.started_at) == ("abc123", ("watch",), first.started_at)
        assert row.alive(datetime.now(UTC), cfg.worker_stale_s)
    assert list_workers(worker_store) == []


class FailingWorkerStore(MemoryWorkerStore):
    def upsert(self, record):
        raise OSError("database down")

    def remove(self, worker_id):
        raise OSError("database down")


async def test_a_failing_row_store_never_stops_the_file_heartbeat(tmp_path, caplog):
    cfg = LoggingConfig(worker_health_file=str(tmp_path / "alive"), worker_heartbeat_s=0.01, worker_stale_s=5)
    async with heartbeat(cfg, workers=FailingWorkerStore()):
        await asyncio.sleep(0.05)
        assert check_alive(cfg)
    assert not (tmp_path / "alive").exists()
    assert "Could not write the worker heartbeat row" in caplog.text
    assert "Could not delete the worker heartbeat row" in caplog.text


def test_format_workers_marks_stale_rows():
    rows = [
        worker("live", seen=NOW - timedelta(seconds=5)),
        worker("dead", 7, seen=NOW - timedelta(minutes=5), version=None),
    ]
    text = format_workers(rows, NOW, 60)
    lines = text.splitlines()
    assert lines[0] == "1 of 2 workers alive (seen within 60 s)."
    assert lines[2].split() == ["ID", "VERSION", "QUEUES", "STARTED", "(UTC)", "LAST", "SEEN", "STATE"]
    assert lines[3].split() == ["live:1", "abc123", "ingest,process", "2026-12-01", "11:00", "5", "s", "ago", "alive"]
    assert lines[4].split() == ["dead:7", "-", "ingest,process", "2026-12-01", "11:00", "300", "s", "ago", "stale"]


def test_format_workers_says_when_there_are_none():
    assert format_workers([], NOW, 60) == "No worker has a heartbeat row."
