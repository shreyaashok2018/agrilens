"""
Sends extracted PDF text to Gemini 1.5 Flash and returns structured advisories.
Handles three sections from IMD Vellore bulletins:
  1. Weather summary + forecast
  2. Livestock advisories
  3. Agricultural (crop) advisories
"""

import json
import logging
import os
import time
from typing import Any

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

log = logging.getLogger("pdf_parser")

SYSTEM_PROMPT = """
You are AgriLens, an agricultural advisory parser for Tamil Nadu farmers in Vellore district.
You receive raw text extracted from an IMD/TANUVAS Agromet advisory bulletin.

The bulletin has two sections you must extract:
1. Livestock Advisory (cattle, small ruminants, rabbits, pigs, poultry, general)
2. Agricultural Advisory (crop-wise: Rice/Paddy, Groundnut, Coconut, Mango, Banana, etc.)

Ignore all weather tables, weather summaries, and forecast data — those are handled by a separate pipeline.

Rules:
- Extract ONLY information present in the text. Never invent data.
- Translate all action and reason fields into Tamil (action_ta, reason_ta).
- For livestock, identify the specific animal type. Use "general" if the advisory applies to all animals.
- For crops, extract one advisory object per distinct recommendation (a crop may have multiple advisories).
- Priority "high" = pest outbreak, disease risk, poisoning risk, or extreme weather impact.
  Priority "medium" = fertilizer, irrigation, spray timing, seed treatment.
  Priority "low" = general management, variety selection, routine practice.
- Keep action fields concise (max 25 words). Reason fields explain the condition driving the advice.
"""

PARSE_PROMPT = """
Extract all advisory content from this Vellore district Agromet bulletin.

BULLETIN TEXT:
{text}

Return a JSON object with EXACTLY this structure:

{{
  "district": "Vellore",
  "bulletin_no": "string or null",
  "bulletin_date": "YYYY-MM-DD or null",
  "forecast_period": "string e.g. 03.06.2026-07.06.2026 or null",
  "livestock_advisories": [
    {{
      "animal": "cattle | small_ruminants | rabbit | pig | poultry | general",
      "animal_ta": "Tamil name for the animal",
      "priority": "high | medium | low",
      "category": "disease | nutrition | management | hygiene | heat_stress | poisoning",
      "action": "What the farmer should do (English, max 25 words)",
      "action_ta": "Tamil translation of action",
      "reason": "Why (max 20 words, based on weather or risk described)",
      "reason_ta": "Tamil translation of reason"
    }}
  ],
  "crop_advisories": [
    {{
      "crop": "English crop name e.g. Rice, Groundnut, Banana",
      "crop_ta": "Tamil crop name",
      "stage": "crop stage if mentioned e.g. sowing, vegetative, harvesting, else null",
      "priority": "high | medium | low",
      "category": "pest | disease | irrigation | fertilizer | harvest | planting | general",
      "action": "What the farmer should do (English, max 25 words)",
      "action_ta": "Tamil translation of action",
      "reason": "Why (max 20 words)",
      "reason_ta": "Tamil translation of reason"
    }}
  ]
}}
"""


# ── Pydantic schemas ──────────────────────────────────────────────────────────

class LivestockAdvisory(BaseModel):
    animal: str
    animal_ta: str
    priority: str
    category: str
    action: str
    action_ta: str
    reason: str
    reason_ta: str


class CropAdvisory(BaseModel):
    crop: str
    crop_ta: str
    stage: str | None
    priority: str
    category: str
    action: str
    action_ta: str
    reason: str
    reason_ta: str


class BulletinOutput(BaseModel):
    district: str
    bulletin_no: str | None
    bulletin_date: str | None
    forecast_period: str | None
    livestock_advisories: list[LivestockAdvisory]
    crop_advisories: list[CropAdvisory]


# ── Main parser ───────────────────────────────────────────────────────────────

def parse_bulletin(text: str, max_retries: int = 3) -> dict[str, Any]:
    """
    Sends extracted text to Gemini 1.5 Flash, returns validated structured dict.
    Retries up to max_retries times on validation failure with corrective prompt.
    """
    api_key = os.environ.get("GEMINI_API_KEY")
    client  = (
        genai.Client(api_key=api_key)
        if api_key
        else genai.Client(vertexai=True, project=os.environ["GCP_PROJECT"], location="us-central1")
    )

    # Cap text to avoid exceeding context limits (~14k chars covers a full bulletin)
    prompt = PARSE_PROMPT.format(text=text[:14000])

    last_error = None
    for attempt in range(1, max_retries + 1):
        try:
            log.info("Gemini call attempt %d/%d", attempt, max_retries)
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    temperature=0.1,
                    max_output_tokens=65536,  # was 8192 — too low, caused truncated JSON
                ),
            )
            raw = json.loads(response.text)
            validated = BulletinOutput(**raw)

            log.info(
                "Parsed: %d livestock advisories, %d crop advisories",
                len(validated.livestock_advisories),
                len(validated.crop_advisories),
            )
            return validated.model_dump()

        except (json.JSONDecodeError, ValidationError, KeyError) as e:
            last_error = e
            log.warning("Attempt %d failed validation: %s", attempt, e)
            if attempt < max_retries:
                # Give Gemini the error on retry so it can self-correct
                prompt += f"\n\nYour previous response failed validation with error: {e}. Fix and return valid JSON."
                time.sleep(2 ** attempt)

    log.error("All retries failed. Last error: %s", last_error)
    return {
        "district": "Vellore",
        "bulletin_no": None,
        "bulletin_date": None,
        "forecast_period": None,
        "livestock_advisories": [],
        "crop_advisories": [],
        "parse_error": str(last_error),
    }
