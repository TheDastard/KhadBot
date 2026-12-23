"""
api/cache_headers.py

The routes' caching. A pull's larger reads (positions, health) are ``private, no-cache``: revalidated on every request
by ETag, and gzipped when accepted (``revalidated_response``).

The static listings' caching, shared by ``GET /v1/cooldowns``, ``GET /v1/encounters`` and ``GET /v1/servers``: each
serves a prebuilt JSON body with an ETag and ``Cache-Control: public, max-age=N`` (``etag_response``, 304 on a
matching ``If-None-Match``), and the first two keep that body on ``app.state`` until the objects it was built from
change identity (``memo_by_identity``).
"""

from __future__ import annotations

import gzip
from collections.abc import Callable, Sequence

from fastapi import Request, Response

# ---------------------------------------------------------------------------
# ETag response
# ---------------------------------------------------------------------------


def etag_response(request: Request, body: bytes, etag: str, max_age_s: int) -> Response:
    """
    The JSON ``body`` with its ``ETag`` and ``Cache-Control: public, max-age=<max_age_s>``, or a bodiless 304 with the
    same headers when ``etag`` is one of the request's ``If-None-Match`` tags.
    """
    headers = {"ETag": etag, "Cache-Control": f"public, max-age={max_age_s}"}
    if etag in [t.strip() for t in request.headers.get("if-none-match", "").split(",")]:
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)


def revalidated_response(request: Request, etag: str, build: Callable[[], bytes]) -> Response:
    """
    The JSON ``build`` returns with its ``ETag``, gzipped when the request accepts it, or a bodiless 304 when ``etag``
    is one of the request's ``If-None-Match`` tags, in which case ``build`` isn't called. ``Cache-Control`` is
    ``private, no-cache``, for a report that may be private.
    """
    headers = {"ETag": etag, "Cache-Control": "private, no-cache", "Vary": "Accept-Encoding"}
    if etag in [t.strip() for t in request.headers.get("if-none-match", "").split(",")]:
        return Response(status_code=304, headers=headers)
    body = build()
    if "gzip" in request.headers.get("accept-encoding", ""):
        body = gzip.compress(body, compresslevel=5, mtime=0)
        headers["Content-Encoding"] = "gzip"
    return Response(content=body, media_type="application/json", headers=headers)


# ---------------------------------------------------------------------------
# Identity-keyed memo
# ---------------------------------------------------------------------------


def memo_by_identity(
    request: Request, name: str, inputs: Sequence[object], build: Callable[[], tuple[bytes, str]]
) -> tuple[bytes, str]:
    """
    The body and ETag memoized on ``app.state.<name>`` for ``inputs``, rebuilt with ``build`` when there is none yet or
    ``inputs`` differ from the memo's in length or in the identity of any item. Loaders that memoize each file on its
    modification time hand back the same objects until a file changes, so identity is enough to notice an edit.
    """
    items = tuple(inputs)
    cached: tuple[tuple[object, ...], bytes, str] | None = getattr(request.app.state, name, None)
    if cached is None or len(cached[0]) != len(items) or any(a is not b for a, b in zip(cached[0], items, strict=True)):
        cached = (items, *build())
        setattr(request.app.state, name, cached)
    return cached[1], cached[2]
