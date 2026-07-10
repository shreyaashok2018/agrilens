"""Tests for model_registry — the VOICEBOT_MODEL toggle."""

import model_registry
from model_registry import (
    DEFAULT_MODEL,
    MODELS,
    OPENAI_COMPAT_BASE_URLS,
    PROVIDER_KEY_ENV,
    get_active_model,
)


def test_default_model_when_env_unset(monkeypatch):
    monkeypatch.delenv("VOICEBOT_MODEL", raising=False)
    assert get_active_model().name == DEFAULT_MODEL


def test_env_var_selects_model(monkeypatch):
    monkeypatch.setenv("VOICEBOT_MODEL", "llama-3.1-8b")
    spec = get_active_model()
    assert spec.provider == "groq"
    assert spec.model_id == "llama-3.1-8b-instant"


def test_unknown_model_falls_back_to_default(monkeypatch):
    # A typo'd eval run must not crash the service — it falls back loudly
    monkeypatch.setenv("VOICEBOT_MODEL", "gpt-999-ultra")
    assert get_active_model().name == DEFAULT_MODEL


def test_registry_matches_eval_harness():
    # The 10 names must stay in sync with services/eval/config.py, or eval
    # CSV columns won't line up with what the voicebot actually ran.
    expected = {
        "gemini-1.5-flash", "gemini-2.5-flash", "gemini-1.5-pro",
        "claude-haiku-4-5", "gpt-4o-mini",
        "llama-3.1-8b", "llama-3.1-70b", "gemma-2-9b",
        "mistral-7b", "qwen2.5-7b",
    }
    assert set(MODELS) == expected


def test_every_provider_has_key_env_and_endpoint():
    for spec in MODELS.values():
        assert spec.provider in PROVIDER_KEY_ENV
        if spec.provider != "google":
            assert spec.provider in OPENAI_COMPAT_BASE_URLS
