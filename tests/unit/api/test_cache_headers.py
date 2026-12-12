"""
tests/unit/api/test_cache_headers.py

``etag_response`` (the body or a 304 with the same headers) and ``memo_by_identity`` (rebuilt only when its inputs
change identity), on a small app.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient

from khadbot.api.cache_headers import etag_response, memo_by_identity

BODY = b'{"items":[1,2]}'
ETAG = '"abc123"'


def build() -> tuple[FastAPI, TestClient]:
    app = FastAPI()

    @app.get("/listing")
    def listing(request: Request) -> Response:
        return etag_response(request, BODY, ETAG, 600)

    return app, TestClient(app)


# ---------------------------------------------------------------------------
# etag_response
# ---------------------------------------------------------------------------


def test_serves_body_with_etag_and_cache_control() -> None:
    _, client = build()
    resp = client.get("/listing")
    assert resp.status_code == 200
    assert resp.content == BODY
    assert resp.headers["content-type"] == "application/json"
    assert resp.headers["etag"] == ETAG
    assert resp.headers["cache-control"] == "public, max-age=600"


def test_matching_if_none_match_answers_304_with_same_headers() -> None:
    _, client = build()
    resp = client.get("/listing", headers={"If-None-Match": f'"other", {ETAG}'})
    assert resp.status_code == 304
    assert resp.content == b""
    assert resp.headers["etag"] == ETAG
    assert resp.headers["cache-control"] == "public, max-age=600"


def test_other_etag_serves_the_body() -> None:
    _, client = build()
    resp = client.get("/listing", headers={"If-None-Match": '"stale"'})
    assert resp.status_code == 200
    assert resp.content == BODY


# ---------------------------------------------------------------------------
# memo_by_identity
# ---------------------------------------------------------------------------


def memo_app(inputs: list[list[Any]], builds: list[int]) -> TestClient:
    app = FastAPI()

    @app.get("/memo")
    def memo(request: Request) -> Response:
        current = inputs[0]

        def build_body() -> tuple[bytes, str]:
            builds.append(1)
            return f"{len(builds)}".encode(), f'"{len(builds)}"'

        body, etag = memo_by_identity(request, "memo", current, build_body)
        return Response(content=body, headers={"ETag": etag})

    return TestClient(app)


def test_memo_builds_once_for_the_same_objects() -> None:
    a, b = object(), object()
    inputs: list[list[Any]] = [[a, b]]
    builds: list[int] = []
    client = memo_app(inputs, builds)
    assert client.get("/memo").content == b"1"
    inputs[0] = [a, b]  # a new list of the same objects
    assert client.get("/memo").content == b"1"
    assert len(builds) == 1


def test_memo_rebuilds_when_an_object_changes_identity() -> None:
    a, b = object(), object()
    inputs: list[list[Any]] = [[a, b]]
    builds: list[int] = []
    client = memo_app(inputs, builds)
    client.get("/memo")
    inputs[0] = [a, object()]
    resp = client.get("/memo")
    assert resp.content == b"2"
    assert resp.headers["etag"] == '"2"'


def test_memo_rebuilds_when_the_count_changes() -> None:
    a = object()
    inputs: list[list[Any]] = [[a]]
    builds: list[int] = []
    client = memo_app(inputs, builds)
    client.get("/memo")
    inputs[0] = [a, object()]
    assert client.get("/memo").content == b"2"
    inputs[0] = []
    assert client.get("/memo").content == b"3"
