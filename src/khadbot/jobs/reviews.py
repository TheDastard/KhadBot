"""
jobs/reviews.py

What the review routes and the review job share: the rolling review quota. (The analyst model they both name comes
from ``llm_factory.resolve_model(role="analyst")``, which ``get_llm`` itself uses.)

- ``ReviewQuota`` is a user's allowance over the last ``REVIEW_WINDOW``, worked out from the ``jobs`` table: reviews
  that are queued, running or done count, and so does one cancelled while it ran (it made model calls); failed ones
  and ones cancelled before they started don't, and a review answered from the findings cache is never a job.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

REVIEW_WINDOW = timedelta(hours=24)

# ---------------------------------------------------------------------------
# Quota
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ReviewQuota:
    """A user's review allowance. ``next_slot_at`` is when one more review frees up; None while some are left."""

    limit: int
    used: int
    next_slot_at: datetime | None

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)


def quota_from(counted: list[datetime], limit: int, window: timedelta = REVIEW_WINDOW) -> ReviewQuota:
    """The quota for a user whose counted reviews were requested at ``counted`` (oldest first)."""
    used = len(counted)
    next_slot = counted[used - limit] + window if used >= limit > 0 else None
    return ReviewQuota(limit=limit, used=used, next_slot_at=next_slot)
