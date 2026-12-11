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

Given the report metadata (``report_meta``, the raw page cache's ``report.json``), the prune also deletes the read-model
rows of pulls that left their report: a ``pulls`` row (its deaths, mechanics, cooldowns and windows go with it) whose
fight the report's stored fight list no longer names, of a report whose list names at least one fight. Only a row
projected before that list was fetched goes, so a pull projected from a newer list than the stored one stays. A report
with no metadata (``raw/`` expired), no fetch time or no fight list is left alone. A deleted row is written again
when its pull is processed again; its records blob goes with the records cleanup once nothing references it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from khadbot.encounter.ingest.fetch import FETCHED_AT_KEY

log = logging.getLogger(__name__)

__all__ = ["PruneResult", "PruneStore", "ReportMeta", "listed_fights", "prune_rows"]

# The report's cached metadata (``RawPageCache.report_meta``), None when there is none.
ReportMeta = Callable[[str], dict[str, Any] | None]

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

    def pull_reports(self) -> list[str]:
        """The codes of the reports that have at least one ``pulls`` row."""
        ...

    def delete_left_pulls(self, report_code: str, fight_ids: Collection[int], listed_at: datetime) -> int:
        """
        Delete the ``pulls`` rows of ``report_code``, with their child rows, whose fight is not in ``fight_ids`` and
        that were projected before ``listed_at``. Returns how many ``pulls`` rows went.
        """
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
    left_pulls: int = 0


def listed_fights(meta: dict[str, Any] | None) -> tuple[set[int], datetime] | None:
    """
    The fight IDs a report's cached metadata lists and when it was fetched. None when the metadata is missing, has no
    timezone-aware fetch time, or has an empty or malformed fight list: the report's rows are then left alone.
    """
    if not isinstance(meta, dict):
        return None
    fights, fetched = meta.get("fights"), meta.get(FETCHED_AT_KEY)
    if not isinstance(fights, list) or not fights or not isinstance(fetched, str):
        return None
    ids: set[int] = set()
    for fight in fights:
        fight_id = fight.get("id") if isinstance(fight, dict) else None
        if not isinstance(fight_id, int) or isinstance(fight_id, bool):
            return None
        ids.add(fight_id)
    try:
        listed_at = datetime.fromisoformat(fetched)
    except ValueError:
        return None
    if listed_at.tzinfo is None:
        return None
    return ids, listed_at


def _prune_left_pulls(store: PruneStore, report_meta: ReportMeta) -> int:
    deleted = 0
    for code in store.pull_reports():
        try:
            listed = listed_fights(report_meta(code))
        except Exception as exc:  # noqa: BLE001 - one unreadable report.json must not stop the rest
            log.warning("row prune: could not read the metadata of report %s: %s", code, exc)
            continue
        if listed is not None:
            deleted += store.delete_left_pulls(code, *listed)
    return deleted


def prune_rows(
    store: PruneStore,
    *,
    jobs_retention: timedelta,
    workers_retention: timedelta = timedelta(days=7),
    report_meta: ReportMeta | None = None,
    now: datetime | None = None,
) -> PruneResult:
    """
    Delete finished ``jobs`` rows older than ``jobs_retention``, every expired session and sign-in in progress, the
    heartbeat rows of workers unseen for ``workers_retention`` and, given ``report_meta``, the read-model rows of pulls
    that left their report (this module's docstring). Running it twice deletes nothing the second time.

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
        left_pulls=_prune_left_pulls(store, report_meta) if report_meta is not None else 0,
    )
    log.info(
        "row prune: %d jobs, %d sessions, %d sign-in states, %d worker heartbeat rows, %d pulls that left their "
        "report deleted",
        result.jobs,
        result.sessions,
        result.login_states,
        result.workers,
        result.left_pulls,
    )
    return result
