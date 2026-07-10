"""
AgriLens Voicebot — LLM model registry & toggle.

The active model is selected with ONE env var:

    VOICEBOT_MODEL=llama-3.1-8b        # any `name` below

then redeploy (or restart uvicorn locally) and run the eval. No code changes.

Providers and how they're called:
  google            → google-genai SDK (native Gemini function calling)
  anthropic/openai/
  groq/openrouter   → OpenAI-format chat-completions API (one client,
                      different base_url + API key per provider)

NOTE: this table mirrors services/eval/config.py — the eval harness is the
source of truth for names/pricing. Keep the `name` values identical so eval
CSVs line up with what the voicebot ran. (Duplicated because only this
directory is shipped in the voicebot's Docker image.)

Utility Gemini calls (PII redaction, fact extraction) are NOT toggled — they
always use gemini-2.5-flash. The toggle covers the advisory inference only,
which is what the evaluation measures.
"""

import logging
import os
from dataclasses import dataclass

log = logging.getLogger("voicebot.model_registry")

DEFAULT_MODEL = "gemini-2.5-flash"


@dataclass(frozen=True)
class ModelSpec:
    name: str        # human label — must match services/eval/config.py
    provider: str    # google | anthropic | openai | groq | openrouter
    model_id: str    # API model string


MODELS: dict[str, ModelSpec] = {m.name: m for m in [
    # ── Proprietary ───────────────────────────────────────────────────────────
    ModelSpec("gemini-1.5-flash", "google",     "gemini-1.5-flash"),
    ModelSpec("gemini-2.5-flash", "google",     "gemini-2.5-flash"),
    ModelSpec("gemini-1.5-pro",   "google",     "gemini-1.5-pro"),
    ModelSpec("claude-haiku-4-5", "anthropic",  "claude-haiku-4-5-20251001"),
    ModelSpec("gpt-4o-mini",      "openai",     "gpt-4o-mini"),
    # ── Open-weight via Groq ──────────────────────────────────────────────────
    ModelSpec("llama-3.1-8b",     "groq",       "llama-3.1-8b-instant"),
    ModelSpec("llama-3.1-70b",    "groq",       "llama-3.3-70b-versatile"),
    ModelSpec("gemma-2-9b",       "groq",       "gemma2-9b-it"),
    # ── Open-weight via OpenRouter (free tier) ────────────────────────────────
    ModelSpec("mistral-7b",       "openrouter", "mistralai/mistral-7b-instruct:free"),
    ModelSpec("qwen2.5-7b",       "openrouter", "qwen/qwen-2-7b-instruct:free"),
]}

# OpenAI-compatible endpoints per provider ("openai" uses the SDK default).
OPENAI_COMPAT_BASE_URLS = {
    "anthropic":  "https://api.anthropic.com/v1/",
    "groq":       "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "openai":     None,
}

# Which env var holds the API key for each provider.
PROVIDER_KEY_ENV = {
    "google":     "GEMINI_API_KEY",       # or Vertex workload identity on Cloud Run
    "anthropic":  "ANTHROPIC_API_KEY",
    "openai":     "OPENAI_API_KEY",
    "groq":       "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}


def get_active_model() -> ModelSpec:
    """The model selected by VOICEBOT_MODEL, or the default when unset.

    An unknown name falls back to the default LOUDLY — a typo'd eval run
    silently testing the wrong model would poison the results table.
    """
    name = os.environ.get("VOICEBOT_MODEL", DEFAULT_MODEL).strip()
    spec = MODELS.get(name)
    if spec is None:
        log.error(
            "VOICEBOT_MODEL=%r is not in the registry %s — falling back to %s",
            name, sorted(MODELS), DEFAULT_MODEL,
        )
        return MODELS[DEFAULT_MODEL]
    return spec
