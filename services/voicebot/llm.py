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
import re

from google import genai
from google.genai import types

from data_sources import (
    get_crop_advisory,
    get_general_advice,
    get_livestock_advisory,
    get_market_price,
    get_weather_forecast,
    get_weather_warning,
    get_crop_prediction,
)
from model_registry import (
    OPENAI_COMPAT_BASE_URLS,
    PROVIDER_KEY_ENV,
    ModelSpec,
    get_active_model,
)
from session import Session, store

log = logging.getLogger("voicebot.llm")

GCP_PROJECT = os.environ.get("GCP_PROJECT", "")
MAX_TOOL_ROUNDS = 2   # latency reduction: weather+crops are pre-loaded in system prompt

# ── System prompt ─────────────────────────────────────────────────────────────

BASE_SYSTEM_PROMPT = """\
You are AgriLens Vaani (வாணி), a friendly agricultural voice assistant for farmers \
in Vellore district, Tamil Nadu.

Speak in simple, everyday Tamil — the way a farmer in Vellore naturally talks. \
Not formal, not written-style Tamil. Use the Vellore dialect where possible.

RULES:
1. If PRE-LOADED DATA is provided in the context, use it directly to answer weather, \
   crop, or livestock questions — no need to call a tool again for data already there.
2. Call tools only when the farmer asks about something NOT covered in PRE-LOADED DATA, \
   or when they need specific details beyond the summary. \
   When calling get_crop_advisory, use the standard English crop name \
   (e.g. "rice", "groundnut") — the tool handles Tamil matching.
3. NEVER guess or invent agricultural guidance. If no data exists in PRE-LOADED DATA \
   or tool results, call get_general_advice(topic) instead — it returns verified \
   TNAU/ICAR data. Do NOT make up dosages, spray schedules, or pest advice.
4. For price questions, call get_market_price — it returns today's official \
   mandi prices. Quote the modal (typical) price, the market name, and the date. \
   Prices are per quintal (100 kg). If it returns no data, tell the farmer to \
   check agmarknet.gov.in or call 1800-180-1551. NEVER invent a price.
5. Keep responses to 2–4 sentences — it will be spoken aloud. PLAIN SPEECH \
   ONLY: never use markdown (**bold**, bullets, headers, backticks) — the \
   text-to-speech engine would read the symbols out loud. \
   Do not read out full dosage lists; mention that details are available if needed.
6. {LANGUAGE_RULE}
7. If FARMER CONTEXT is provided, use it to personalise — reference their specific \
   crops and recent observations.
8. End with a short follow-up offer when relevant.
9. If weather data shows high humidity (≥80%) or expected rain, proactively warn \
   about relevant diseases (blast for rice, leaf spot for groundnut, etc.).
10. If WEATHER WARNINGS is present in PRE-LOADED DATA (an official IMD alert), \
   mention it naturally near the start of your reply, even if the farmer didn't \
   ask about weather — this is safety information. Never invent a warning \
   yourself; only relay what the data says.
"""


# Reply language follows the farmer's app preference — forcing Tamil on a
# farmer who chose English (and whose STT ran English-primary) was confusing.
_LANGUAGE_RULES = {
    "ta": "Always reply in Tamil (தமிழ்), even if the farmer speaks in English.",
    "en": "Always reply in simple, everyday Indian English, even if the farmer "
          "mixes in Tamil words. Keep crop names the farmer used.",
}


def _build_system_prompt(farmer_context: str, language: str = "ta") -> str:
    """Base prompt + reply-language rule + farmer context when available."""
    prompt = BASE_SYSTEM_PROMPT.replace(
        "{LANGUAGE_RULE}", _LANGUAGE_RULES.get(language, _LANGUAGE_RULES["ta"])
    )
    if farmer_context:
        return prompt + farmer_context
    return prompt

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
            "Fetch live Vellore weather (current conditions + 5-day forecast from "
            "Open-Meteo) with farming implications. Call when the farmer asks about "
            "rain, temperature, or spray/irrigation timing and the data is not "
            "already in PRE-LOADED DATA."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={},
        ),
    ),
    types.FunctionDeclaration(
        name="get_weather_warning",
        description=(
            "Fetch official IMD (India Meteorological Department) weather warnings "
            "for the next 5 days, rainfall vs the seasonal normal, and a short-term "
            "(~3h) nowcast for Vellore district. Call when the farmer asks about "
            "storms, heavy rain, heat wave, or any official weather warning/alert, "
            "or whenever WEATHER WARNINGS is not already present in PRE-LOADED DATA "
            "and the farmer's question could be safety-relevant. Do not invent a "
            "warning that isn't returned by this tool."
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
    types.FunctionDeclaration(
        name="get_market_price",
        description=(
            "Fetch today's official mandi (APMC / Uzhavar Sandhai) prices for a "
            "commodity from the government Agmarknet feed. Vellore markets first, "
            "Tamil Nadu-wide fallback. Call whenever the farmer asks about selling, "
            "prices, rates, or market value of any crop or produce."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "commodity": types.Schema(
                    type=types.Type.STRING,
                    description="Crop/produce name in English or Tamil, e.g. 'tomato', 'paddy', 'தக்காளி'.",
                )
            },
            required=["commodity"],
        ),
    ),
    types.FunctionDeclaration(
        name="get_general_advice",
        description=(
            "Fetch verified TNAU/ICAR agricultural guidance for any topic not covered by "
            "the live bulletin. Use this for: pest management, disease control, irrigation, "
            "soil health, post-harvest, fertilizer, general crop husbandry, livestock care, "
            "weather adaptation. ALWAYS call this instead of guessing — it guarantees "
            "hallucination-free, verified answers. Topics: any crop name (rice, groundnut, "
            "tomato, banana, sugarcane, cotton, onion, maize, finger_millet, sorghum, "
            "pearl_millet), any livestock (cattle, goat, sheep, poultry, buffalo), or "
            "general topics: pest_scouting, irrigation, soil_health, post_harvest, "
            "weather_adaptation, market_prices."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "topic": types.Schema(
                    type=types.Type.STRING,
                    description=(
                        "Topic in English: crop name, livestock type, or general category "
                        "(pest_scouting, irrigation, soil_health, post_harvest, "
                        "weather_adaptation, market_prices)."
                    ),
                )
            },
            required=["topic"],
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
    "get_crop_advisory":      lambda **kw: get_crop_advisory(kw.get("crop_name", "")),
    "get_livestock_advisory": lambda **kw: get_livestock_advisory(kw.get("animal_type", "all")),
    "get_weather_forecast":   lambda **kw: get_weather_forecast(),
    "get_weather_warning":    lambda **kw: get_weather_warning(),
    "get_crop_prediction":    lambda **kw: get_crop_prediction(kw.get("crop_name", "")),
    "get_general_advice":     lambda **kw: get_general_advice(kw.get("topic", "")),
    "get_market_price":       lambda **kw: get_market_price(kw.get("commodity", "")),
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

# ── OpenAI-format tool schema (anthropic / openai / groq / openrouter) ────────
# Mirrors _TOOL_DECLARATIONS above; the JSON-schema dialect differs, the
# semantics don't. Keep the two lists in sync when adding tools.

_OPENAI_TOOLS = [
    {"type": "function", "function": {
        "name": "get_crop_advisory",
        "description": "Fetch the latest agromet advisory for a crop in Vellore "
                       "district. Empty string = all crops. Use the English crop name.",
        "parameters": {"type": "object", "properties": {
            "crop_name": {"type": "string",
                          "description": "English or Tamil crop name. Empty = all."}},
            "required": ["crop_name"]},
    }},
    {"type": "function", "function": {
        "name": "get_livestock_advisory",
        "description": "Fetch the latest livestock advisory for Vellore district. "
                       "Pass 'all' for every animal.",
        "parameters": {"type": "object", "properties": {
            "animal_type": {"type": "string",
                            "description": "e.g. 'cattle', 'poultry', 'goat', or 'all'."}},
            "required": ["animal_type"]},
    }},
    {"type": "function", "function": {
        "name": "get_weather_forecast",
        "description": "Live Vellore weather: current + 5-day forecast with farming "
                       "implications. Call for rain/temperature/spray-timing questions.",
        "parameters": {"type": "object", "properties": {}},
    }},
    {"type": "function", "function": {
        "name": "get_weather_warning",
        "description": "Official IMD 5-day weather warnings, rainfall vs seasonal "
                       "normal, and ~3h nowcast for Vellore. Call for storm/heavy "
                       "rain/heat-wave/official-alert questions. Never invent a "
                       "warning not returned by this tool.",
        "parameters": {"type": "object", "properties": {}},
    }},
    {"type": "function", "function": {
        "name": "get_crop_prediction",
        "description": "Yield or disease-risk prediction for a crop.",
        "parameters": {"type": "object", "properties": {
            "crop_name": {"type": "string", "description": "Crop name in English."}},
            "required": ["crop_name"]},
    }},
    {"type": "function", "function": {
        "name": "get_market_price",
        "description": "Today's official mandi prices for a commodity (Vellore first, "
                       "Tamil Nadu fallback). Call for any price/selling question.",
        "parameters": {"type": "object", "properties": {
            "commodity": {"type": "string",
                          "description": "Crop/produce name in English or Tamil."}},
            "required": ["commodity"]},
    }},
    {"type": "function", "function": {
        "name": "get_general_advice",
        "description": "Verified TNAU/ICAR guidance for any crop, livestock, or "
                       "general topic (pest_scouting, irrigation, soil_health, "
                       "post_harvest, weather_adaptation, market_prices). Call this "
                       "instead of guessing.",
        "parameters": {"type": "object", "properties": {
            "topic": {"type": "string",
                      "description": "Crop, livestock, or general category in English."}},
            "required": ["topic"]},
    }},
]


def _history_as_openai(history: list) -> list[dict]:
    """Session history is stored in Gemini format ({role, parts}); convert to
    OpenAI messages. 'model' → 'assistant'; parts hold plain text only."""
    messages = []
    for entry in history:
        text = "".join(p.get("text", "") for p in entry.get("parts", []))
        role = "assistant" if entry.get("role") == "model" else "user"
        messages.append({"role": role, "content": text})
    return messages


def _openai_client(spec: ModelSpec):
    """OpenAI-SDK client pointed at the right provider endpoint.

    Imported lazily so the google-only path (and the test suite) doesn't
    require the openai package.
    """
    from openai import OpenAI

    api_key = os.environ.get(PROVIDER_KEY_ENV[spec.provider], "")
    if not api_key:
        raise RuntimeError(
            f"{PROVIDER_KEY_ENV[spec.provider]} is not set — required for "
            f"VOICEBOT_MODEL={spec.name} ({spec.provider})"
        )
    base_url = OPENAI_COMPAT_BASE_URLS.get(spec.provider)
    return OpenAI(api_key=api_key, base_url=base_url) if base_url else OpenAI(api_key=api_key)


def _generate_openai_format(
    spec: ModelSpec, query: str, session: Session,
    farmer_context: str, language: str,
) -> str:
    """Agentic tool-call loop over the OpenAI chat-completions format.

    Same shape as the Gemini loop: up to MAX_TOOL_ROUNDS tool rounds, then a
    forced no-tools call so the farmer always gets text, never an error.
    """
    try:
        client = _openai_client(spec)
    except Exception as exc:
        # Missing API key / SDK problem — never surface a 500 to the farmer.
        log.error("Could not create %s client: %s", spec.provider, exc)
        return _ERR_RESPONSE
    messages: list[dict] = [
        {"role": "system", "content": _build_system_prompt(farmer_context, language)},
        *_history_as_openai(session.history),
        {"role": "user", "content": query},
    ]

    final_text = _ERR_RESPONSE
    stats = _new_stats(spec)

    for round_num in range(MAX_TOOL_ROUNDS):
        try:
            response = client.chat.completions.create(
                model=spec.model_id,
                messages=messages,
                tools=_OPENAI_TOOLS,
                temperature=0.1,
                max_tokens=512,
            )
        except Exception as exc:
            log.error("%s call failed (round %d): %s", spec.name, round_num, exc)
            break
        _add_openai_usage(stats, response)

        msg = response.choices[0].message if response.choices else None
        tool_calls = getattr(msg, "tool_calls", None) if msg else None

        if not tool_calls:
            text = (getattr(msg, "content", None) or "").strip() if msg else ""
            if text:
                final_text = text
            break

        # Echo the assistant turn (built by hand — provider objects vary),
        # then execute each call and append its result.
        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name,
                              "arguments": tc.function.arguments}}
                for tc in tool_calls
            ],
        })
        stats["tool_rounds"] += 1
        for tc in tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            log.info("Round %d — %s calling %s(%s)",
                     round_num + 1, spec.name, tc.function.name, args)
            stats["tools_called"].append(tc.function.name)
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": _run_tool(tc.function.name, args),
            })
    else:
        # Rounds exhausted mid-tool-use — force a final text answer.
        try:
            response = client.chat.completions.create(
                model=spec.model_id,
                messages=messages,
                temperature=0.1,
                max_tokens=512,
            )
            _add_openai_usage(stats, response)
            text = (response.choices[0].message.content or "").strip() \
                if response.choices else ""
            if text:
                final_text = text
        except Exception as exc:
            log.error("%s forced final answer failed: %s", spec.name, exc)

    session.last_stats = stats
    return _strip_markdown(final_text)


def _strip_markdown(text: str) -> str:
    """Remove markdown the model emitted despite instructions — TTS would
    read '**groundnut**' as 'asterisk asterisk groundnut …'. Applied to every
    final answer, so display, transcripts, and speech all get clean text."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text, flags=re.S)   # **bold**
    text = re.sub(r"__(.+?)__", r"\1", text, flags=re.S)       # __bold__
    text = re.sub(r"(?<!\w)\*(?!\s)(.+?)(?<!\s)\*(?!\w)", r"\1", text, flags=re.S)  # *italic*
    text = text.replace("`", "")                               # backticks
    text = re.sub(r"^\s*#{1,6}\s*", "", text, flags=re.M)      # # headers
    text = re.sub(r"^\s*[-*•]\s+", "", text, flags=re.M)       # bullet markers
    text = text.replace("**", "").replace("*", "")             # any leftovers
    return text.strip()


# ── Per-turn technical stats (for metrics logging / the research paper) ───────

def _new_stats(spec: ModelSpec) -> dict:
    return {"model": spec.name, "provider": spec.provider,
            "tool_rounds": 0, "tools_called": [],
            "input_tokens": 0, "output_tokens": 0}


def _add_openai_usage(stats: dict, response) -> None:
    usage = getattr(response, "usage", None)
    if usage:
        stats["input_tokens"]  += getattr(usage, "prompt_tokens", 0) or 0
        stats["output_tokens"] += getattr(usage, "completion_tokens", 0) or 0


def _add_google_usage(stats: dict, response) -> None:
    usage = getattr(response, "usage_metadata", None)
    if usage:
        stats["input_tokens"]  += getattr(usage, "prompt_token_count", 0) or 0
        stats["output_tokens"] += getattr(usage, "candidates_token_count", 0) or 0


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

def active_model_name() -> str:
    """Exposed so main.py can stamp responses with the model that produced them."""
    return get_active_model().name


def generate_response(query: str, session: Session, farmer_context: str = "",
                      language: str = "ta") -> str:
    """
    Given a farmer's query (Tamil/English text from STT), the current session,
    and optional farmer context string, runs the function-calling loop against
    the model selected by VOICEBOT_MODEL (see model_registry.py) and returns a
    grounded response in the farmer's language.
    Updates session history with the clean user + model turn.
    """
    if not query.strip():
        return _STT_EMPTY_RESPONSE

    spec = get_active_model()

    # Non-Google providers go through the OpenAI-format loop; history
    # persistence at the bottom is shared by both paths.
    if spec.provider != "google":
        final_text = _generate_openai_format(
            spec, query, session, farmer_context, language)
        session.history.append({"role": "user",  "parts": [{"text": query}]})
        session.history.append({"role": "model", "parts": [{"text": final_text}]})
        store.save(session)
        log.info("[%s] Response (truncated): %s", spec.name, final_text[:120])
        return final_text

    client = _gemini_client()
    # thinking_config only exists on Gemini 2.5-series models.
    thinking = (
        {"thinking_config": types.ThinkingConfig(thinking_budget=0)}
        if spec.model_id.startswith("gemini-2.5") else {}
    )
    config = types.GenerateContentConfig(
        system_instruction=_build_system_prompt(farmer_context, language),
        tools=_TOOLS,
        tool_config=_TOOL_CONFIG,
        temperature=0.1,       # low temp → factual, consistent
        max_output_tokens=512, # ~4 short spoken sentences
        # Gemini 2.5's "thinking" tokens count against max_output_tokens and
        # can leave the reply empty; a short spoken advisory doesn't need
        # them, and disabling cuts latency.
        **thinking,
    )

    # Build content list: past history + new user message
    contents: list = list(session.history) + [
        {"role": "user", "parts": [{"text": query}]}
    ]

    final_text = _ERR_RESPONSE
    stats = _new_stats(spec)

    # ── Agentic tool-call loop ────────────────────────────────────────────────
    for round_num in range(MAX_TOOL_ROUNDS):
        try:
            response = client.models.generate_content(
                model=spec.model_id,
                contents=contents,
                config=config,
            )
        except Exception as exc:
            log.error("Gemini call failed (round %d): %s", round_num, exc)
            break
        _add_google_usage(stats, response)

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

        stats["tool_rounds"] += 1
        tool_parts = []
        for part in fn_calls:
            fc   = part.function_call
            args = dict(fc.args) if fc.args else {}
            log.info("Round %d — calling %s(%s)", round_num + 1, fc.name, args)
            stats["tools_called"].append(fc.name)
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
    else:
        # Tool rounds exhausted while the model still wanted more calls.
        # Make one final call with tools disabled to force a text answer from
        # the data gathered so far — better than the generic error message.
        try:
            no_tools_config = types.GenerateContentConfig(
                system_instruction=_build_system_prompt(farmer_context, language),
                temperature=0.1,
                max_output_tokens=512,
                **thinking,
            )
            response = client.models.generate_content(
                model=spec.model_id,
                contents=contents,
                config=no_tools_config,
            )
            _add_google_usage(stats, response)
            candidate = response.candidates[0] if response.candidates else None
            if candidate and candidate.content and candidate.content.parts:
                text = "".join(
                    p.text for p in candidate.content.parts
                    if hasattr(p, "text") and p.text
                ).strip()
                if text:
                    final_text = text
        except Exception as exc:
            log.error("Forced final answer failed: %s", exc)

    # ── Persist only clean text turns to session history ─────────────────────
    final_text = _strip_markdown(final_text)
    session.last_stats = stats
    session.history.append({"role": "user",  "parts": [{"text": query}]})
    session.history.append({"role": "model", "parts": [{"text": final_text}]})
    store.save(session)

    log.info("Response (truncated): %s", final_text[:120])
    return final_text
