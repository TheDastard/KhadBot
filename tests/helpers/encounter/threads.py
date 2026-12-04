"""
tests/helpers/encounter/threads.py

Records which thread blocking lookups run on, to prove async nodes keep them off the event loop.
"""

from __future__ import annotations

import threading
from typing import Any

import pytest


def record_threads(monkeypatch: pytest.MonkeyPatch, obj: Any, *names: str) -> list[tuple[str, int]]:
    """
    Wrap ``obj``'s methods ``names`` so each call appends ``(name, thread ident)`` to the returned list.

    Compare the idents with ``threading.get_ident()`` taken in the test coroutine: a match means the call
    ran on the event-loop thread.
    """
    calls: list[tuple[str, int]] = []

    def wrap(name: str) -> Any:
        method = getattr(obj, name)

        def recorded(*args: Any, **kwargs: Any) -> Any:
            calls.append((name, threading.get_ident()))
            return method(*args, **kwargs)

        return recorded

    for name in names:
        monkeypatch.setattr(obj, name, wrap(name))
    return calls
