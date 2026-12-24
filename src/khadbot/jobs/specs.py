"""
jobs/specs.py

Job specs: the serializable description of one unit of work. A spec says what to do and on whose behalf, and
never carries a credential: ``auth`` names a user by ID, and the job resolves a WCL token at run time
(``jobs.run.TokenResolver``).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from khadbot.encounter.models import Depth

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


class AppAuth(BaseModel):
    """Fetch with the app's own WCL token (public reports; the app's hourly points)."""

    model_config = ConfigDict(frozen=True)

    kind: Literal["app"] = "app"


class UserAuth(BaseModel):
    """Fetch as a signed-in user, with that user's WCL token resolved at run time. Holds the user ID only."""

    model_config = ConfigDict(frozen=True)

    kind: Literal["user"] = "user"
    user_id: str = Field(min_length=1)


Auth = Annotated[AppAuth | UserAuth, Field(discriminator="kind")]

# ---------------------------------------------------------------------------
# Specs
# ---------------------------------------------------------------------------


class IngestReport(BaseModel):
    """Fetch the raw pages of one report's pulls (every encounter fight when ``fights`` is None); no normalizing."""

    model_config = ConfigDict(frozen=True)

    job: Literal["ingest_report"] = "ingest_report"
    code: str = Field(min_length=1)
    fights: list[int] | None = None
    auth: Auth = Field(default_factory=AppAuth)
    offline: bool = False  # read the raw page cache only; never call WCL
    refresh_meta: bool = False  # refetch report.json only and update stored pulls
    live: bool = False  # queued by a live report watch: the WCL budget lets it use the headroom ordinary jobs leave
    # Queued for a signed-out visitor (always app auth): the WCL budget counts it against the visitors' shared
    # allowance. It changes who pays, not what is fetched, so two specs that differ only here do the same work.
    visitor: bool = False
    # What happens to the two replay-only requests (crowd control on enemies, movement buffs): ``with`` makes them for
    # each newly loaded pull; ``skip`` leaves them out (a live watch's ingests, which load one pull at a time);
    # ``only`` makes nothing else, for the pulls a ``skip`` ingest loaded (queued when the watch ends).
    replay_auras: Literal["with", "skip", "only"] = "with"

    @model_validator(mode="after")
    def _refresh_needs_wcl(self) -> IngestReport:
        if self.refresh_meta and self.offline:
            raise ValueError("refresh_meta refetches report metadata from WCL and cannot run offline")
        if self.replay_auras == "only" and (self.offline or self.refresh_meta):
            raise ValueError("an ingest of the replay auras alone only fetches from WCL")
        if self.visitor and (not isinstance(self.auth, AppAuth) or self.live):
            raise ValueError("a visitor's ingest fetches with the app's token and is never live")
        return self


class ProcessPull(BaseModel):
    """Normalize one fetched pull into the event store, build and store its records (hosted: project them)."""

    model_config = ConfigDict(frozen=True)

    job: Literal["process_pull"] = "process_pull"
    pull_key: str = Field(min_length=1)


class ReviewPull(BaseModel):
    """Run the analyst's standard review of one pull, or return its cached findings."""

    model_config = ConfigDict(frozen=True)

    job: Literal["review_pull"] = "review_pull"
    pull_key: str = Field(min_length=1)
    depth: Depth = "standard"
    # The analyst model id the caller expects (the one it priced the review for). The job fails, before any model
    # call, when the configured analyst model is another one. None accepts whatever is configured.
    model: str | None = None


JobSpec = Annotated[IngestReport | ProcessPull | ReviewPull, Field(discriminator="job")]
