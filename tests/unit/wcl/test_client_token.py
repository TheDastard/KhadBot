"""
tests/unit/wcl/test_client_token.py

How WarcraftLogsClient gets its client-credentials token: concurrent callers share one request, and a refused pair of
credentials is remembered process-wide for a short time, so bad credentials cost one token request rather than one
per fetch. The user-token path never touches it. HTTP is mocked with respx; every credential is an obviously fake
value. ``tests/conftest.py`` forgets remembered refusals before each test.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest
import respx

from khadbot.wcl import client as client_module
from khadbot.wcl.client import (
    GRAPHQL_CLIENT_URL,
    GRAPHQL_USER_URL,
    TOKEN_URL,
    WarcraftLogsAuthError,
    WarcraftLogsClient,
)

FAKE_ID = "fake-client-id"
FAKE_SECRET = "fake-client-secret-0002"
QUERY = "query GetReportMeta($code: String!) { reportData { report(code: $code) { title } } }"


def token_ok() -> httpx.Response:
    return httpx.Response(200, json={"access_token": "fake-app-token-0002", "expires_in": 3600})


async def _fetch_many(wcl: WarcraftLogsClient, n: int) -> list[object]:
    return await asyncio.gather(*(wcl.query(QUERY, {"code": "Fake1"}) for _ in range(n)), return_exceptions=True)


@pytest.mark.parametrize("status", [400, 401, 403])
async def test_a_refused_token_is_asked_for_once_by_concurrent_fetches(status):
    with respx.mock() as r:
        token = r.post(TOKEN_URL).mock(return_value=httpx.Response(status, json={"error": "invalid_client"}))
        async with WarcraftLogsClient(FAKE_ID, FAKE_SECRET) as wcl:
            outcomes = await _fetch_many(wcl, 25)
            outcomes += await _fetch_many(wcl, 25)  # a later wave, as the next pulls start
    assert all(isinstance(o, WarcraftLogsAuthError) for o in outcomes)
    assert token.call_count == 1
    assert f"HTTP {status}" in str(outcomes[-1])


async def test_the_refusal_is_remembered_across_clients():
    with respx.mock() as r:
        token = r.post(TOKEN_URL).mock(return_value=httpx.Response(401))
        for _ in range(3):  # each ingest and each budget sync opens its own client
            async with WarcraftLogsClient(FAKE_ID, FAKE_SECRET) as wcl:
                with pytest.raises(WarcraftLogsAuthError):
                    await wcl.rate_limit()
    assert token.call_count == 1


async def test_the_token_endpoint_is_asked_again_once_the_refusal_expires(monkeypatch):
    with respx.mock() as r:
        token = r.post(TOKEN_URL).mock(side_effect=[httpx.Response(401), token_ok()])
        r.post(GRAPHQL_CLIENT_URL).mock(return_value=httpx.Response(200, json={"data": {"ok": True}}))
        async with WarcraftLogsClient(FAKE_ID, FAKE_SECRET) as wcl:
            with pytest.raises(WarcraftLogsAuthError):
                await wcl.query(QUERY)
            later = client_module.time.monotonic() + client_module.TOKEN_REFUSAL_TTL_SECONDS + 1
            monkeypatch.setattr(client_module.time, "monotonic", lambda: later)
            assert await wcl.query(QUERY) == {"ok": True}
    assert token.call_count == 2


async def test_other_credentials_are_not_affected():
    with respx.mock() as r:
        token = r.post(TOKEN_URL).mock(side_effect=[httpx.Response(401), token_ok()])
        r.post(GRAPHQL_CLIENT_URL).mock(return_value=httpx.Response(200, json={"data": {}}))
        async with WarcraftLogsClient(FAKE_ID, FAKE_SECRET) as bad:
            with pytest.raises(WarcraftLogsAuthError):
                await bad.query(QUERY)
        async with WarcraftLogsClient(FAKE_ID, "fake-fixed-secret-0003") as good:
            assert await good.query(QUERY) == {}
    assert token.call_count == 2


@pytest.mark.parametrize(
    "failure",
    [httpx.Response(500), httpx.Response(503), httpx.ConnectError("down")],
    ids=["500", "503", "network"],
)
async def test_a_transient_token_failure_is_not_remembered(failure):
    with respx.mock() as r:
        token = r.post(TOKEN_URL).mock(side_effect=[failure, token_ok()])
        r.post(GRAPHQL_CLIENT_URL).mock(return_value=httpx.Response(200, json={"data": {}}))
        async with WarcraftLogsClient(FAKE_ID, FAKE_SECRET) as wcl:
            with pytest.raises(WarcraftLogsAuthError):
                await wcl.query(QUERY)
            assert await wcl.query(QUERY) == {}
    assert token.call_count == 2


async def test_concurrent_fetches_share_one_good_token():
    with respx.mock() as r:
        token = r.post(TOKEN_URL).mock(return_value=token_ok())
        r.post(GRAPHQL_CLIENT_URL).mock(return_value=httpx.Response(200, json={"data": {}}))
        async with WarcraftLogsClient(FAKE_ID, FAKE_SECRET) as wcl:
            outcomes = await _fetch_many(wcl, 25)
    assert outcomes == [{}] * 25
    assert token.call_count == 1


async def test_a_refused_app_token_leaves_user_token_queries_alone():
    with respx.mock() as r:
        token = r.post(TOKEN_URL).mock(return_value=httpx.Response(401))
        user = r.post(GRAPHQL_USER_URL).mock(return_value=httpx.Response(200, json={"data": {"mine": 1}}))
        async with WarcraftLogsClient(FAKE_ID, FAKE_SECRET) as wcl:
            with pytest.raises(WarcraftLogsAuthError):
                await wcl.query(QUERY)
            assert await wcl.query(QUERY, user_token="fake-user-token-0002") == {"mine": 1}
    assert token.call_count == 1 and user.call_count == 1
