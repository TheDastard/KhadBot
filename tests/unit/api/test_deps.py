"""
tests/unit/api/test_deps.py

``access_stale``: whether ``GET /v1/reports`` marks a listed report because its cached "readable" answer is missing or
older than the report routes' re-check age (``ReportAccess.stands``). The directory's SQL is tested against Postgres
in tests/integration/hosted/test_api_pg.py.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from khadbot.api.deps import access_stale
from khadbot.auth.access import ReportAccess
from khadbot.db.queries import UserReportRow


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 20, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def stands(clock):
    """The report routes' rule with the default ages: an hour on the user's token, six on the app's."""
    access = ReportAccess(
        None,  # type: ignore[arg-type]  # stands() reads no store, token or client
        None,  # type: ignore[arg-type]
        lambda: None,  # type: ignore[arg-type,return-value]
        recheck=timedelta(hours=1),
        denied_recheck=timedelta(minutes=5),
        public_recheck=timedelta(hours=6),
        clock=clock,
    )
    return access.stands


def row(**access) -> UserReportRow:
    return UserReportRow(code="ABC", title=None, start_time_ms=None, **access)


def test_a_report_without_a_cached_answer_is_stale(stands):
    assert access_stale(row(), stands)


def test_a_user_token_answer_is_fresh_until_its_recheck_age(stands, clock):
    listed = row(access_via="user", access_checked_at=clock.now)
    assert not access_stale(listed, stands)
    clock.advance(minutes=61)  # past the one-hour re-check age
    assert access_stale(listed, stands)


def test_a_public_answer_stands_for_the_longer_public_age(stands, clock):
    listed = row(access_via="app", access_checked_at=clock.now)
    clock.advance(hours=2)
    assert not access_stale(listed, stands)
    clock.advance(hours=5)  # past six hours
    assert access_stale(listed, stands)


def test_a_test_sessions_mark_stands_until_its_end(stands, clock):
    listed = row(access_via="user", access_checked_at=clock.now, access_stands_until=clock.now + timedelta(hours=3))
    clock.advance(hours=2)
    assert not access_stale(listed, stands)
    clock.advance(hours=2)
    assert access_stale(listed, stands)
