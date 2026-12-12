"""
api/raids/wcl_request.py

One WCL request through the budget (``wcl_request``), for the report lookup's metadata fetch (``lookup.py``) and the
guild and character searches (``search.py``): it reserves points (and database points for a report listing) like any
other request, asks on the caller's own WCL token when they have one (``user_provider``), else the app's, and settles
the reservation when WCL answered or releases it when it did not. A request never waits in line: with no points free
it raises ``BudgetWaitError``, which the routes turn into a 429 ``budget_exhausted`` with ``wait_s`` and
``Retry-After`` (``api.budget.budget_response``). The reserve-or-refuse step is ``api.budget.reserve_or_wait``.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from typing import Any, Literal, NamedTuple

from fastapi import Request

from khadbot.api.budget import reserve_or_wait
from khadbot.api.deps import auth_service
from khadbot.api.views import ApiError
from khadbot.auth.clock import Clock
from khadbot.auth.errors import WclSignInRequiredError
from khadbot.auth.store import User
from khadbot.config import SearchConfig
from khadbot.encounter.ingest.fetch import TokenProvider, UserTokenRejectedError, query_wcl
from khadbot.jobs.budget import Ask
from khadbot.jobs.budget_store import BudgetManager
from khadbot.wcl.client import WarcraftLogsAPIError, WarcraftLogsPrivateReportError, WarcraftLogsRateLimitError

logger = logging.getLogger(__name__)

RATE_LIMITED_WAIT_S = 60.0  # what a client is told when WCL itself refused and did not say when to come back


def get_search_config(request: Request) -> SearchConfig:
    config: SearchConfig | None = getattr(request.app.state, "search_config", None)
    if config is None:
        config = SearchConfig()
        request.app.state.search_config = config
    return config


# ---------------------------------------------------------------------------
# Errors and answers
# ---------------------------------------------------------------------------


class BudgetWaitError(Exception):
    """The budget has no points for a request now (or WCL refused for lack of them): try again in ``wait_s``."""

    def __init__(self, wait_s: float) -> None:
        super().__init__("no points free")
        self.wait_s = wait_s


class GraphQLAnswerError(Exception):
    """WCL answered with a GraphQL error (an unknown guild or character, for one): the request was made and counted."""


def _graphql_answer(exc: WarcraftLogsAPIError) -> Exception:
    return GraphQLAnswerError(str(exc))


class WclAnswer(NamedTuple):
    """What WCL answered, and on whose token: the user's own or the app's."""

    data: dict[str, Any]
    token: Literal["user", "app"]


# ---------------------------------------------------------------------------
# The request
# ---------------------------------------------------------------------------


async def user_provider(request: Request, user: User | None) -> TokenProvider | None:
    """The user's own WCL token as a provider (a second ask forces a refresh), or None for the app token."""
    service = auth_service(request)
    if service is None or user is None or not await service.tokens.has_tokens(user.id):
        return None
    asked = 0

    async def provider() -> str:
        nonlocal asked
        asked += 1
        return await service.tokens.access_token(user.id, force_refresh=asked > 1)

    return provider


async def wcl_request(
    request: Request,
    user: User | None,
    budget: BudgetManager,
    now: Clock,
    *,
    group: str,
    gql: str,
    variables: dict[str, Any],
    points: float,
    database_points: float = 0.0,
    user_token: bool = True,
    kind: str = "search",
    graphql_error: Callable[[WarcraftLogsAPIError], Exception] = _graphql_answer,
) -> WclAnswer:
    """
    One request: reserve ``points`` (and ``database_points``) from the budget, ask WCL on the caller's token (when
    ``user_token`` and they have one, falling back to the app's when it is refused) else the app's, and settle the
    reservation when WCL answered, release it when it did not.

    Args:
        group: The budget's ``report_code`` for the request: the report, or what a search names, so the budget's
            round-robin groups it.
        kind: The reservation's job id prefix (``search``, ``lookup``).
        graphql_error: The error to raise when WCL answered with a GraphQL error (a private report included).

    Raises:
        BudgetWaitError: No points free now, or WCL refused for lack of them.
        GraphQLAnswerError: WCL answered with a GraphQL error (or what ``graphql_error`` gives).
        ApiError: 503 ``wcl_unavailable`` when WCL could not be reached.
    """
    service = auth_service(request)
    assert service is not None  # mounted with sign-in only
    provider = await user_provider(request, user) if user_token else None
    ask = Ask(
        job_id=f"{kind}:{uuid.uuid4().hex}",
        report_code=group,
        user_id=user.id if user is not None else None,
        user_token=provider is not None,
        points=points,
        database_points=database_points,
        visitor=user is None,  # signed-out callers share the visitors' allowance
        asked_at=now(),
    )
    wait_s = await reserve_or_wait(budget, ask, RATE_LIMITED_WAIT_S)
    if wait_s is not None:  # never waits in line: the client is told when to come back
        raise BudgetWaitError(wait_s)
    answered = False  # whether WCL got the request and counted it
    try:
        async with service.wcl_client() as client:
            answer: WclAnswer | None = None
            if provider is not None:
                try:
                    answer = WclAnswer(await query_wcl(client, gql, variables, provider), "user")
                except (UserTokenRejectedError, WclSignInRequiredError):
                    logger.info("The user's WCL token was not usable for a %s; using the app's", kind)
            if answer is None:
                answer = WclAnswer(await query_wcl(client, gql, variables), "app")
        answered = True
        return answer
    except WarcraftLogsRateLimitError:
        answered = True
        raise BudgetWaitError(RATE_LIMITED_WAIT_S) from None
    except WarcraftLogsAPIError as exc:
        if exc.errors or isinstance(exc, WarcraftLogsPrivateReportError):  # WCL answered about the request
            answered = True
            raise graphql_error(exc) from None
        raise ApiError(503, "wcl_unavailable", "Warcraft Logs could not be reached. Try again shortly.") from None
    finally:
        if answered:
            await budget.settle(ask.job_id, None)
        else:
            await budget.release(ask.job_id)


__all__ = [
    "RATE_LIMITED_WAIT_S",
    "BudgetWaitError",
    "GraphQLAnswerError",
    "WclAnswer",
    "get_search_config",
    "user_provider",
    "wcl_request",
]
