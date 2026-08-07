"""
AgriLens Evaluation — LLM Configuration & Pricing

Centralises model IDs, API-provider routing, and cost-per-token figures so every
eval script imports from one place.  Update prices here when models change.

PROPRIETARY MODELS (require paid API keys):
  Gemini 3.6 Flash:  $0.10 input / $0.40 output  (latest stable, Jul 2026)
  Gemini 2.5 Flash:  $0.30 input / $2.50 output  (non-thinking, confirmed working)
  Gemini 3.5 Flash:  $0.10 input / $0.40 output  (replaces 2.5-pro; unavailable to new users)
  Claude Haiku 4.5:  $0.80  input / $4.00 output
  GPT-4o-mini:       $0.15  input / $0.60 output

OPEN-SOURCE MODELS (via inference providers):
  GPT-OSS 20B   → Groq  ($0.075 input / $0.30 output per 1M, 1000 t/s)
    replaces: llama-3.1-8b-instant (6K TPM on free tier) + gemma2-9b-it (decommissioned)
  Llama 3.3 70B → Groq  ($0.59 input / $0.79 output per 1M, 280 t/s)
  Gemma 4 31B   → OpenRouter free (google/gemma-4-31b-it:free, 256K ctx, multilingual)
    replaces: mistral-7b-instruct:free (404, endpoint removed)
  Tencent Hy3   → OpenRouter free (tencent/hy3:free, 295B MoE, 256K ctx)
    replaces: qwen-2-7b-instruct:free (404, endpoint removed)

API KEY SETUP:
  GEMINI_API_KEY   → https://aistudio.google.com (free quota available)
  ANTHROPIC_API_KEY → https://console.anthropic.com (pay-as-you-go)
  OPENAI_API_KEY   → https://platform.openai.com (pay-as-you-go)
  GROQ_API_KEY       → https://console.groq.com (FREE, generous rate limits)
  OPENROUTER_API_KEY → https://openrouter.ai/keys (FREE, no credit card needed)

Sources:
  https://ai.google.dev/gemini-api/docs/models/gemini
  https://www.anthropic.com/pricing
  https://openai.com/api/pricing/
  https://groq.com/pricing/
  https://api.together.xyz/models
"""

from dataclasses import dataclass, field
from typing import Literal

Provider = Literal["google", "anthropic", "openai", "groq", "openrouter"]


@dataclass(frozen=True)
class LLMConfig:
    """Immutable descriptor for one LLM variant used in evaluation."""

    name: str                   # Human-readable label (used as CSV column)
    model_id: str               # API model string
    provider: Provider

    # Cost in USD per 1 000 000 tokens (split by direction)
    input_cost_per_1m:  float
    output_cost_per_1m: float

    # API-call kwargs forwarded to the client (temperature, etc.)
    gen_kwargs: dict = field(default_factory=dict)

    def cost_usd(self, input_tokens: int, output_tokens: int) -> float:
        """Return total cost in USD for a single call."""
        return (
            input_tokens  * self.input_cost_per_1m  / 1_000_000
            + output_tokens * self.output_cost_per_1m / 1_000_000
        )


# ── Model registry ────────────────────────────────────────────────────────────

MODELS: list[LLMConfig] = [
    LLMConfig(
        name="gemini-3.6-flash",
        model_id="gemini-3.6-flash",
        provider="google",
        input_cost_per_1m=0.10,
        output_cost_per_1m=0.40,
        gen_kwargs={"temperature": 0.1, "max_output_tokens": 65536},
    ),
    LLMConfig(
        name="gemini-2.5-flash",
        model_id="gemini-2.5-flash",
        provider="google",
        input_cost_per_1m=0.30,
        output_cost_per_1m=2.50,
        gen_kwargs={
            "temperature": 0.1,
            "max_output_tokens": 65536,
            "thinking_budget": 0,   # disable thinking for non-thinking mode pricing
        },
    ),
    LLMConfig(
        name="gemini-3.5-flash",
        model_id="gemini-3.5-flash",
        provider="google",
        input_cost_per_1m=0.10,
        output_cost_per_1m=0.40,
        gen_kwargs={"temperature": 0.1, "max_output_tokens": 65536},
    ),
    LLMConfig(
        name="claude-haiku-4-5",
        model_id="claude-haiku-4-5-20251001",
        provider="anthropic",
        input_cost_per_1m=0.80,
        output_cost_per_1m=4.00,
        gen_kwargs={"temperature": 0.1, "max_tokens": 8192},
    ),
    LLMConfig(
        name="gpt-4o-mini",
        model_id="gpt-4o-mini",
        provider="openai",
        input_cost_per_1m=0.15,
        output_cost_per_1m=0.60,
        gen_kwargs={"temperature": 0.1, "max_tokens": 8192},
    ),

    # ── Open-source models via Groq ───────────────────────────────────────────
    # NOTE: Groq on_demand tier has very low TPM — gpt-oss-20b moved to
    # OpenRouter free instead (80 TPM on Groq can't fit our prompts).
    # llama-3.3-70b has TPD limit; if exhausted, wait for daily reset.
    LLMConfig(
        name="llama-3.3-70b",
        model_id="llama-3.3-70b-versatile",
        provider="groq",
        input_cost_per_1m=0.59,
        output_cost_per_1m=0.79,
        gen_kwargs={"temperature": 0.1, "max_tokens": 8192},
    ),

    # ── Open-source models via OpenRouter (free tier, no deposit required) ───────
    # Free models use the ":free" suffix.
    # tencent/hy3:free removed (no longer offered as free).
    # mistral-7b-instruct:free and qwen-2-7b-instruct:free — 404 (endpoints removed).
    LLMConfig(
        name="gpt-oss-20b",
        model_id="openai/gpt-oss-20b:free",
        provider="openrouter",
        input_cost_per_1m=0.0,
        output_cost_per_1m=0.0,
        gen_kwargs={"temperature": 0.1, "max_tokens": 8192},
        # OpenAI's open-weight 21B MoE — also on OpenRouter free tier
    ),
    LLMConfig(
        name="gemma-4-31b",
        model_id="google/gemma-4-31b-it:free",
        provider="openrouter",
        input_cost_per_1m=0.0,
        output_cost_per_1m=0.0,
        gen_kwargs={"temperature": 0.1, "max_tokens": 8192},
        # Google Gemma 4 31B — 256K ctx, 140+ languages incl. Tamil
    ),
]

# Convenience lookup by name
MODEL_BY_NAME: dict[str, LLMConfig] = {m.name: m for m in MODELS}

# Grouped views for paper tables
PROPRIETARY_MODELS = [m for m in MODELS if m.provider in ("google", "anthropic", "openai")]
OPEN_SOURCE_MODELS  = [m for m in MODELS if m.provider in ("groq", "openrouter")]

# Short labels for tables / charts (order matches MODELS list)
MODEL_SHORT_LABELS = {
    "gemini-3.6-flash": "gm-3.6f",
    "gemini-2.5-flash": "gm-2.5f",
    "gemini-3.5-flash": "gm-3.5f",
    "claude-haiku-4-5": "cl-hk",
    "gpt-4o-mini":      "gpt-4m",
    "gpt-oss-20b":      "oss-20b",
    "llama-3.3-70b":    "ll-70b",
    "gemma-4-31b":      "gm4-31b",
    "tencent-hy3":      "hy3",
}


# ── Evaluation task configuration ─────────────────────────────────────────────

# Path to golden dataset (relative to this file's directory)
GOLDEN_PDFS_DIR  = "golden/pdfs"
GOLDEN_JSONS_DIR = "golden/jsons"

# Voicebot endpoint (override with VOICEBOT_URL env var in CI)
VOICEBOT_URL = "http://localhost:8080"

# Test farmer ID used for automated voicebot eval (must exist on dev server)
TEST_FARMER_ID = "eval_test_001"

# Maximum concurrent API calls per model (avoid rate-limit errors)
MAX_CONCURRENCY = 3

# ── Schema for parser output (mirrors pdf_pipeline/parser.py Pydantic models) ─

REQUIRED_BULLETIN_KEYS = {
    "district",
    "bulletin_no",
    "bulletin_date",
    "forecast_period",
    "livestock_advisories",
    "crop_advisories",
}

REQUIRED_CROP_ADVISORY_KEYS = {
    "crop", "crop_ta", "stage", "priority", "category", "action", "action_ta",
    "reason", "reason_ta",
}

REQUIRED_LIVESTOCK_ADVISORY_KEYS = {
    "animal", "animal_ta", "priority", "category", "action", "action_ta",
    "reason", "reason_ta",
}
