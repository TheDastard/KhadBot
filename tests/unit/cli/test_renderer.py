"""
tests/unit/cli/test_renderer.py

Unit tests for cli/renderer.py.

What we test:
  - render_error() / render_warning(): console.print called with content
  - render_response(): the markdown is printed in one titled panel

What we don't test:
  - The exact Rich markup/panel structure emitted — asserting Rich's rendering
    output is testing Rich, not our code. We assert on the data transformations
    and console.print call counts instead.
"""

from __future__ import annotations

from unittest.mock import patch

from rich.panel import Panel

from khadbot.cli.renderer import render_error, render_response, render_warning

# ===========================================================================
# render_response
# ===========================================================================


class TestRenderResponse:
    def test_prints_the_markdown_in_a_khadbot_panel(self) -> None:
        with patch("khadbot.cli.renderer.console") as mock_console:
            render_response("### Review")
        panels = [c.args[0] for c in mock_console.print.call_args_list if c.args and isinstance(c.args[0], Panel)]
        assert len(panels) == 1
        assert "KhadBot" in panels[0].title
        assert panels[0].renderable.markup == "### Review"


# ===========================================================================
# render_error / render_warning
# ===========================================================================


class TestRenderErrorAndWarning:
    """
    These functions are thin console.print wrappers, but they're worth
    smoke-testing: they appear in the REPL error handler path and a bad
    import or argument error would silently swallow exceptions at runtime.
    """

    def test_render_error_calls_print(self) -> None:
        with patch("khadbot.cli.renderer.console") as mock_console:
            render_error("Something went wrong")
        assert mock_console.print.called

    def test_render_error_custom_title(self) -> None:
        with patch("khadbot.cli.renderer.console") as mock_console:
            render_error("Timeout", title="SimC Error")
        panel = mock_console.print.call_args_list[0][0][0]
        assert "SimC Error" in panel.title

    def test_render_warning_calls_print(self) -> None:
        with patch("khadbot.cli.renderer.console") as mock_console:
            render_warning("Rate limit approaching")
        assert mock_console.print.called

    def test_render_warning_includes_message(self) -> None:
        with patch("khadbot.cli.renderer.console") as mock_console:
            render_warning("Rate limit approaching")
        printed = str(mock_console.print.call_args_list)
        assert "Rate limit approaching" in printed
