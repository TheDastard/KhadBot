"""
api/asgi.py

The ASGI types the API's plain middleware (``limits.py``, ``request_log.py``) is written against, and the one helper
they both answer with: a complete JSON response sent as ``http.response.start`` then ``http.response.body``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
Asgi = Callable[[Scope, Receive, Send], Awaitable[None]]


async def send_json(send: Send, status: int, body: bytes, headers: dict[str, str] | None = None) -> None:
    """
    Send ``body`` (already JSON-encoded) as the whole response.

    Args:
        send: The ASGI send callable.
        status: The HTTP status.
        body: The encoded JSON body.
        headers: Headers sent after ``content-type`` and ``content-length``.
    """
    raw = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    raw += [(k.encode(), v.encode()) for k, v in (headers or {}).items()]
    await send({"type": "http.response.start", "status": status, "headers": raw})
    await send({"type": "http.response.body", "body": body})
