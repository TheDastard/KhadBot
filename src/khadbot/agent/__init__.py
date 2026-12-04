"""
agent/__init__.py — The coach agent: a conversational chat agent built from config/agents/coach.yaml.

Public surface:
    from khadbot.agent import build_agent_executor
    from khadbot.agent import ask_coach
"""

from __future__ import annotations

from khadbot.agent.coach import ask_coach, build_agent_executor

__all__ = [
    "build_agent_executor",
    "ask_coach",
]
