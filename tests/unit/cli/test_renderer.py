"""
tests/unit/cli/test_renderer.py

Unit tests for cli/renderer.py.

What we test:
  - render_error() / render_warning(): console.print called with content
  - _build_langsmith_url(): URL structure and failure cases
  - render_langsmith_footer(): silent-skip and print cases

What we don't test:
  - The exact Rich markup/panel structure emitted — asserting Rich's rendering
    output is testing Rich, not our code. We assert on the data transformations
    and console.print call counts instead.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from khadbot.cli.renderer import (
    _build_langsmith_url,
    render_error,
    render_langsmith_footer,
    render_warning,
)

# ===========================================================================
# _build_langsmith_url
# ===========================================================================


def _mock_langsmith(org_id: str, project_id: str, api_url: str = "https://api.smith.langchain.com"):
    """Return a mock langsmith module wired with the given IDs."""
    mock_run = MagicMock()
    mock_run.session_id = project_id

    mock_client = MagicMock()
    mock_client.api_url = api_url
    mock_client.read_run.return_value = mock_run
    mock_client._get_tenant_id.return_value = org_id

    mock_module = MagicMock()
    mock_module.Client.return_value = mock_client
    return mock_module


class TestBuildLangsmithUrl:
    def test_returns_none_when_sdk_unavailable(self) -> None:
        with patch.dict("sys.modules", {"langsmith": None}):
            assert _build_langsmith_url("some-run-id") is None

    def test_returns_none_when_client_raises(self) -> None:
        mock_module = MagicMock()
        mock_module.Client.side_effect = Exception("unreachable")
        with patch.dict("sys.modules", {"langsmith": mock_module}):
            assert _build_langsmith_url("some-run-id") is None

    def test_returns_none_when_read_run_raises(self) -> None:
        mock_client = MagicMock()
        mock_client.read_run.side_effect = Exception("run not found")
        mock_module = MagicMock()
        mock_module.Client.return_value = mock_client
        with patch.dict("sys.modules", {"langsmith": mock_module}):
            assert _build_langsmith_url("some-run-id") is None

    def test_url_contains_org_id(self) -> None:
        with patch.dict("sys.modules", {"langsmith": _mock_langsmith("org-abc", "proj-xyz")}):
            url = _build_langsmith_url("run-123")
        assert "/o/org-abc/" in url

    def test_url_contains_project_id(self) -> None:
        with patch.dict("sys.modules", {"langsmith": _mock_langsmith("org-abc", "proj-xyz")}):
            url = _build_langsmith_url("run-123")
        assert "/projects/p/proj-xyz" in url

    def test_url_contains_run_id_as_peek_param(self) -> None:
        with patch.dict("sys.modules", {"langsmith": _mock_langsmith("org-abc", "proj-xyz")}):
            url = _build_langsmith_url("run-123")
        assert "peek=run-123" in url

    def test_url_does_not_contain_peeked_trace_param(self) -> None:
        with patch.dict("sys.modules", {"langsmith": _mock_langsmith("org-abc", "proj-xyz")}):
            url = _build_langsmith_url("run-123")
        assert "peeked_trace" not in url

    def test_api_subdomain_stripped_from_base(self) -> None:
        """https://api.smith.langchain.com → https://smith.langchain.com"""
        with patch.dict("sys.modules", {"langsmith": _mock_langsmith("org", "proj")}):
            url = _build_langsmith_url("run-123")
        assert url.startswith("https://smith.langchain.com")
        assert "api." not in url

    def test_full_url_structure(self) -> None:
        """Verify the complete URL matches the known-good LangSmith format."""
        run_id = "019cf2a3-d75c-7e21-b0fa-e2fbded3f5ef"
        org_id = "741b9d09-3459-4bd3-8931-bea413518c14"
        proj_id = "24b4b203-caf0-44eb-991e-e426e9f891b8"
        with patch.dict("sys.modules", {"langsmith": _mock_langsmith(org_id, proj_id)}):
            url = _build_langsmith_url(run_id)
        expected = f"https://smith.langchain.com/o/{org_id}/projects/p/{proj_id}?peek={run_id}"
        assert url == expected


# ===========================================================================
# render_langsmith_footer
# ===========================================================================


class TestRenderLangsmithFooter:
    def test_none_run_id_is_silent(self) -> None:
        with patch("khadbot.cli.renderer.console") as mock_console:
            render_langsmith_footer(None)
        mock_console.print.assert_not_called()

    def test_empty_string_run_id_is_silent(self) -> None:
        with patch("khadbot.cli.renderer.console") as mock_console:
            render_langsmith_footer("")
        mock_console.print.assert_not_called()

    def test_url_build_failure_is_silent(self) -> None:
        """If _build_langsmith_url returns None, nothing is printed."""
        with patch("khadbot.cli.renderer._build_langsmith_url", return_value=None):
            with patch("khadbot.cli.renderer.console") as mock_console:
                render_langsmith_footer("some-run-id")
        mock_console.print.assert_not_called()

    def test_prints_url_when_build_succeeds(self) -> None:
        """When _build_langsmith_url returns a URL, console.print is called."""
        with patch(
            "khadbot.cli.renderer._build_langsmith_url",
            return_value="https://smith.langchain.com/o/x/projects/p/y?peek=z",
        ):
            with patch("khadbot.cli.renderer.console") as mock_console:
                render_langsmith_footer("z")
        assert mock_console.print.called
        printed = str(mock_console.print.call_args_list)
        assert "https://smith.langchain.com" in printed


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
