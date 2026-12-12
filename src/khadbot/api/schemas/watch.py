"""
api/schemas/watch.py

Live report watch (``/v1/reports/{code}/watch``, ``GET /v1/watches``): a watch's status (``WatchStatus``) and the
caller's active watches (``WatchList``). ``api/watch.py`` builds them from ``watches`` rows.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class WatchStatus(BaseModel):
    """A live report watch."""

    report_code: str
    state: Literal["active", "stopped"]
    stop_reason: Literal["user", "quiet", "max_length", "sign_in", "report_unavailable", "errors"] | None = Field(
        default=None, description="Why a stopped watch stopped; null while it is active"
    )
    started_at: datetime
    last_polled_at: datetime | None
    next_poll_at: datetime | None = Field(description="When the next poll is due; null once stopped")
    stops_by: datetime | None = Field(
        description="The latest the watch runs to if no new boss fight turns up (the quiet period), capped by its "
        "maximum length; null once stopped"
    )
    expires_at: datetime = Field(description="When the watch stops whatever happens (its maximum length)")
    poll_interval_s: float
    polls: int = Field(description="Metadata reads that reached Warcraft Logs")
    polls_skipped: int = Field(description="Polls skipped because the WCL budget had no points for them")
    fights_found: int = Field(description="Boss fights the watch has handed to ingest")
    ingests: int = Field(description="Ingest jobs the watch queued; they are ordinary jobs under GET /v1/jobs/{id}")
    last_job_id: str | None = Field(description="The latest ingest job that covers a new fight")
    points_spent: float = Field(
        description="Points the polls reserved from the budget (the ingests count on their jobs)"
    )
    error: str | None = Field(
        default=None, description="Why the latest poll failed, or why the watch stopped on an error"
    )


class WatchList(BaseModel):
    """The caller's active watches, newest first."""

    watches: list[WatchStatus]
