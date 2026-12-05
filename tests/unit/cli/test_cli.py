"""
tests/unit/cli/test_cli.py

The REPL loop: registered slash commands run their handler, any other message goes to the ``ask`` handler, an
unknown slash command is an error, handler errors are rendered and the loop continues, built-ins win, and /help
lists registered commands. PromptSession is scripted; no TTY, no model.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from khadbot.cli.cli import _help_text, run_cli


async def _run(commands, *lines: str, ask=None):
    questions: list[str] = []

    async def record(question: str) -> str:
        questions.append(question)
        return "the answer"

    script = iter(lines)

    async def prompt(*args, **kwargs):
        try:
            return next(script)
        except StopIteration:
            raise EOFError from None

    with (
        patch("khadbot.cli.cli.PromptSession") as session_cls,
        patch("khadbot.cli.cli.render_response") as render,
        patch("khadbot.cli.cli.render_error") as render_error,
    ):
        session_cls.return_value.prompt_async = prompt
        await run_cli(commands, ask=ask or record)
    return questions, render, render_error


@pytest.mark.asyncio
async def test_registered_command_runs_handler_with_arg_text_and_skips_ask():
    seen = []

    async def ingest(arg: str) -> str:
        seen.append(arg)
        return "## done"

    questions, render, _ = await _run({"/ingest": ingest}, "/ingest ABC --fights 1,2")
    assert seen == ["ABC --fights 1,2"]
    assert questions == []
    render.assert_called_once_with("## done")


@pytest.mark.asyncio
async def test_plain_message_goes_to_ask_and_its_answer_is_rendered():
    questions, render, _ = await _run({}, "  Why did we wipe?  ", "", "And on pull 3?")
    assert questions == ["Why did we wipe?", "And on pull 3?"]
    assert render.call_count == 2
    render.assert_called_with("the answer")


@pytest.mark.asyncio
async def test_command_name_is_case_insensitive():
    seen = []

    async def ingest(arg: str) -> None:
        seen.append(arg)

    await _run({"/Ingest": ingest}, "/INGEST x")
    assert seen == ["x"]


@pytest.mark.asyncio
async def test_none_result_renders_nothing():
    async def quiet(arg: str) -> None:
        return None

    _, render, _ = await _run({"/quiet": quiet}, "/quiet")
    render.assert_not_called()


@pytest.mark.asyncio
async def test_handler_error_is_rendered_and_loop_continues():
    async def boom(arg: str) -> str:
        raise RuntimeError("kaput")

    questions, _, render_error = await _run({"/boom": boom}, "/boom", "a question")
    render_error.assert_called_once()
    assert "kaput" in render_error.call_args.args[0]
    assert questions == ["a question"]


@pytest.mark.asyncio
async def test_ask_error_is_rendered_and_loop_continues():
    calls = []

    async def ask(question: str) -> str:
        calls.append(question)
        raise RuntimeError("no model")

    _, _, render_error = await _run({}, "first", "second", ask=ask)
    assert calls == ["first", "second"]
    assert render_error.call_count == 2
    assert "no model" in render_error.call_args.args[0]


@pytest.mark.asyncio
async def test_unknown_slash_command_is_an_error_not_a_question():
    questions, _, render_error = await _run({"/ingest": None}, "/unknown thing")
    assert questions == []
    assert "Unknown command /unknown" in render_error.call_args.args[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("exit_command", ["/exit", "/quit", "/q", "/EXIT"])
async def test_exit_commands_stop_the_loop(exit_command):
    questions, _, _ = await _run({}, exit_command, "never asked")
    assert questions == []


@pytest.mark.asyncio
async def test_builtin_exit_beats_registered_command():
    called = []

    async def sneaky(arg: str) -> None:
        called.append(arg)

    await _run({"/exit": sneaky}, "/exit")
    assert called == []


@pytest.mark.asyncio
async def test_help_and_clear_do_not_exit_or_ask():
    with patch("khadbot.cli.cli.render_banner"):
        questions, _, _ = await _run({}, "/help", "/clear", "still here?")
    assert questions == ["still here?"]


def test_help_lists_registered_commands_with_first_doc_line():
    async def ingest(arg: str) -> None:
        """Ingest a report.

        More detail.
        """

    text = _help_text({"/ingest": ingest})
    assert "/ingest" in text and "Ingest a report." in text and "More detail" not in text


def test_help_without_commands_is_unchanged():
    assert "Registered commands" not in _help_text({})
