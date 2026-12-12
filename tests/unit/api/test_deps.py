"""
tests/unit/api/test_deps.py

``access_stale``: whether ``GET /v1/reports`` marks a listed report because its cached "readable" answer is missing or
older than the report routes' re-check age (``ReportAccess.stands``). The directory's SQL is tested against Postgres
in tests/integration/hosted/test_api_pg.py.

app_singleton and KeyedLocks: the per-app state the routes keep on app.state.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI

from khadbot.api.deps import KeyedLocks, access_stale, app_singleton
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


# ---------------------------------------------------------------------------
# Per-app state
# ---------------------------------------------------------------------------


def test_app_singleton_builds_once_and_keeps_a_value_set_first() -> None:
    app = FastAPI()
    made: list[object] = []

    def make() -> object:
        made.append(object())
        return made[-1]

    first = app_singleton(app, "thing", make)
    assert app_singleton(app, "thing", make) is first
    assert app.state.thing is first
    assert len(made) == 1

    preset = object()
    app.state.other = preset
    assert app_singleton(app, "other", make) is preset
    assert len(made) == 1


async def test_keyed_locks_give_one_lock_per_key() -> None:
    locks = KeyedLocks[str](4)
    assert locks.lock("a") is locks.lock("a")
    assert locks.lock("a") is not locks.lock("b")


async def test_keyed_locks_respect_the_bound_dropping_the_least_recently_used() -> None:
    locks = KeyedLocks[str](3)
    a = locks.lock("a")
    for key in ("b", "c", "a", "d"):
        locks.lock(key)
    assert len(locks) == 3
    assert locks.lock("a") is a  # used again after "b", so "b" went first
    first_b = locks.lock("b")
    assert len(locks) == 3
    assert locks.lock("b") is first_b


async def test_keyed_locks_never_drop_a_held_lock() -> None:
    locks = KeyedLocks[str](2)
    held = locks.lock("held")
    async with held:
        for i in range(10):
            locks.lock(str(i))
            assert len(locks) <= 2
        assert locks.lock("held") is held
        others = [locks.lock("x"), locks.lock("y")]
        assert all(not lock.locked() for lock in others)
        assert len(locks) == 2  # the held lock stays; idle ones go to keep the bound
    async with locks.lock("x"), locks.lock("y"):
        locks.lock("z")
        assert len(locks) == 3  # past the bound only while more than it are held
