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

A report WCL said does not exist (``reports.gone_at``, set by ``JobQueue.mark_report_gone`` when an ingest, a watch
poll or the API's report lookup gets WCL's "This report does not exist." answer) is left out of report lists at once.
The prune clears the mark when the report's metadata was fetched since (WCL answered for it again), and otherwise
deletes the report's row, its pulls cascading, once the mark is older than ``KHADBOT_RETENTION_GONE_REPORTS_DAYS``.
Its blobs age out under the bucket's own rules and the records cleanup.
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

    def mark_report_gone(self, report_code: str, at: datetime) -> bool:
        """Set the report's ``gone_at`` to ``at`` unless it is set already. False when there is no such row."""
        ...

    def gone_reports(self) -> list[tuple[str, datetime]]:
        """Every report with ``gone_at`` set, and when."""
        ...

    def clear_report_gone(self, report_code: str, gone_at: datetime) -> bool:
        """Clear the report's ``gone_at`` if it is still ``gone_at`` (a later mark is left alone)."""
        ...

    def delete_gone_report(self, report_code: str, gone_at: datetime) -> int:
        """Delete the report's row (its pulls cascade) if its ``gone_at`` is still ``gone_at``. Returns 0 or 1."""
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
    gone_reports: int = 0  # reports deleted after WCL said they no longer exist
    returned_reports: int = 0  # reports whose "gone" mark was cleared: their metadata was fetched again since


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


def _fetched_at(meta: dict[str, Any] | None) -> datetime | None:
    """When the report's cached metadata was fetched; None without a timezone-aware fetch time."""
    fetched = meta.get(FETCHED_AT_KEY) if isinstance(meta, dict) else None
    if not isinstance(fetched, str):
        return None
    try:
        at = datetime.fromisoformat(fetched)
    except ValueError:
        return None
    return at if at.tzinfo is not None else None


def _prune_gone_reports(store: PruneStore, report_meta: ReportMeta | None, before: datetime) -> tuple[int, int]:
    """(deleted, returned): see the module docstring."""
    deleted = returned = 0
    for code, gone_at in store.gone_reports():
        try:
            fetched = _fetched_at(report_meta(code)) if report_meta is not None else None
        except Exception as exc:  # noqa: BLE001 - one unreadable report.json must not stop the rest
            log.warning("row prune: could not read the metadata of report %s: %s", code, exc)
            continue
        if fetched is not None and fetched > gone_at:
            returned += int(store.clear_report_gone(code, gone_at))
        elif gone_at < before:
            deleted += store.delete_gone_report(code, gone_at)
    return deleted, returned


def prune_rows(
    store: PruneStore,
    *,
    jobs_retention: timedelta,
    workers_retention: timedelta = timedelta(days=7),
    gone_retention: timedelta = timedelta(days=30),
    report_meta: ReportMeta | None = None,
    now: datetime | None = None,
) -> PruneResult:
    """
    Delete finished ``jobs`` rows older than ``jobs_retention``, every expired session and sign-in in progress, the
    heartbeat rows of workers unseen for ``workers_retention``, the rows of reports WCL said are gone more than
    ``gone_retention`` ago and, given ``report_meta``, the read-model rows of pulls that left their report (this
    module's docstring). Running it twice deletes nothing the second time.

    Raises:
        ValueError: ``jobs_retention`` is shorter than a day (the review quota counts a day of review jobs), or
            ``workers_retention`` is (a dead worker stays listed as stale for at least a day).
    """
    if jobs_retention < timedelta(days=1):
        raise ValueError("The jobs retention period must be at least one day.")
    if workers_retention < timedelta(days=1):
        raise ValueError("The workers retention period must be at least one day.")
    if gone_retention < timedelta(days=1):
        raise ValueError("The gone reports retention period must be at least one day.")
    now = now or datetime.now(UTC)
    gone, returned = _prune_gone_reports(store, report_meta, now - gone_retention)
    result = PruneResult(
        jobs=store.delete_finished_jobs(now - jobs_retention),
        sessions=store.delete_expired_sessions(now),
        login_states=store.delete_expired_login_states(now),
        workers=store.delete_unseen_workers(now - workers_retention),
        left_pulls=_prune_left_pulls(store, report_meta) if report_meta is not None else 0,
        gone_reports=gone,
        returned_reports=returned,
    )
    log.info(
        "row prune: %d jobs, %d sessions, %d sign-in states, %d worker heartbeat rows, %d pulls that left their "
        "report, %d reports WCL no longer has deleted; %d reports seen again",
        result.jobs,
        result.sessions,
        result.login_states,
        result.workers,
        result.left_pulls,
        result.gone_reports,
        result.returned_reports,
    )
    return result
