"""
api/budget.py

``GET /v1/budget``: which WCL budget the signed-in user's next ingest uses, and on the shared one their allowance
left and the current wait. Hosted only: ``create_app`` mounts this router with the sign-in routes.

The budget manager comes from ``app.state.budget`` when a caller set one (tests), else it is built once from the
configuration (``jobs.budget_store.build_budget_manager``). ``Budget`` is the route dependency on it, shared by
every route that spends WCL points; it lives here rather than in ``deps.py`` because this module imports the sign-in
routes.

``AccessCheckBudget`` is the budget as the report access check uses it: ``create_app`` gives it to the sign-in
service, so an access check that has to ask WCL reserves its point first.

``budget_response`` is the 429 ``budget_exhausted`` answer every route gives when the budget has no points for a WCL
request it would make now (the report lookup, a visitor's pull, the guild and character searches).
``reserve_or_wait`` is the step before it that every such request shares (``raids.wcl_request`` and the access
check): reserve the points now, or release them and give the wait.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse

from khadbot.api.deps import app_singleton
from khadbot.api.responses import NOT_SIGNED_IN
from khadbot.api.schemas import AllowanceView, BudgetResponse, BudgetWaitBody
from khadbot.auth.errors import AccessBudgetError
from khadbot.auth.routes import Auth, CurrentUser
from khadbot.config import WclLimitScheme
from khadbot.jobs.budget import Ask
from khadbot.jobs.budget_store import BudgetManager, build_budget_manager

# ---------------------------------------------------------------------------
# No points free
# ---------------------------------------------------------------------------

BUDGET_WAIT_MESSAGE = "Warcraft Logs has no points to spare right now. Try again shortly."


def budget_response(wait_s: float) -> JSONResponse:
    """
    The 429 ``budget_exhausted`` answer for a request the budget has no points for now.

    Args:
        wait_s: Seconds until points should be free; ``Retry-After`` rounds it up, to at least 1.

    Returns:
        The response, not cached, with a ``BudgetWaitBody``.
    """
    return JSONResponse(
        status_code=429,
        headers={"Retry-After": str(max(1, math.ceil(wait_s))), "Cache-Control": "no-store"},
        content=BudgetWaitBody(code="budget_exhausted", message=BUDGET_WAIT_MESSAGE, wait_s=wait_s).model_dump(),
    )


async def reserve_or_wait(manager: BudgetManager, ask: Ask, fallback_wait_s: float) -> float | None:
    """
    Reserve ``ask``'s points now, or refuse without waiting in line.

    Args:
        manager: The budget manager.
        ask: The request's ask.
        fallback_wait_s: The wait to give when the budget has no estimate.

    Returns:
        None when the points are reserved (settle or release ``ask.job_id`` afterwards); else the reservation is
        already released and this is the seconds until points should be free.
    """
    admission = await manager.request(ask)
    if ask.job_id in admission.granted:
        return None
    wait = admission.waits.get(ask.job_id)
    await manager.release(ask.job_id)
    return max(0.0, (wait.eta - ask.asked_at).total_seconds()) if wait else fallback_wait_s


# ---------------------------------------------------------------------------
# Access checks
# ---------------------------------------------------------------------------

ACCESS_CHECK_POINTS = 1.0  # one ReportReadable request; WCL charges every request at least 1 point
ACCESS_WAIT_S = 60.0  # what a caller is told when the budget gives no estimate


class AccessCheckBudget:
    """
    The WCL budget as the report access check uses it (``auth.access.AccessBudget``): each uncached check reserves
    its point as the caller, a signed-out one against the visitors' shared allowance, so nobody can spend the
    app's points by naming report codes. A check never waits in line: without a point it is refused with the wait.

    Args:
        manager: Gives the app's budget manager, or None when the app has none (an app built without a budget,
            as most tests are): checks are then not counted.
    """

    def __init__(self, manager: Callable[[], BudgetManager | None]) -> None:
        self._manager = manager

    async def reserve(self, user_id: str | None, code: str) -> str:
        manager = self._manager()
        if manager is None:
            return ""
        ask = Ask(
            job_id=f"access:{uuid.uuid4().hex}",
            report_code=code,
            user_id=user_id,
            points=ACCESS_CHECK_POINTS,
            visitor=user_id is None,
            asked_at=datetime.now(UTC),
        )
        wait_s = await reserve_or_wait(manager, ask, ACCESS_WAIT_S)
        if wait_s is None:
            return ask.job_id
        raise AccessBudgetError(BUDGET_WAIT_MESSAGE, wait_s=wait_s)

    async def finish(self, reservation: str, *, answered: bool) -> None:
        manager = self._manager()
        if manager is None or not reservation:
            return
        if answered:
            await manager.settle(reservation, None)
        else:
            await manager.release(reservation)


def app_budget(app: FastAPI) -> BudgetManager:
    """The app's budget manager, built on first use (tests put their own on ``app.state.budget``)."""
    return app_singleton(app, "budget", build_budget_manager)


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------


def get_budget(request: Request) -> BudgetManager:
    return app_budget(request.app)


Budget = Annotated[BudgetManager, Depends(get_budget)]

router = APIRouter(prefix="/v1", tags=["budget"])


@router.get(
    "/budget",
    response_model=BudgetResponse,
    responses=NOT_SIGNED_IN,
)
async def budget(user: CurrentUser, auth: Auth, manager: Budget, response: Response) -> BudgetResponse:
    """Which WCL budget the next ingest uses, the user's allowance left and how long an ingest would wait now."""
    response.headers["Cache-Control"] = "no-store"
    cfg = manager.config
    user_token = await auth.tokens.has_tokens(user.id)
    view = await manager.view(user_id=user.id, user_token=user_token)
    user_first = (
        user_token
        and cfg.scheme is WclLimitScheme.NEW
        and not cfg.user_tokens_spend_app_budget
        and cfg.user_points_per_hour is not None
    )
    return BudgetResponse(
        fetches_with="user" if user_token else "app",
        charged_to="user_first" if user_first else "shared",
        scheme=cfg.scheme.value,
        limit_per_hour=view.limit_per_hour,
        spent=view.spent,
        held=view.held,
        resets_at=view.resets_at,
        allowance=AllowanceView(limit=view.user.limit, used=view.user.used, left=view.user.left),
        waiting_jobs=view.waiting_jobs,
        wait_s=max(0.0, (view.eta - view.as_of).total_seconds()),
    )


__all__ = [
    "AccessCheckBudget",
    "AllowanceView",
    "Budget",
    "BudgetResponse",
    "app_budget",
    "get_budget",
    "reserve_or_wait",
    "router",
]
