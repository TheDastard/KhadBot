"""
api/schemas/budget.py

``GET /v1/budget``: the WCL budget as the signed-in user sees it (``BudgetResponse``), with their own allowance of
the shared points (``AllowanceView``).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AllowanceView(BaseModel):
    """One allowance in WCL points for the current window."""

    limit: float
    used: float
    left: float


class BudgetResponse(BaseModel):
    """The WCL budget as the signed-in user sees it."""

    fetches_with: Literal["user", "app"] = Field(
        description="Whose WCL token the next ingest fetches with: the user's own when they are signed in to WCL."
    )
    charged_to: Literal["shared", "user_first"] = Field(
        description="Whose points WCL charges: the app's shared points, or the user's own pool first."
    )
    scheme: Literal["current", "new"] = Field(description="WCL's limit scheme for the app's account.")
    limit_per_hour: float = Field(description="The app's WCL points per window.")
    spent: float = Field(description="Points spent this window, as WCL last reported plus jobs settled since.")
    held: float = Field(description="Points reserved by jobs running now.")
    resets_at: datetime = Field(description="When WCL's current window ends and the allowances start again.")
    allowance: AllowanceView = Field(description="The user's own allowance of the shared points.")
    waiting_jobs: int = Field(description="Ingests waiting for points, across all users.")
    wait_s: float = Field(description="Seconds an ingest of a typical night asked for now would wait; 0 starts now.")
