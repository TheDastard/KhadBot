"""
tests/unit/test_wiring_fake_provider.py

``wiring.check_fake_provider``: the fake model provider, a development switch, stops a hosted API or worker that is
not on plain-HTTP localhost from starting, by default or through any role's override; the local stack, the dev loop
and local mode keep it.
"""

from __future__ import annotations

import pytest

from khadbot import wiring
from khadbot.config import LLM_ROLES, reset_config
from khadbot.errors import ConfigurationError
from khadbot.main import _check_development_switches

REAL = "https://api.example.test/v1/auth/callback"
LOCAL = "http://localhost:8000/v1/auth/callback"


@pytest.fixture(autouse=True)
def hosted(monkeypatch):
    """Hosted mode, a real provider for every role and no replay; each test turns on the fake where it needs it."""
    monkeypatch.setenv("KHADBOT_MODE", "hosted")
    monkeypatch.setenv("DATABASE_URL", "postgresql://fake:fake@localhost/fake")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    for role in LLM_ROLES:
        monkeypatch.delenv(f"LLM_PROVIDER_{role.upper()}", raising=False)
    monkeypatch.delenv("KHADBOT_WCL_REPLAY", raising=False)
    reset_config()
    yield
    reset_config()


def _set(monkeypatch, **env: str) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    reset_config()


def test_default_fake_is_refused_on_a_real_deployment(monkeypatch):
    _set(monkeypatch, LLM_PROVIDER="fake", KHADBOT_WCL_REDIRECT_URI=REAL)
    with pytest.raises(ConfigurationError, match="development switch"):
        wiring.check_fake_provider()


@pytest.mark.parametrize("role", LLM_ROLES)
def test_a_role_override_is_refused_on_a_real_deployment(monkeypatch, role):
    _set(monkeypatch, **{f"LLM_PROVIDER_{role.upper()}": "fake", "KHADBOT_WCL_REDIRECT_URI": REAL})
    with pytest.raises(ConfigurationError, match=role):
        wiring.check_fake_provider()


@pytest.mark.parametrize("var", ["LLM_PROVIDER", *(f"LLM_PROVIDER_{role.upper()}" for role in LLM_ROLES)])
def test_the_fake_starts_on_plain_http_localhost(monkeypatch, var):
    _set(monkeypatch, **{var: "fake", "KHADBOT_WCL_REDIRECT_URI": LOCAL})
    wiring.check_fake_provider()  # the local stack, the dev loop and the end-to-end tests


def test_the_fake_starts_in_local_mode(monkeypatch):
    monkeypatch.delenv("KHADBOT_MODE", raising=False)
    _set(monkeypatch, LLM_PROVIDER="fake", KHADBOT_WCL_REDIRECT_URI=REAL)
    wiring.check_fake_provider()


def test_a_real_provider_starts_on_a_real_deployment(monkeypatch):
    _set(monkeypatch, KHADBOT_WCL_REDIRECT_URI=REAL)
    wiring.check_fake_provider()


def test_the_api_and_worker_exit_with_the_reason(monkeypatch):
    _set(monkeypatch, LLM_PROVIDER="fake", KHADBOT_WCL_REDIRECT_URI=REAL)
    with pytest.raises(SystemExit, match="fake model provider answers for default"):
        _check_development_switches()
