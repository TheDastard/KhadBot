"""
api/schemas/common.py

Shared pieces of the API schemas: the API version, the literal types several areas use, the error body, and the body
of the 429 any route may answer when one address sends too many requests.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from khadbot.errors import ErrorBody as ErrorBody  # defined at the foundation so sign-in shares it

API_VERSION = "1.0.0"

Coverage = Literal["full", "partial", "none"]
Outcome = Literal["kill", "wipe"]
DifficultyName = Literal["lfr", "normal", "heroic", "mythic"]


class RateLimitedBody(ErrorBody):
    """The answer when one address sends too many requests (429 `rate_limited`); any route but health may give it."""

    wait_s: float = Field(description="Seconds until the address's request window ends, to 0.1 s; try again then")
