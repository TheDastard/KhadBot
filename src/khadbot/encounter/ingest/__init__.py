"""
encounter/ingest/__init__.py

WarcraftLogs ingest: report metadata and paged events (``wcl_queries``, ``fetch``) are cached as raw pages with a
fetch manifest per pull (``pipeline.fetch_report``), then normalized into one events frame per pull (``normalize``)
and written to the event store (``process``). The ingest job enters through ``fetch_report`` and the process job
through ``process_pull_events``; ``ingest_report`` does both in one call.
"""

from __future__ import annotations

from khadbot.encounter.ingest.normalize import NORMALIZE_VERSION
from khadbot.encounter.ingest.pipeline import FetchedReport, fetch_report, ingest_report
from khadbot.encounter.ingest.process import (
    EventsOutcome,
    FacingOutcome,
    PullNotFetchedError,
    add_facing,
    normalize_pull_into_store,
    process_pull_events,
)

__all__ = [
    "NORMALIZE_VERSION",
    "EventsOutcome",
    "FacingOutcome",
    "FetchedReport",
    "PullNotFetchedError",
    "add_facing",
    "fetch_report",
    "ingest_report",
    "normalize_pull_into_store",
    "process_pull_events",
]
