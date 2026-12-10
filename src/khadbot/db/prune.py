"""
db/prune.py

``PostgresPruneStore``: the deletes behind the worker's row prune (``jobs/prune.py``, which says what each keeps): old
finished ``jobs`` rows, expired ``sessions`` and ``oauth_states``, and ``worker_heartbeats`` rows of workers unseen
for the retention period. Each method is one statement in its own short transaction, so running one twice deletes
nothing the second time.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, LiteralString

from khadbot.db.connect import get_pool

# A finished row whose ingest is still active stays (the ingest settles from its children), and an ingest stays while
# any child is active or finished after the cutoff (deleting it would cascade to them). A row cancelled before it
# started may have no finished_at; updated_at is when it ended then.
_DELETE_FINISHED_JOBS: LiteralString = """
DELETE FROM jobs j
WHERE j.state IN ('done', 'failed', 'cancelled')
  AND coalesce(j.finished_at, j.updated_at) < %(before)s
  AND NOT EXISTS (
      SELECT 1 FROM jobs c
      WHERE c.parent_id = j.id
        AND (c.state NOT IN ('done', 'failed', 'cancelled') OR coalesce(c.finished_at, c.updated_at) >= %(before)s)
  )
  AND NOT EXISTS (
      SELECT 1 FROM jobs p
      WHERE p.id = j.parent_id AND p.state NOT IN ('done', 'failed', 'cancelled')
  )
"""


class PostgresPruneStore:
    """The prune's deletes through the pool (taken on first use, so building one opens no connection)."""

    def __init__(self, pool: Any | None = None) -> None:
        self._pool = pool

    def _conn(self) -> Any:
        return (self._pool or get_pool()).connection()

    def delete_finished_jobs(self, before: datetime) -> int:
        with self._conn() as conn:
            return int(conn.execute(_DELETE_FINISHED_JOBS, {"before": before}).rowcount)

    def delete_expired_sessions(self, now: datetime) -> int:
        with self._conn() as conn:
            return int(conn.execute("DELETE FROM sessions WHERE expires_at <= %s", (now,)).rowcount)

    def delete_expired_login_states(self, now: datetime) -> int:
        with self._conn() as conn:
            return int(conn.execute("DELETE FROM oauth_states WHERE expires_at <= %s", (now,)).rowcount)

    def delete_unseen_workers(self, before: datetime) -> int:
        with self._conn() as conn:
            return int(conn.execute("DELETE FROM worker_heartbeats WHERE last_seen_at < %s", (before,)).rowcount)


__all__ = ["PostgresPruneStore"]
