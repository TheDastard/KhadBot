"""
tests/unit/test_llm_factory.py

Role-aware provider/model resolution: resolve_model() and get_llm(), which builds what it
names. Provider client classes are patched; no network and no real model is built.
"""

from unittest.mock import patch

import pytest

from khadbot import llm_factory
from khadbot.config import reset_config
from khadbot.llm_factory import ModelChoice, get_llm


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for key in (
        "LLM_PROVIDER_ANALYST",
        "LLM_PROVIDER_CONVERSATION",
        "ANALYST_MODEL",
        "CONVERSATION_MODEL",
        "GROQ_MODEL",
        "ANTHROPIC_MODEL",
        "OPENAI_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "g-key")
    monkeypatch.setenv("OPENAI_API_KEY", "o-key")
    reset_config()
    yield
    reset_config()


class TestRoleResolution:
    def test_no_role_uses_global_provider(self):
        with patch("langchain_groq.ChatGroq") as groq:
            get_llm()
        groq.assert_called_once()

    def test_role_provider_beats_global(self, monkeypatch):
        monkeypatch.setenv("LLM_PROVIDER_ANALYST", "openai")
        reset_config()
        with patch("langchain_openai.ChatOpenAI") as openai, patch("langchain_groq.ChatGroq") as groq:
            get_llm(role="analyst")
        openai.assert_called_once()
        groq.assert_not_called()

    def test_explicit_provider_beats_role(self, monkeypatch):
        monkeypatch.setenv("LLM_PROVIDER_ANALYST", "openai")
        reset_config()
        with patch("langchain_groq.ChatGroq") as groq, patch("langchain_openai.ChatOpenAI") as openai:
            get_llm("groq", role="analyst")
        groq.assert_called_once()
        openai.assert_not_called()

    def test_unknown_role_falls_back(self, monkeypatch):
        monkeypatch.setenv("LLM_PROVIDER_ANALYST", "openai")
        reset_config()
        with patch("langchain_groq.ChatGroq") as groq:
            get_llm(role="mystery")
        groq.assert_called_once()

    def test_role_model_override_applies(self, monkeypatch):
        monkeypatch.setenv("ANALYST_MODEL", "custom-70b")
        reset_config()
        with patch("langchain_groq.ChatGroq") as groq:
            get_llm(role="analyst")
        assert groq.call_args.kwargs["model"] == "custom-70b"

    def test_role_model_not_applied_to_other_roles(self, monkeypatch):
        monkeypatch.setenv("ANALYST_MODEL", "custom-70b")
        reset_config()
        with patch("langchain_groq.ChatGroq") as groq:
            get_llm(role="conversation")
        assert groq.call_args.kwargs["model"] != "custom-70b"


class TestResolveModel:
    def test_the_role_override_else_the_providers_model(self, monkeypatch):
        monkeypatch.setenv("LLM_PROVIDER", "anthropic")
        monkeypatch.setenv("ANTHROPIC_MODEL", "claude-x")
        reset_config()
        assert llm_factory.resolve_model(role="analyst") == ModelChoice("anthropic", "claude-x")
        monkeypatch.setenv("ANALYST_MODEL", "claude-y")
        reset_config()
        assert llm_factory.resolve_model(role="analyst") == ModelChoice("anthropic", "claude-y")
        assert llm_factory.resolve_model(role="conversation").model == "claude-x"

    def test_provider_precedence_matches_get_llm(self, monkeypatch):
        monkeypatch.setenv("LLM_PROVIDER_ANALYST", "openai")
        monkeypatch.setenv("OPENAI_MODEL", "gpt-x")
        reset_config()
        assert llm_factory.resolve_model(role="analyst") == ModelChoice("openai", "gpt-x")
        assert llm_factory.resolve_model("groq", role="analyst").provider == "groq"
        assert llm_factory.resolve_model(role="mystery").provider == "groq"

    def test_get_llm_builds_the_model_it_names(self, monkeypatch):
        monkeypatch.setenv("ANALYST_MODEL", "custom-70b")
        reset_config()
        with patch("langchain_groq.ChatGroq") as groq:
            get_llm(role="analyst")
        assert groq.call_args.kwargs["model"] == llm_factory.resolve_model(role="analyst").model == "custom-70b"

    def test_a_provider_without_a_model_setting_is_named_by_itself(self, monkeypatch):
        assert llm_factory.resolve_model("mystery") == ModelChoice("mystery", "mystery")

    def test_the_fake_provider_is_named_fake_by_the_config_and_by_the_model(self, monkeypatch):
        from khadbot.encounter.analyst.graph import model_id_of

        monkeypatch.setenv("LLM_PROVIDER", "fake")
        monkeypatch.setenv("ANALYST_MODEL", "some-real-model")  # an override that the fake provider ignores
        reset_config()
        assert llm_factory.resolve_model(role="analyst") == ModelChoice("fake", "fake")
        assert model_id_of(get_llm(role="analyst")) == "fake"  # what the review job compares it with
