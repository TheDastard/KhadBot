"""
db/prune.py

``PostgresPruneStore``: the deletes behind the worker's row prune (``jobs/prune.py``, which says what each keeps): old
finished ``jobs`` rows, expired ``sessions`` and ``oauth_states``, ``worker_heartbeats`` rows of workers unseen for
the retention period, and the read-model rows of pulls that left their report. Each method is one statement in its
own short transaction, so running one twice deletes nothing the second time.
"""

from __future__ import annotations

from collections.abc import Collection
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

# A pull's deaths, mechanics, cooldowns and windows go with its ``pulls`` row (ON DELETE CASCADE). A row projected at
# or after the listing came from a fight list at least as new, so it stays.
_DELETE_LEFT_PULLS: LiteralString = """
DELETE FROM pulls
WHERE report_code = %(code)s
  AND projected_at < %(listed_at)s
  AND NOT (fight_id = ANY(%(fights)s))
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

    def pull_reports(self) -> list[str]:
        with self._conn() as conn:
            return [code for (code,) in conn.execute("SELECT DISTINCT report_code FROM pulls ORDER BY 1").fetchall()]

    def delete_left_pulls(self, report_code: str, fight_ids: Collection[int], listed_at: datetime) -> int:
        params = {"code": report_code, "listed_at": listed_at, "fights": sorted(fight_ids)}
        with self._conn() as conn:
            return int(conn.execute(_DELETE_LEFT_PULLS, params).rowcount)

    def mark_report_gone(self, report_code: str, at: datetime) -> bool:
        with self._conn() as conn:
            cur = conn.execute("UPDATE reports SET gone_at = %s WHERE code = %s AND gone_at IS NULL", (at, report_code))
            return bool(cur.rowcount)

    def gone_reports(self) -> list[tuple[str, datetime]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT code, gone_at FROM reports WHERE gone_at IS NOT NULL ORDER BY code").fetchall()
            return [(code, gone_at) for code, gone_at in rows]

    def clear_report_gone(self, report_code: str, gone_at: datetime) -> bool:
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE reports SET gone_at = NULL WHERE code = %s AND gone_at = %s", (report_code, gone_at)
            )
            return bool(cur.rowcount)

    def delete_gone_report(self, report_code: str, gone_at: datetime) -> int:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM reports WHERE code = %s AND gone_at = %s", (report_code, gone_at))
            return int(cur.rowcount)


__all__ = ["PostgresPruneStore"]
