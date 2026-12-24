"""
encounter/ingest/__init__.py

WarcraftLogs ingest: report metadata and paged events (``wcl_queries``, ``fetch``) are cached as raw pages with a
fetch manifest per pull (``pipeline.fetch_report``), then normalized into one events frame per pull (``normalize``)
and written to the event store (``process``). The ingest job enters through ``fetch_report`` and the process job
through ``process_pull_events``; ``ingest_report`` does both in one call. ``add_replay_auras`` fetches the two
replay-only requests (``replay_auras``) for pulls already loaded.
"""

from __future__ import annotations

from khadbot.encounter.ingest.normalize import NORMALIZE_VERSION
from khadbot.encounter.ingest.pipeline import (
    AddedReplayAuras,
    FetchedReport,
    ReplayGap,
    add_replay_auras,
    estimate_replay_points,
    fetch_report,
    ingest_report,
    replay_aura_gaps,
)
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
    "AddedReplayAuras",
    "EventsOutcome",
    "FacingOutcome",
    "FetchedReport",
    "PullNotFetchedError",
    "ReplayGap",
    "add_facing",
    "add_replay_auras",
    "estimate_replay_points",
    "fetch_report",
    "ingest_report",
    "normalize_pull_into_store",
    "process_pull_events",
    "replay_aura_gaps",
]
