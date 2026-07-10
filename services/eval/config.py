"""
AgriLens Evaluation — LLM Configuration & Pricing

Centralises model IDs, API-provider routing, and cost-per-token figures so every
eval script imports from one place.  Update prices here when models change.

PROPRIETARY MODELS (require paid API keys):
  Gemini 1.5 Flash:  $0.075 input / $0.30 output
  Gemini 2.5 Flash:  $0.30  input / $2.50 output  (non-thinking)
  Gemini 1.5 Pro:    $1.25  input / $5.00 output   (<128k ctx)
  Claude Haiku 4.5:  $0.80  input / $4.00 output
  GPT-4o-mini:       $0.15  input / $0.60 output

OPEN-SOURCE MODELS (via inference providers):
  Llama 3.1 8B  → Groq  (FREE tier, ~750 tokens/sec)
  Llama 3.1 70B → Groq  ($0.59 input / $0.79 output per 1M)
  Gemma 2 9B    → Groq  (FREE tier)
  Mistral 7B    → Together AI ($0.20 input / $0.20 output per 1M)
  Qwen2.5 7B    → Together AI ($0.20 input / $0.20 output per 1M)
    Note: Qwen2.5 has strong multilingual (incl. Tamil script) support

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
        name="gemini-1.5-flash",
        model_id="gemini-1.5-flash",
        provider="google",
        input_cost_per_1m=0.075,
        output_cost_per_1m=0.30,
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
        name="gemini-1.5-pro",
        model_id="gemini-1.5-pro",
        provider="google",
        input_cost_per_1m=1.25,
        output_cost_per_1m=5.00,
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

    # ── Open-source models via Groq (OpenAI-compatible API) ───────────────────
    # Groq provides extremely fast inference for open-weight models.
    # Free tier: ~14,400 requests/day for 8B models; paid rates for 70B.
    LLMConfig(
        name="llama-3.1-8b",
        model_id="llama-3.1-8b-instant",
        provider="groq",
        input_cost_per_1m=0.05,    # free tier: effectively $0; paid: ~$0.05
        output_cost_per_1m=0.08,
        gen_kwargs={"temperature": 0.1, "max_tokens": 8192},
    ),
    LLMConfig(
        name="llama-3.1-70b",
        model_id="llama-3.3-70b-versatile",
        provider="groq",
        input_cost_per_1m=0.59,
        output_cost_per_1m=0.79,
        gen_kwargs={"temperature": 0.1, "max_tokens": 8192},
    ),
    LLMConfig(
        name="gemma-2-9b",
        model_id="gemma2-9b-it",
        provider="groq",
        input_cost_per_1m=0.20,
        output_cost_per_1m=0.20,
        gen_kwargs={"temperature": 0.1, "max_tokens": 8192},
    ),

    # ── Open-source models via OpenRouter (free tier, no deposit required) ───────
    # OpenRouter routes to multiple inference providers. Free models use the
    # ":free" suffix — rate limited but zero cost. Sign up at openrouter.ai.
    # OPENROUTER_API_KEY → https://openrouter.ai/keys (free, no credit card)
    LLMConfig(
        name="mistral-7b",
        model_id="mistralai/mistral-7b-instruct:free",
        provider="openrouter",
        input_cost_per_1m=0.0,
        output_cost_per_1m=0.0,
        gen_kwargs={"temperature": 0.1, "max_tokens": 8192},
    ),
    LLMConfig(
        name="qwen2.5-7b",
        model_id="qwen/qwen-2-7b-instruct:free",
        provider="openrouter",
        input_cost_per_1m=0.0,
        output_cost_per_1m=0.0,
        gen_kwargs={"temperature": 0.1, "max_tokens": 8192},
        # Qwen2.5 has strong multilingual support including Tamil script —
        # particularly interesting for the Tamil translation quality metric.
    ),
]

# Convenience lookup by name
MODEL_BY_NAME: dict[str, LLMConfig] = {m.name: m for m in MODELS}

# Grouped views for paper tables
PROPRIETARY_MODELS = [m for m in MODELS if m.provider in ("google", "anthropic", "openai")]
OPEN_SOURCE_MODELS  = [m for m in MODELS if m.provider in ("groq", "openrouter")]

# Short labels for tables / charts (order matches MODELS list)
MODEL_SHORT_LABELS = {
    "gemini-1.5-flash": "gm-1.5f",
    "gemini-2.5-flash": "gm-2.5f",
    "gemini-1.5-pro":   "gm-1.5p",
    "claude-haiku-4-5": "cl-hk",
    "gpt-4o-mini":      "gpt-4m",
    "llama-3.1-8b":     "ll-8b",
    "llama-3.1-70b":    "ll-70b",
    "gemma-2-9b":       "gmma-9b",
    "mistral-7b":       "mst-7b",
    "qwen2.5-7b":       "qw-7b",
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
