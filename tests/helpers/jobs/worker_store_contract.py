"""
tests/helpers/jobs/worker_store_contract.py

The behaviour every ``WorkerStore`` must have, as one test class: an upsert writes a worker's row and a later one
replaces it, rows list most recently seen first, a removed row is gone and removing a missing one does nothing.
tests/unit/jobs/test_health.py runs it on the in-memory store and tests/integration/hosted/test_workers_pg.py on the
``worker_heartbeats`` table.

Each module defines ``worker_store`` (an empty ``WorkerStore``).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from khadbot.jobs.health import WorkerRecord, list_workers

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)


def worker(host: str, pid: int = 1, *, seen: datetime = NOW, version: str | None = "abc123") -> WorkerRecord:
    """A worker on ``host`` that started an hour before ``NOW`` and was last seen at ``seen``."""
    return WorkerRecord(
        id=f"{host}:{pid}",
        hostname=host,
        pid=pid,
        version=version,
        queues=("ingest", "process"),
        started_at=NOW - timedelta(hours=1),
        last_seen_at=seen,
    )


class WorkerStoreContract:
    def test_an_upsert_writes_the_row(self, worker_store):
        row = worker("a", version=None)
        worker_store.upsert(row)
        assert list_workers(worker_store) == [row]

    def test_a_later_upsert_replaces_the_row(self, worker_store):
        worker_store.upsert(worker("a"))
        restarted = worker("a", seen=NOW + timedelta(minutes=5)).model_copy(
            update={"started_at": NOW + timedelta(minutes=4), "queues": ("review",), "version": "def456"}
        )
        worker_store.upsert(restarted)
        assert list_workers(worker_store) == [restarted]

    def test_rows_list_most_recently_seen_first(self, worker_store):
        worker_store.upsert(worker("old", seen=NOW - timedelta(minutes=10)))
        worker_store.upsert(worker("new", seen=NOW))
        worker_store.upsert(worker("mid", seen=NOW - timedelta(minutes=1)))
        assert [r.hostname for r in list_workers(worker_store)] == ["new", "mid", "old"]

    def test_remove_deletes_only_that_row(self, worker_store):
        worker_store.upsert(worker("a"))
        worker_store.upsert(worker("b"))
        worker_store.remove("a:1")
        worker_store.remove("missing:9")  # nothing to remove
        assert [r.id for r in list_workers(worker_store)] == ["b:1"]
