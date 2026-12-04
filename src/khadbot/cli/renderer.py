"""
cli/renderer.py — Rich rendering helpers for the WoW Coaching Agent CLI.

All visual output lives here. The agent and tool layers stay plain Python;
they return structured data and this module decides how to display it.
"""

from __future__ import annotations

from datetime import datetime

from rich.markdown import Markdown
from rich.panel import Panel
from rich.rule import Rule
from rich.text import Text

from .console import console

# ---------------------------------------------------------------------------
# Welcome banner
# ---------------------------------------------------------------------------


def render_banner() -> None:
    banner_text = Text(justify="center")
    banner_text.append("⚔  ", style="quality.legendary")
    banner_text.append("KhadBot- Agentic WoW Assitant", style="ui.header")
    banner_text.append("  ⚔", style="quality.legendary")

    subtitle = Text("Ask anything about your character, logs, or gear.", justify="center", style="ui.muted")

    console.print()
    console.print(
        Panel(
            f"{banner_text}\n{subtitle}",
            border_style="bright_cyan",
            padding=(1, 4),
        )
    )
    console.print()


# ---------------------------------------------------------------------------
# Conversation rendering
# ---------------------------------------------------------------------------


def render_user_message(message: str) -> None:
    """Print the user's message in the conversation transcript."""
    ts = Text(datetime.now().strftime("%H:%M"), style="ui.muted")
    label = Text(" You  ", style="bold bright_yellow on grey19")
    header = Text.assemble(ts, "  ", label)
    console.print(header)
    console.print(f"  {message}", style="bright_white")
    console.print()


def render_agent_response(response: str) -> None:
    """
    Render the agent's coaching response.
    Uses Rich Markdown so headers, bold, bullet lists, and code blocks
    in the LLM output render properly rather than as raw markup.
    """
    console.print(Rule(style="dim cyan"))
    console.print(
        Panel(
            Markdown(response),
            title="[ui.subheader]KhadBot - Personal Coach[/ui.subheader]",
            border_style="cyan",
            padding=(1, 2),
        )
    )
    console.print()


# ---------------------------------------------------------------------------
# LangSmith trace footer
# ---------------------------------------------------------------------------


def _build_langsmith_url(run_id: str) -> str | None:
    """
    Build a LangSmith trace URL for the given run ID.

    Fetches org and project IDs from the SDK since both are required for
    the URL structure: /o/{org_id}/projects/p/{project_id}?peek={run_id}

    Returns None if the SDK is unavailable or any API call fails.
    """
    try:
        from langsmith import Client

        client = Client()
        run = client.read_run(run_id)
        org_id = client._get_tenant_id()
        project_id = str(run.session_id)
        base_url = client.api_url.rstrip("/").replace("//api.", "//", 1)
        return f"{base_url}/o/{org_id}/projects/p/{project_id}?peek={run_id}"
    except Exception:
        return None


def render_langsmith_footer(run_id: str | None) -> None:
    """
    Print a dim footer line with the LangSmith trace URL for this run.

    Shown after every agent response when LangSmith tracing is active.
    Silently skipped when run_id is None (tracing disabled or not yet
    supported by the active provider).

    Args:
        run_id:  The LangChain run UUID captured from on_chain_start.
    """
    if not run_id:
        return

    url = _build_langsmith_url(run_id)
    if not url:
        return

    footer = Text()
    footer.append("  🔍 Trace  ", style="ui.muted")
    footer.append(url, style="link " + url + " ui.muted")

    console.print(footer)
    console.print()


# ---------------------------------------------------------------------------
# Error / warning helpers
# ---------------------------------------------------------------------------


def render_error(message: str, title: str = "Error") -> None:
    console.print(Panel(message, title=f"[ui.error]{title}[/ui.error]", border_style="red"))
    console.print()


def render_warning(message: str) -> None:
    console.print(f"[ui.warning]⚠  {message}[/ui.warning]")
    console.print()
