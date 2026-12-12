"""
tests/unit/wcl/test_client_report_errors.py

How WarcraftLogsClient classifies WCL's answers for a report the token can't read, from the messages WCL sent on
2026-12-12 (``docs/wcl/access-and-points.md``, "Unreadable reports"): a private report raises
``WarcraftLogsPrivateReportError``, a code WCL has no report for raises ``WarcraftLogsReportNotFoundError``, and any
other GraphQL error stays a plain ``WarcraftLogsAPIError``. HTTP is mocked with respx.
"""

import httpx
import pytest
import respx

from khadbot.wcl.client import (
    GRAPHQL_CLIENT_URL,
    TOKEN_URL,
    WarcraftLogsAPIError,
    WarcraftLogsClient,
    WarcraftLogsPrivateReportError,
    WarcraftLogsReportNotFoundError,
)

# WCL's answers on the app token, recorded 2026-12-12: HTTP 200, a null report and one GraphQL error each.
PRIVATE_MESSAGE = "You do not have permission to view this report."
NOT_FOUND_MESSAGE = "This report does not exist."


def _answer(message: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "errors": [
                {"message": message, "locations": [{"line": 2, "column": 16}], "path": ["reportData", "report"]}
            ],
            "data": {"reportData": {"report": None}},
        },
    )


@pytest.fixture
def router():
    with respx.mock(assert_all_called=False) as r:
        r.post(TOKEN_URL).mock(return_value=httpx.Response(200, json={"access_token": "t", "expires_in": 3600}))
        yield r


async def _query():
    async with WarcraftLogsClient("id", "secret") as wcl:
        return await wcl.query('query { reportData { report(code: "ABC") { startTime } } }')


async def test_wcls_private_report_answer_raises_the_private_report_error(router):
    router.post(GRAPHQL_CLIENT_URL).mock(return_value=_answer(PRIVATE_MESSAGE))
    with pytest.raises(WarcraftLogsPrivateReportError) as exc:
        await _query()
    assert not isinstance(exc.value, WarcraftLogsReportNotFoundError)
    assert exc.value.errors and exc.value.errors[0]["message"] == PRIVATE_MESSAGE


async def test_wcls_missing_report_answer_raises_the_not_found_error(router):
    router.post(GRAPHQL_CLIENT_URL).mock(return_value=_answer(NOT_FOUND_MESSAGE))
    with pytest.raises(WarcraftLogsReportNotFoundError) as exc:
        await _query()
    assert not isinstance(exc.value, WarcraftLogsPrivateReportError)
    assert isinstance(exc.value, WarcraftLogsAPIError)  # callers catching every WCL error still catch it
    assert exc.value.errors and exc.value.errors[0]["message"] == NOT_FOUND_MESSAGE


async def test_any_other_graphql_error_stays_a_plain_api_error(router):
    router.post(GRAPHQL_CLIENT_URL).mock(return_value=_answer("Something else went wrong."))
    with pytest.raises(WarcraftLogsAPIError) as exc:
        await _query()
    assert type(exc.value) is WarcraftLogsAPIError
