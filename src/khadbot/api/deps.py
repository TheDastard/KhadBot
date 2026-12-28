"""
api/deps.py

The request dependencies the routes share: the API context, the clock, sign-in and report access, and the report
directory behind ``GET /v1/reports``; and the per-app state they keep on ``app.state``.

- ``Ctx`` is the ``ApiContext`` the app was built with (``app.state.ctx``).
- ``Now`` is the clock the report lookup and searches read the time from: ``app.state.lookup_clock`` when a caller
  set one (tests), else ``auth.clock.utc_now``.
- ``app_singleton`` builds an ``app.state`` attribute on first use (the budget manager, the lookup and search
  settings, the search memos); ``KeyedLocks`` is a bounded table of a lock per key, so concurrent requests for one
  thing share one WCL request (the report lookup and the searches each keep their own table).

The WCL budget dependency (``Budget``) lives in ``budget.py``, which imports the sign-in routes.

The API mounts the sign-in service (``create_app(auth=...)``); then

- ``caller`` is ``auth.routes.optional_user`` (the signed-in user, or None for a visitor);
- ``signed_in`` is ``auth.routes.current_user`` (401 ``not_signed_in`` for a visitor);
- ``csrf`` is ``auth.routes.require_csrf``, which every state-changing route depends on;
- ``readable_report`` and ``readable_ref`` call ``ReportAccess.require_readable``, the one access rule, for the
  report a route names. A report the caller cannot read answers 404 ``report_not_found``, so the API never confirms
  that a private report exists. When WCL cannot answer the check, nothing is cached and the route answers 503.
  Once the check passes, the request's log lines carry ``report_code``, and ``pull_key`` when the route names a pull.

An app built without sign-in (the API's unit tests) has no ``app.state.auth``: ``caller`` is always None and
``readable_report`` lets every request through. The sign-in modules load the crypto library, so they are imported
inside the dependencies.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import TYPE_CHECKING, Annotated, Protocol

from fastapi import Depends, FastAPI, Request

from khadbot.api.schemas import GroupInfo, ReportInfo, ReportList
from khadbot.api.views import ApiContext, difficulty_name
from khadbot.auth.clock import Clock, utc_now
from khadbot.auth.errors import NotSignedInError
from khadbot.auth.store import AccessRecord, AccessVia, User
from khadbot.encounter.evidence import UnresolvableRef, parse_ref
from khadbot.logging_setup import add_log_ids

if TYPE_CHECKING:
    from psycopg_pool import ConnectionPool

    from khadbot.auth.service import AuthService
    from khadbot.db.queries import UserReportRow

# ---------------------------------------------------------------------------
# Per-app state
# ---------------------------------------------------------------------------


def app_singleton[T](app: FastAPI, name: str, make: Callable[[], T]) -> T:
    """
    ``app.state.<name>``, built with ``make()`` and stored there on first use.

    Args:
        app: The app (``request.app`` in a dependency).
        name: The ``app.state`` attribute; a caller (a test) may have set it already.
        make: Builds the value while the attribute is missing or None.

    Returns:
        The stored value.
    """
    value: T | None = getattr(app.state, name, None)
    if value is None:
        value = make()
        setattr(app.state, name, value)
    return value


class KeyedLocks[K: Hashable]:
    """
    A lock per key, so concurrent requests for one thing take turns (the second then finds the first's answer).

    At most ``max_size`` locks are kept: past that, the least recently used locks nobody holds are dropped. A held
    lock is never dropped, so the table outgrows the bound only while more than ``max_size`` locks are held.

    Args:
        max_size: How many locks to keep.
    """

    def __init__(self, max_size: int) -> None:
        self.max_size = max_size
        self._locks: OrderedDict[K, asyncio.Lock] = OrderedDict()

    def __len__(self) -> int:
        return len(self._locks)

    def lock(self, key: K) -> asyncio.Lock:
        """The lock for ``key``: the same one for as long as anyone holds it."""
        lock = self._locks.get(key)
        if lock is None:
            lock = self._locks[key] = asyncio.Lock()
        self._locks.move_to_end(key)
        excess = len(self._locks) - self.max_size
        if excess > 0:
            idle = [k for k, held in self._locks.items() if k != key and not held.locked()]
            for k in idle[:excess]:
                del self._locks[k]
        return lock


# ---------------------------------------------------------------------------
# Context and clock
# ---------------------------------------------------------------------------


def get_context(request: Request) -> ApiContext:
    ctx: ApiContext = request.app.state.ctx
    return ctx


def get_clock(request: Request) -> Clock:
    """The clock a caller (a test) set on ``app.state.lookup_clock``, else the real one, which is not stored."""
    clock: Clock | None = getattr(request.app.state, "lookup_clock", None)
    return clock if clock is not None else utc_now


Ctx = Annotated[ApiContext, Depends(get_context)]
Now = Annotated[Clock, Depends(get_clock)]

# ---------------------------------------------------------------------------
# Who is calling
# ---------------------------------------------------------------------------


def auth_service(request: Request) -> AuthService | None:
    """The sign-in service, or None in an app built without it."""
    service: AuthService | None = getattr(request.app.state, "auth", None)
    return service


async def caller(request: Request) -> User | None:
    """The signed-in user, or None for a visitor (and always None without sign-in)."""
    service = auth_service(request)
    if service is None:
        return None
    from khadbot.auth.routes import optional_user  # hosted only: loads the crypto library

    return await optional_user(request, service)


async def signed_in(request: Request) -> User:
    """The signed-in user; a visitor gets 401 ``not_signed_in``. Job routes are hosted-only, so there is always a user."""
    user = await caller(request)
    if user is None:
        raise NotSignedInError("Sign in with Warcraft Logs first.")
    return user


async def csrf(request: Request) -> None:
    """The CSRF check of ``auth.routes.require_csrf``: the custom header, and a browser ``Origin`` of the web app."""
    service = auth_service(request)
    if service is None:
        return
    from khadbot.auth.routes import require_csrf

    await require_csrf(request, service)


Caller = Annotated[User | None, Depends(caller)]
SignedIn = Annotated[User, Depends(signed_in)]

# ---------------------------------------------------------------------------
# Report access
# ---------------------------------------------------------------------------


async def require_readable(request: Request, code: str) -> None:
    """
    Raise ``ReportNotFoundError`` (404) unless the caller may read report ``code``; without sign-in, let everyone
    through. The request's later log lines carry a code that passed, never one that was only asked for.
    """
    service = auth_service(request)
    if service is not None:
        user = await caller(request)
        await service.access.require_readable(user.id if user is not None else None, code)
    add_log_ids(report_code=code)


async def readable_report(request: Request, code: str) -> None:
    """The dependency of every route with a ``{code}`` path parameter."""
    await require_readable(request, code)
    fight = request.path_params.get("fight")
    if isinstance(fight, str) and fight.isascii() and fight.isdigit():  # anything else is a 422
        add_log_ids(pull_key=f"{code}:{int(fight)}")


async def readable_ref(request: Request, ref: str) -> None:
    """
    The dependency of the evidence route: the caller must be able to read the ref's report. A ref that does not parse
    or names no report (a plan ref) needs no report, and the route answers it as it always did.
    """
    try:
        parsed = parse_ref(ref)
    except UnresolvableRef:
        return
    if parsed.pull_key is not None:
        await require_readable(request, parsed.pull_key.rpartition(":")[0])
        add_log_ids(pull_key=parsed.pull_key)


# ---------------------------------------------------------------------------
# Report directory
# ---------------------------------------------------------------------------


def access_stale(row: UserReportRow, stands: Callable[[AccessRecord], bool]) -> bool:
    """Whether a listed report's cached "readable" answer is missing or no longer stands, so opening it asks WCL."""
    if row.access_checked_at is None:
        return True
    via: AccessVia | None = "app" if row.access_via == "app" else "user" if row.access_via == "user" else None
    record = AccessRecord(
        readable=True, via=via, checked_at=row.access_checked_at, stands_until=row.access_stands_until
    )
    return not stands(record)


class ReportDirectory(Protocol):
    """Which reports a signed-in user sees in ``GET /v1/reports``."""

    def reports_for(self, user_id: str, limit: int) -> ReportList:
        """The reports the user has opened or ingested, newest first, at most ``limit``; ``total`` counts them all."""
        ...


def get_directory(request: Request) -> ReportDirectory | None:
    directory: ReportDirectory | None = getattr(request.app.state, "directory", None)
    return directory


Directory = Annotated[ReportDirectory | None, Depends(get_directory)]


class SqlReportDirectory:
    """
    The directory over the read-model tables: reports the user opened (a "readable" ``report_access`` row) or
    ingested (a job they requested), that have at least one projected pull, newest report start first.

    Listing asks WCL nothing. A report whose cached "readable" answer no longer stands under ``stands`` (the report
    routes' re-check ages, ``ReportAccess.stands``), or that has none, is listed with ``access_stale``: opening it
    checks again, and a "not readable" answer drops it from the list.
    """

    def __init__(self, pool: ConnectionPool, stands: Callable[[AccessRecord], bool]) -> None:
        self.pool = pool
        self.stands = stands

    def reports_for(self, user_id: str, limit: int) -> ReportList:
        from khadbot.db import queries  # hosted only: loads psycopg

        with self.pool.connection() as conn:
            found = queries.user_reports(conn, user_id, limit)
        groups: dict[str, list[GroupInfo]] = {}
        for g in found.groups:
            groups.setdefault(g.report_code, []).append(
                GroupInfo(
                    encounter_id=g.encounter_id,
                    encounter_name=g.encounter_name,
                    difficulty=g.difficulty,
                    difficulty_name=difficulty_name(g.difficulty),
                    pulls=g.pulls,
                )
            )
        reports = [
            ReportInfo(
                code=r.code,
                title=r.title,
                pulls=sum(g.pulls for g in groups.get(r.code, [])),
                groups=groups.get(r.code, []),
                access_stale=access_stale(r, self.stands),
            )
            for r in found.reports
        ]
        return ReportList(reports=reports, truncated=found.total > len(reports), total=found.total)
