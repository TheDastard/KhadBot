"""
cli/renderer.py — Rich rendering helpers for the KhadBot CLI.

All visual output lives here. The command handlers return markdown and this module decides how to display it.
"""

from __future__ import annotations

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
    banner_text.append("KhadBot - Raid Review", style="ui.header")
    banner_text.append("  ⚔", style="quality.legendary")

    subtitle = Text(
        "Ingest a WarcraftLogs report, then ask about its pulls. /help lists the commands.",
        justify="center",
        style="ui.muted",
    )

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
# Responses
# ---------------------------------------------------------------------------


def render_response(response: str) -> None:
    """
    Render a command's or a question's markdown answer in a panel.
    Uses Rich Markdown so headers, bold, bullet lists, tables and code blocks render properly rather than as raw
    markup.
    """
    console.print(Rule(style="dim cyan"))
    console.print(
        Panel(
            Markdown(response),
            title="[ui.subheader]KhadBot[/ui.subheader]",
            border_style="cyan",
            padding=(1, 2),
        )
    )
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
