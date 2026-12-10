"""
jobs/prune.py

The row prune: removes the Postgres rows hosted mode no longer needs. Finished ``jobs`` rows older than
``KHADBOT_RETENTION_JOBS_DAYS``, expired ``sessions`` and expired ``oauth_states``. The queue's task also runs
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


# ---------------------------------------------------------------------------
# Prune
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PruneResult:
    """How many rows one prune pass removed from each table."""

    jobs: int
    sessions: int
    login_states: int


def prune_rows(store: PruneStore, *, jobs_retention: timedelta, now: datetime | None = None) -> PruneResult:
    """
    Delete finished ``jobs`` rows older than ``jobs_retention``, and every expired session and sign-in in progress.
    Running it twice deletes nothing the second time.

    Raises:
        ValueError: ``jobs_retention`` is shorter than a day (the review quota counts a day of review jobs).
    """
    if jobs_retention < timedelta(days=1):
        raise ValueError("The jobs retention period must be at least one day.")
    now = now or datetime.now(UTC)
    result = PruneResult(
        jobs=store.delete_finished_jobs(now - jobs_retention),
        sessions=store.delete_expired_sessions(now),
        login_states=store.delete_expired_login_states(now),
    )
    log.info(
        "row prune: %d jobs, %d sessions, %d sign-in states deleted",
        result.jobs,
        result.sessions,
        result.login_states,
    )
    return result
