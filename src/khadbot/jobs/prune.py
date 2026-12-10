"""
jobs/prune.py

The row prune: removes the Postgres rows hosted mode no longer needs. Finished ``jobs`` rows older than
``KHADBOT_RETENTION_JOBS_DAYS``, expired ``sessions`` and expired ``oauth_states``, and the heartbeat rows of workers
unseen for ``KHADBOT_RETENTION_WORKERS_DAYS`` (a worker deletes its own row when it stops; these are the rows of workers
that died, ``jobs/health.py``). The queue's task also runs
procrastinate's own ``builtin:remove_old_jobs`` work for its finished jobs (``JobQueue.run_prune``).

A ``jobs`` row is kept while anything may still need it:

- Only finished rows (``done``, ``failed``, ``cancelled``) go, and only once they finished before the cutoff.
- An ingest goes only with all its process jobs, which ``parent_id ... ON DELETE CASCADE`` would remove with it:
  it is kept while any of them is active or finished after the cutoff.
- A process job is kept while its ingest is active: the ingest's final state is decided from its children.
- The retention period is at least one day, so the review quota (``jobs/reviews.py``, a rolling 24 hours of review
  jobs) still counts every review it should.

``usage.job_id`` is ``ON DELETE SET NULL``: the ledger keeps its rows, with their user, report and spend, after the
job row goes. The WCL budget's reservations hold job IDs only for the current window.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

log = logging.getLogger(__name__)

__all__ = ["PruneResult", "PruneStore", "prune_rows"]

# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------


class PruneStore(Protocol):
    """The deletes the prune runs; ``db.PostgresPruneStore`` in hosted mode. Each returns how many rows it removed."""

    def delete_finished_jobs(self, before: datetime) -> int:
        """Delete finished ``jobs`` rows that finished before ``before``, under the rules in this module's docstring."""
        ...

    def delete_expired_sessions(self, now: datetime) -> int: ...

    def delete_expired_login_states(self, now: datetime) -> int: ...

    def delete_unseen_workers(self, before: datetime) -> int:
        """Delete ``worker_heartbeats`` rows last seen before ``before``."""
        ...


# ---------------------------------------------------------------------------
# Prune
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PruneResult:
    """How many rows one prune pass removed from each table."""

    jobs: int
    sessions: int
    login_states: int
    workers: int = 0


def prune_rows(
    store: PruneStore,
    *,
    jobs_retention: timedelta,
    workers_retention: timedelta = timedelta(days=7),
    now: datetime | None = None,
) -> PruneResult:
    """
    Delete finished ``jobs`` rows older than ``jobs_retention``, every expired session and sign-in in progress, and the
    heartbeat rows of workers unseen for ``workers_retention``. Running it twice deletes nothing the second time.

    Raises:
        ValueError: ``jobs_retention`` is shorter than a day (the review quota counts a day of review jobs), or
            ``workers_retention`` is (a dead worker stays listed as stale for at least a day).
    """
    if jobs_retention < timedelta(days=1):
        raise ValueError("The jobs retention period must be at least one day.")
    if workers_retention < timedelta(days=1):
        raise ValueError("The workers retention period must be at least one day.")
    now = now or datetime.now(UTC)
    result = PruneResult(
        jobs=store.delete_finished_jobs(now - jobs_retention),
        sessions=store.delete_expired_sessions(now),
        login_states=store.delete_expired_login_states(now),
        workers=store.delete_unseen_workers(now - workers_retention),
    )
    log.info(
        "row prune: %d jobs, %d sessions, %d sign-in states, %d worker heartbeat rows deleted",
        result.jobs,
        result.sessions,
        result.login_states,
        result.workers,
    )
    return result
