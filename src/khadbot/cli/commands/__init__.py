"""
cli/commands/__init__.py

The REPL's handlers. Each takes the text after the command (or the whole plain message) and returns markdown to
render, or None. ``encounter.py`` holds them all: ``COMMANDS`` for the slash commands and ``ask_command`` for a
plain message.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

# A handler: receives the text after the command, returns markdown to render (or None).
CommandFn = Callable[[str], Awaitable[str | None]]

__all__ = ["CommandFn"]
