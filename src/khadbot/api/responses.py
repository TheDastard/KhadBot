"""
api/responses.py

The OpenAPI error-response entries the routers share, so each is declared once. Every value is a ``responses=`` map
for a FastAPI route or router; spread several into one (``{**NOT_SIGNED_IN, **CSRF_FAILED}``).

``behind_access_check`` is what every route behind the report access check (``deps.readable_report``,
``readable_ref``, ``require_readable``) may answer: the 404 for a report the caller cannot read (with the route's own
text), the 503 when WCL cannot answer the check and the 429 when the budget has no point for it. A route that answers
one of these codes for more reasons declares its own entry after the spread, which replaces the shared one.
"""

from __future__ import annotations

from typing import Any

from khadbot.api.schemas import BudgetWaitBody, ErrorBody

Responses = dict[int | str, dict[str, Any]]

# ---------------------------------------------------------------------------
# Sign-in and CSRF
# ---------------------------------------------------------------------------

NOT_SIGNED_IN: Responses = {401: {"model": ErrorBody, "description": "Not signed in (not_signed_in)"}}
CSRF_FAILED: Responses = {403: {"model": ErrorBody, "description": "CSRF check failed (csrf_failed)"}}

# ---------------------------------------------------------------------------
# Report access check
# ---------------------------------------------------------------------------

ACCESS_CHECK_UNAVAILABLE: Responses = {
    503: {"model": ErrorBody, "description": "Warcraft Logs could not answer the access check (wcl_unavailable)"}
}
# The check had to ask WCL and the budget has no point for the caller (auth.access.AccessBudgetError).
ACCESS_BUDGET_RESPONSE: Responses = {
    429: {
        "model": BudgetWaitBody,
        "description": "No WCL points free to check access to the report now (budget_exhausted); see wait_s",
    }
}


def behind_access_check(not_found: str) -> Responses:
    """
    The 404, 503 and 429 of a route behind the report access check.

    Args:
        not_found: The route's 404 description, which covers a report the caller cannot read.

    Returns:
        A ``responses=`` map with the three entries.
    """
    return {
        404: {"model": ErrorBody, "description": not_found},
        **ACCESS_CHECK_UNAVAILABLE,
        **ACCESS_BUDGET_RESPONSE,
    }


# ---------------------------------------------------------------------------
# Requests WCL answers directly (search, lookup)
# ---------------------------------------------------------------------------

WCL_LOOKUP_ERRORS: Responses = {
    422: {"model": ErrorBody, "description": "Missing or invalid query parameter (bad_request)"},
    429: {"model": BudgetWaitBody, "description": "No WCL points free now (budget_exhausted); see wait_s"},
    503: {"model": ErrorBody, "description": "Warcraft Logs could not answer (wcl_unavailable)"},
}

# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def bad_request(what: str) -> Responses:
    """
    The 422 FastAPI answers for a request that fails validation.

    Args:
        what: What was invalid, as the route words it (``Invalid path parameter``).

    Returns:
        A ``responses=`` map with the 422 entry, ``<what> (bad_request)``.
    """
    return {422: {"model": ErrorBody, "description": f"{what} (bad_request)"}}
