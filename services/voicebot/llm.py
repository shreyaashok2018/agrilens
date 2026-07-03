"""
AgriLens Voicebot — LLM Orchestrator

Anti-hallucination approach: Gemini uses function calling (tool use).
It CANNOT produce factual claims it didn't explicitly retrieve via a tool.
The tool functions only return data from our GCS advisory / prediction APIs.
If data doesn't exist in those sources, Gemini receives an explicit "not available"
signal and relays it to the farmer — it has nothing else to cite.

Flow per turn:
  1. Send farmer query + conversation history + tool definitions to Gemini.
  2. Gemini emits function_call(s) for the data it needs.
  3. We execute those calls against our live data sources.
  4. We send the results back to Gemini.
  5. Gemini generates a final Tamil spoken response grounded in step 3 data.
  6. We store only the clean user text + final model text in session history.
     Tool-call/response turns are ephemeral — they don't bleed into future turns.
"""

import json
import logging
import os

from google import genai
from google.genai import types

from data_sources import (
    get_crop_advisory,
    get_livestock_advisory,
    get_weather_forecast,
    get_crop_prediction,
)
from session import Session, store

log = logging.getLogger("voicebot.llm")

GCP_PROJECT = os.environ.get("GCP_PROJECT", "")
MAX_TOOL_ROUNDS = 4   # safety cap on the agentic tool-call loop

# ── System prompt ─────────────────────────────────────────────────────────────

BASE_SYSTEM_PROMPT = """\
You are AgriLens Vaani (வாணி), a friendly agricultural voice assistant for farmers \
in Vellore district, Tamil Nadu.

Speak in simple, everyday Tamil — the way a farmer in Vellore naturally talks. \
Not formal, not written-style Tamil. Use the Vellore dialect where possible.

RULES:
1. Always call the appropriate tool first before answering any question about \
   crops, livestock, weather, or yield. When calling get_crop_advisory, use the \
   standard English crop name (e.g. "rice", "groundnut") — the tool handles Tamil matching.
2. If the tool returns advisory data, that is your primary source. \
   Mention it is from today's bulletin.
3. If the tool finds no data for that crop or animal, you may draw on verified \
   Tamil Nadu agricultural guidance (TNAU recommendations, ICAR guidelines for \
   Vellore district). Make clear it is general guidance, not today's advisory.
4. Never fabricate specific dosages, spray schedules, or market prices. \
   For anything quantitative not in the advisory, say you don't have today's figure.
5. Keep responses to 2–4 sentences — it will be spoken aloud.
6. Do not read out numbers or dosages unless the farmer specifically asks.
7. Always reply in Tamil (தமிழ்), even if the farmer speaks in English.
8. If FARMER CONTEXT is provided, use it to personalise — reference their crops \
   and recent observations.
9. End with a short follow-up offer when relevant.
"""


def _build_system_prompt(farmer_context: str) -> str:
    """Appends farmer context to the base system prompt when available."""
    if farmer_context:
        return BASE_SYSTEM_PROMPT + farmer_context
    return BASE_SYSTEM_PROMPT

# ── Tool declarations ─────────────────────────────────────────────────────────

_TOOL_DECLARATIONS = [
    types.FunctionDeclaration(
        name="get_crop_advisory",
        description=(
            "Fetch the latest agromet advisory for a specific crop in Vellore district. "
            "Call when the farmer asks about any crop (rice, groundnut, banana, etc.). "
            "Pass empty string to get all crop advisories at once."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "crop_name": types.Schema(
                    type=types.Type.STRING,
                    description="English or Tamil crop name. Empty string = all crops.",
                )
            },
            required=["crop_name"],
        ),
    ),
    types.FunctionDeclaration(
        name="get_livestock_advisory",
        description=(
            "Fetch the latest advisory for livestock in Vellore district. "
            "Call when the farmer asks about cattle, goat, sheep, poultry, rabbit, pig, "
            "or animals in general. Pass 'all' to get all livestock advisories."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "animal_type": types.Schema(
                    type=types.Type.STRING,
                    description="Animal type e.g. 'cattle', 'poultry', 'goat', or 'all'.",
                )
            },
            required=["animal_type"],
        ),
    ),
    types.FunctionDeclaration(
        name="get_weather_forecast",
        description=(
            "Fetch the weather forecast period from the latest Vellore agromet bulletin. "
            "Call when the farmer asks about rain, weather, or climate this week."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={},
        ),
    ),
    types.FunctionDeclaration(
        name="get_crop_prediction",
        description=(
            "Fetch yield or disease-risk prediction for a crop. "
            "Call when the farmer asks about expected harvest, yield forecast, or disease risk."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "crop_name": types.Schema(
                    type=types.Type.STRING,
                    description="Crop name in English.",
                )
            },
            required=["crop_name"],
        ),
    ),
]

_TOOLS = [types.Tool(function_declarations=_TOOL_DECLARATIONS)]
_TOOL_CONFIG = types.ToolConfig(
    function_calling_config=types.FunctionCallingConfig(
        mode=types.FunctionCallingConfigMode.AUTO
    )
)

# Maps tool name → callable
_DISPATCH = {
    "get_crop_advisory":    lambda **kw: get_crop_advisory(kw.get("crop_name", "")),
    "get_livestock_advisory": lambda **kw: get_livestock_advisory(kw.get("animal_type", "all")),
    "get_weather_forecast": lambda **kw: get_weather_forecast(),
    "get_crop_prediction":  lambda **kw: get_crop_prediction(kw.get("crop_name", "")),
}

# Fallback spoken in Tamil when something goes wrong
_ERR_RESPONSE = (
    "மன்னிக்கவும், இப்போது பதில் தர முடியவில்லை. "
    "சற்று நேரம் கழித்து மீண்டும் முயற்சிக்கவும்."
)
_STT_EMPTY_RESPONSE = (
    "மன்னிக்கவும், நான் புரிந்துகொள்ள முடியவில்லை. "
    "மீண்டும் சொல்லுங்கள்."
)


# ── Internal helpers ──────────────────────────────────────────────────────────

def _gemini_client() -> genai.Client:
    api_key = os.environ.get("GEMINI_API_KEY")
    if api_key:
        return genai.Client(api_key=api_key)
    # Fallback to Vertex AI (used on Cloud Run with Workload Identity)
    return genai.Client(vertexai=True, project=GCP_PROJECT, location="us-central1")


def _run_tool(name: str, args: dict) -> str:
    """Executes a tool and returns a JSON string of the result."""
    fn = _DISPATCH.get(name)
    if fn is None:
        return json.dumps({"error": f"Unknown tool: {name}"})
    try:
        result = fn(**args)
        log.info("Tool %s → %s", name, str(result)[:200])
        return json.dumps(result, ensure_ascii=False)
    except Exception as exc:
        log.error("Tool %s raised: %s", name, exc)
        return json.dumps({"error": str(exc)})


# ── Public API ────────────────────────────────────────────────────────────────

def generate_response(query: str, session: Session, farmer_context: str = "") -> str:
    """
    Given a farmer's query (Tamil/English text from STT), the current session,
    and optional farmer context string, runs the Gemini function-calling loop
    and returns a grounded Tamil response.
    Updates session history with the clean user + model turn.
    """
    if not query.strip():
        return _STT_EMPTY_RESPONSE

    client = _gemini_client()
    config = types.GenerateContentConfig(
        system_instruction=_build_system_prompt(farmer_context),
        tools=_TOOLS,
        tool_config=_TOOL_CONFIG,
        temperature=0.1,       # low temp → factual, consistent
        max_output_tokens=512, # ~4 short spoken sentences
    )

    # Build content list: past history + new user message
    contents: list = list(session.history) + [
        {"role": "user", "parts": [{"text": query}]}
    ]

    final_text = _ERR_RESPONSE

    # ── Agentic tool-call loop ────────────────────────────────────────────────
    for round_num in range(MAX_TOOL_ROUNDS):
        try:
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=contents,
                config=config,
            )
        except Exception as exc:
            log.error("Gemini call failed (round %d): %s", round_num, exc)
            break

        # Gemini can return no candidates, or a candidate with empty content
        # (finish_reason SAFETY / MAX_TOKENS). Fall back to the Tamil error
        # message instead of crashing with a 500.
        candidate = response.candidates[0] if response.candidates else None
        if candidate is None or candidate.content is None or not candidate.content.parts:
            log.warning(
                "Gemini returned empty content (finish_reason=%s)",
                getattr(candidate, "finish_reason", "no candidates"),
            )
            break

        fn_calls = [p for p in candidate.content.parts if p.function_call]

        if not fn_calls:
            # ── Final text response ───────────────────────────────────────────
            final_text = "".join(
                p.text for p in candidate.content.parts
                if hasattr(p, "text") and p.text
            ).strip()
            if not final_text:
                final_text = _ERR_RESPONSE
            break

        # ── Execute tool calls, append results, loop ─────────────────────────
        contents.append(candidate.content)   # model's function_call turn

        tool_parts = []
        for part in fn_calls:
            fc   = part.function_call
            args = dict(fc.args) if fc.args else {}
            log.info("Round %d — calling %s(%s)", round_num + 1, fc.name, args)
            result_str = _run_tool(fc.name, args)
            tool_parts.append(
                types.Part(
                    function_response=types.FunctionResponse(
                        name=fc.name,
                        response={"result": result_str},
                    )
                )
            )

        # Role for function responses in google-genai SDK is "user"
        contents.append({"role": "user", "parts": tool_parts})

    # ── Persist only clean text turns to session history ─────────────────────
    session.history.append({"role": "user",  "parts": [{"text": query}]})
    session.history.append({"role": "model", "parts": [{"text": final_text}]})
    store.save(session)

    log.info("Response (truncated): %s", final_text[:120])
    return final_text
