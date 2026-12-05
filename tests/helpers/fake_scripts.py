"""
tests/helpers/fake_scripts.py

Unit tests drive the fake model provider's ``FakeChatModel`` (``khadbot.llm_fake``), the model the local stack and
CI's end-to-end run use, with scripts of their own. A script is a function ``(messages, bound tool names) ->
AIMessage``, as in ``llm_fake``.

- ``fake_model`` builds the model around a script and records every call it answers; ``calls(model)`` reads them.
- ``replay`` scripts one conversation turn by turn. Parallel analyses interleave, so they need a script that answers
  from the prompt it is given instead (``helpers.encounter.review_fakes.respond``).
- ``USAGE`` is a usage report with cache counts, for tests of what reads them.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage

from khadbot.llm_fake import FAKE_MODEL_NAME, FakeChatModel, Script, fake_usage_metadata

Call = tuple[list[str], list[BaseMessage]]

USAGE = {
    "input_tokens": 1000,
    "output_tokens": 200,
    "total_tokens": 1200,
    "input_token_details": {"cache_read": 400, "cache_creation": 100},
}


class Recorder:
    """A script that hands each call on to ``script`` and records it in ``calls`` as ``(bound tool names, messages)``."""

    def __init__(self, script: Script) -> None:
        self.script = script
        self.calls: list[Call] = []

    def __call__(self, messages: list[BaseMessage], tools: list[str]) -> AIMessage:
        self.calls.append((list(tools), list(messages)))
        return self.script(messages, tools)


def fake_model(
    script: Script,
    *,
    model_name: str = FAKE_MODEL_NAME,
    delay_seconds: float = 0.0,
    usage: dict[str, Any] | None = None,
) -> FakeChatModel:
    """A ``FakeChatModel`` playing ``script`` that records every call; copies made by ``bind_tools`` share the record."""
    return FakeChatModel(
        script=Recorder(script),
        model_name=model_name,
        delay_seconds=delay_seconds,
        usage=usage or fake_usage_metadata(),
    )


def calls(model: FakeChatModel) -> list[Call]:
    """Every call a ``fake_model`` answered, in order, as ``(bound tool names, messages)``."""
    recorder = model.script
    assert isinstance(recorder, Recorder), "build the model with fake_model to record its calls"
    return recorder.calls


def replay(*turns: AIMessage | str) -> Script:
    """
    A script that plays ``turns`` in order within one conversation: after the model's n earlier turns in the
    messages it is given, it answers with turn n. A string is a plain-text turn.

    It fails the test when the conversation outlasts the script, so "the model was not called again" is asserted by
    scripting exactly the expected turns.
    """
    script = [AIMessage(content=t) if isinstance(t, str) else t for t in turns]

    def play(messages: Sequence[BaseMessage], tools: list[str]) -> AIMessage:
        n = sum(isinstance(m, AIMessage) for m in messages)
        assert n < len(script), f"the model was called for turn {n + 1} of a {len(script)}-turn script"
        return script[n]

    return play
