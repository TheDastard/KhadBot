"""
db/workers.py

``PostgresWorkerStore``: the ``worker_heartbeats`` table (migration 0011) behind the worker heartbeat
(``jobs/health.py``). Each running worker upserts its row every few seconds and deletes it when it stops; the row
prune (``PostgresPruneStore.delete_unseen_workers``) deletes the rows of workers that died. Rows are returned as dicts
that ``jobs.health.WorkerRecord`` validates, since this package sits below ``jobs``.
"""

from __future__ import annotations

from typing import Any, LiteralString

from khadbot.db.connect import get_pool

_UPSERT: LiteralString = """
INSERT INTO worker_heartbeats (id, hostname, pid, version, queues, started_at, last_seen_at)
VALUES (%(id)s, %(hostname)s, %(pid)s, %(version)s, %(queues)s, %(started_at)s, %(last_seen_at)s)
ON CONFLICT (id) DO UPDATE SET
    hostname = EXCLUDED.hostname,
    pid = EXCLUDED.pid,
    version = EXCLUDED.version,
    queues = EXCLUDED.queues,
    started_at = EXCLUDED.started_at,
    last_seen_at = EXCLUDED.last_seen_at
"""

_LIST: LiteralString = """
SELECT id, hostname, pid, version, queues, started_at, last_seen_at
FROM worker_heartbeats
ORDER BY last_seen_at DESC, id
"""

_COLUMNS = ("id", "hostname", "pid", "version", "queues", "started_at", "last_seen_at")


class PostgresWorkerStore:
    """
    The heartbeat rows through the pool (taken on first use, so building one opens no connection). ``upsert`` takes
    any object with the row's attributes (a ``WorkerRecord``) and ``list_rows`` returns one dict per row, which
    ``jobs.health.list_workers`` validates.
    """

    def __init__(self, pool: Any | None = None) -> None:
        self._pool = pool

    def _conn(self) -> Any:
        return (self._pool or get_pool()).connection()

    def upsert(self, record: Any) -> None:
        params = {name: getattr(record, name) for name in _COLUMNS}
        params["queues"] = list(params["queues"])
        with self._conn() as conn:
            conn.execute(_UPSERT, params)

    def remove(self, worker_id: str) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM worker_heartbeats WHERE id = %s", (worker_id,))

    def list_rows(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(_LIST).fetchall()
        return [dict(zip(_COLUMNS, row, strict=True)) for row in rows]


__all__ = ["PostgresWorkerStore"]
