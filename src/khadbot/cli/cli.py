"""
cli/cli.py — Main REPL loop for the WoW Coaching Agent CLI.

Wires together:
  - prompt_toolkit for input (history, tab completion, multi-line)
  - Rich for all output (via renderer.py)
  - ToolPanel + ToolPanelCallbackHandler for live tool progress
  - The agent (injected via `agent_fn`) so this module stays UI-only

The app runs it through `main.py cli` (`mise run cli`), which injects the coach and the encounter commands.
`python -m khadbot.cli.cli` runs it with the placeholder echo agent, for UI work without the agent stack.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from prompt_toolkit import PromptSession
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.styles import Style as PTStyle

from khadbot.config import get_config

from .console import console
from .renderer import (
    render_agent_response,
    render_banner,
    render_error,
    render_langsmith_footer,
    render_user_message,
)
from .tool_panel import ToolPanel, ToolPanelCallbackHandler

# ---------------------------------------------------------------------------
# Prompt Toolkit styling
# Keeps the input prompt visually consistent with the Rich theme.
# ---------------------------------------------------------------------------

PT_STYLE = PTStyle.from_dict(
    {
        "prompt": "bold ansiyellow",
    }
)

PROMPT_TEXT: StyleAndTextTuples = [("class:prompt", "⚔  ")]

# Commands that aren't passed to the agent
EXIT_COMMANDS = {"/exit", "/quit", "/q"}
HELP_COMMAND = "/help"

HELP_TEXT = """
[ui.subheader]Available commands[/ui.subheader]

  [ui.prompt]/help[/ui.prompt]           Show this message
  [ui.prompt]/exit[/ui.prompt]           Quit the CLI
  [ui.prompt]/clear[/ui.prompt]          Clear the screen

[ui.subheader]Examples[/ui.subheader]

  /ingest aAbBcC123456      Ingest a WarcraftLogs report
  /pulls                    List its pulls
  /digest 3                 Show the digest for fight 3
  /review Why did we wipe?  Review the pulls with the analyst

  Any other message goes to the coach, which answers from the model and
  its persona; it has no character, log or sim data of its own.
"""

# ---------------------------------------------------------------------------
# Agent type alias
# An agent function accepts a question string and a list of LangChain
# callbacks, and returns the response string.
# ---------------------------------------------------------------------------

AgentFn = Callable[[str, list], Awaitable[str]]

# A slash-command handler: receives the text after the command, returns markdown to render (or None).
CommandFn = Callable[[str], Awaitable[str | None]]


# ---------------------------------------------------------------------------
# REPL
# ---------------------------------------------------------------------------


def _help_text(commands: dict[str, CommandFn]) -> str:
    """HELP_TEXT plus one line per registered command (first line of the handler docstring)."""
    if not commands:
        return HELP_TEXT
    lines = ["", "[ui.subheader]Registered commands[/ui.subheader]", ""]
    for name, fn in sorted(commands.items()):
        doc = (fn.__doc__ or "").strip().splitlines()
        lines.append(f"  [ui.prompt]{name}[/ui.prompt]  {doc[0] if doc else ''}")
    return HELP_TEXT + "\n".join(lines) + "\n"


async def run_cli(agent_fn: AgentFn | None = None, commands: dict[str, CommandFn] | None = None) -> None:
    """
    Start the interactive CLI loop.

    Parameters
    ----------
    agent_fn:
        Async callable `(question: str, callbacks: list) -> str`.
        If None, a placeholder echo function is used so the UI can be
        developed and tested independently of the agent.
    commands:
        Optional ``{"/name": async handler(arg_text) -> markdown | None}``. Built-in
        commands (/help, /exit, /clear) take precedence and are always available.
    """
    if agent_fn is None:
        agent_fn = _echo_agent
    commands = {k.lower(): v for k, v in (commands or {}).items()}

    render_banner()

    session: PromptSession = PromptSession(
        history=InMemoryHistory(),
        style=PT_STYLE,
        mouse_support=False,
    )

    while True:
        # ── Input ──────────────────────────────────────────────────────────
        try:
            raw = await session.prompt_async(PROMPT_TEXT)
        except (KeyboardInterrupt, EOFError):
            console.print("\n[ui.muted]Exiting. May your parses be purple.[/ui.muted]\n")
            break

        user_input = raw.strip()
        if not user_input:
            continue

        # ── Built-in commands ──────────────────────────────────────────────
        if user_input.lower() in EXIT_COMMANDS:
            console.print("\n[ui.muted]Exiting. May your parses be purple.[/ui.muted]\n")
            break

        if user_input.lower() == HELP_COMMAND:
            console.print(_help_text(commands))
            continue

        if user_input.lower() == "/clear":
            console.clear()
            render_banner()
            continue

        # ── Registered commands ────────────────────────────────────────────
        name, _, arg = user_input.partition(" ")
        if name.lower() in commands:
            try:
                output = await commands[name.lower()](arg.strip())
            except Exception as exc:  # noqa: BLE001
                render_error(str(exc), title=f"{name} failed")
                continue
            if output:
                render_agent_response(output)
            continue

        # ── Agent invocation ───────────────────────────────────────────────
        render_user_message(user_input)

        handler = ToolPanelCallbackHandler()

        try:
            async with handler.panel:
                response = await agent_fn(user_input, [handler])
        except Exception as exc:  # noqa: BLE001
            render_error(str(exc), title="Agent Error")
            continue

        render_agent_response(response)

        if get_config().observability.langchain_tracing:
            render_langsmith_footer(handler.run_id)


# ---------------------------------------------------------------------------
# Placeholder agent (used when no real agent is injected)
# Drives the tool panel and the response rendering without a model, tools or data, for UI work.
# ---------------------------------------------------------------------------

# Steps the placeholder agent shows in the tool panel: (tool name, detail, result summary).
_DEMO_STEPS: tuple[tuple[str, str, str], ...] = (
    ("placeholder", "demo step 1 of 2", "nothing fetched"),
    ("placeholder", "demo step 2 of 2", "nothing fetched"),
)


async def _echo_agent(question: str, callbacks: list) -> str:
    """Drive the tool panel with placeholder steps, then echo the question back.

    Args:
        question: The user's message.
        callbacks: LangChain callbacks; the first one's ``panel`` is driven when given.

    Returns:
        A markdown reply that echoes the question and says no model or data is attached.
    """
    panel: ToolPanel = callbacks[0].panel if callbacks else ToolPanel()

    for tool_name, detail, result in _DEMO_STEPS:
        panel.start_tool(tool_name, detail)
        await asyncio.sleep(0.8)  # long enough to see the running state
        panel.finish_tool(tool_name, result)

    return (
        "## Placeholder agent\n\n"
        f"You asked: **{question}**\n\n"
        "This is the placeholder agent: no model, tools or data are attached, so the steps above were a demo "
        "of the tool panel. Run `mise run cli` for the coach and the encounter commands."
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    asyncio.run(run_cli())


if __name__ == "__main__":
    main()
