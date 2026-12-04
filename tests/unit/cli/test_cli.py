"""
tests/unit/cli/test_cli.py

Unit tests for cli/cli.py.

What we test:
  - _echo_agent(): runs only placeholder steps, the same ones for any question
  - _echo_agent(): every step it starts is finished (DONE) on return
  - _echo_agent(): drives the panel from the first callback when provided, and works without callbacks
  - _echo_agent(): returns a non-empty reply that echoes the question and says no model or data is attached

What we don't test:
  - run_cli() REPL loop — covered by integration tests (test_repl_loop.py)
  - main() — one-liner asyncio.run wrapper, not worth a unit test
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from khadbot.cli.cli import _echo_agent
from khadbot.cli.tool_panel import ToolPanel, ToolState

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _panel() -> ToolPanel:
    """Return a ToolPanel with Live disabled."""
    p = ToolPanel()
    p._live = None
    return p


def _handler(panel: ToolPanel) -> MagicMock:
    handler = MagicMock()
    handler.panel = panel
    return handler


async def _run(question: str, panel: ToolPanel | None = None) -> tuple[str, ToolPanel]:
    """Run _echo_agent with zero sleep and return (response, panel)."""
    p = panel or _panel()
    with patch("asyncio.sleep", new=AsyncMock(return_value=None)):
        response = await _echo_agent(question, [_handler(p)])
    return response, p


# ===========================================================================
# Panel steps
# ===========================================================================


class TestEchoAgentSteps:
    async def test_runs_only_placeholder_steps(self) -> None:
        _, panel = await _run("check my log and run a sim")
        assert panel._tools
        assert {e.tool_name for e in panel._tools} == {"placeholder"}

    @pytest.mark.parametrize("question", ["hello", "why is my DPS low?", "what trinket should I use"])
    async def test_steps_do_not_depend_on_question(self, question: str) -> None:
        _, reference = await _run("hello")
        _, panel = await _run(question)
        assert [(e.tool_name, e.detail) for e in panel._tools] == [(e.tool_name, e.detail) for e in reference._tools]

    async def test_all_steps_reach_done_state(self) -> None:
        """Every step started by _echo_agent must be finished (DONE) on return."""
        _, panel = await _run("hello")
        for entry in panel._tools:
            assert entry.state == ToolState.DONE, f"{entry.tool_name} was left in state {entry.state}"

    async def test_uses_panel_from_callback(self) -> None:
        """_echo_agent must drive the panel from callbacks[0], not a new one."""
        p = _panel()
        await _run("hello", panel=p)
        assert len(p._tools) > 0

    async def test_runs_without_callbacks(self) -> None:
        with patch("asyncio.sleep", new=AsyncMock(return_value=None)):
            response = await _echo_agent("hello", [])
        assert response


# ===========================================================================
# Response content
# ===========================================================================


class TestEchoAgentResponse:
    async def test_returns_non_empty_string(self) -> None:
        response, _ = await _run("hello")
        assert isinstance(response, str)
        assert len(response) > 0

    async def test_response_contains_question(self) -> None:
        """The placeholder response echoes the question back."""
        response, _ = await _run("why is my DPS low?")
        assert "why is my DPS low?" in response

    async def test_response_says_nothing_is_attached(self) -> None:
        response, _ = await _run("hello")
        assert "placeholder agent" in response
        assert "no model" in response

    @pytest.mark.parametrize("name", ["Raider.IO", "SimC", "Icy Veins", "RAG"])
    async def test_response_names_no_data_source(self, name: str) -> None:
        response, _ = await _run("hello")
        assert name not in response
