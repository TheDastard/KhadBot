"""
cli/cli.py — Main REPL loop for the KhadBot CLI.

Reads input with prompt_toolkit (history, async prompt) and prints with Rich (via renderer.py). A slash command
runs its registered handler; any other message is a question about the raid data and goes to the ``ask`` handler.
``main.py cli`` (`mise run cli`) runs it with the encounter commands (cli/commands/encounter.py).
"""

from __future__ import annotations

from prompt_toolkit import PromptSession
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.styles import Style as PTStyle

from .commands import CommandFn
from .console import console
from .renderer import render_banner, render_error, render_response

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

EXIT_COMMANDS = {"/exit", "/quit", "/q"}
HELP_COMMAND = "/help"
GOODBYE = "\n[ui.muted]Exiting. May your parses be purple.[/ui.muted]\n"

HELP_TEXT = """
[ui.subheader]Available commands[/ui.subheader]

  [ui.prompt]/help[/ui.prompt]           Show this message
  [ui.prompt]/exit[/ui.prompt]           Quit the CLI
  [ui.prompt]/clear[/ui.prompt]          Clear the screen

[ui.subheader]Examples[/ui.subheader]

  /ingest aAbBcC123456      Ingest a WarcraftLogs report
  /pulls                    List its pulls
  /digest 3                 Show the digest for fight 3
  /review --fights 3,4 Why did we wipe?
                            Review chosen pulls with the analyst
  Why did we wipe?          Any other message is a question about every pull
                            of the last ingested report, as /review answers it
"""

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


async def _run_handler(handler: CommandFn, arg: str, title: str) -> None:
    """Run one handler and render its markdown; an exception is rendered as an error and the loop goes on."""
    try:
        output = await handler(arg)
    except Exception as exc:  # noqa: BLE001
        render_error(str(exc), title=title)
        return
    if output:
        render_response(output)


async def run_cli(commands: dict[str, CommandFn], ask: CommandFn) -> None:
    """
    Start the interactive CLI loop.

    Args:
        commands: ``{"/name": async handler(arg_text) -> markdown | None}``. The built-in commands (/help, /exit,
            /clear) take precedence and are always available.
        ask: Handler for any message that is not a command: receives the whole message.
    """
    commands = {k.lower(): v for k, v in commands.items()}

    render_banner()

    session: PromptSession = PromptSession(
        history=InMemoryHistory(),
        style=PT_STYLE,
        mouse_support=False,
    )

    while True:
        try:
            raw = await session.prompt_async(PROMPT_TEXT)
        except (KeyboardInterrupt, EOFError):
            console.print(GOODBYE)
            break

        user_input = raw.strip()
        if not user_input:
            continue

        # ── Built-in commands ──────────────────────────────────────────────
        if user_input.lower() in EXIT_COMMANDS:
            console.print(GOODBYE)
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
            await _run_handler(commands[name.lower()], arg.strip(), f"{name} failed")
            continue

        if name.startswith("/"):
            render_error(f"Unknown command {name}. /help lists the commands.", title="Unknown command")
            continue

        # ── A question about the raid data ─────────────────────────────────
        await _run_handler(ask, user_input, "Question failed")
