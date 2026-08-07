"""
AgriLens — Transcript De-identification

Strips personally identifiable information (PII) from Tamil/English farmer
conversation transcripts before they are stored in GCS.

Uses Gemini with a targeted prompt:
  - Redacts names, phone numbers, and specific village/street addresses
  - Preserves all farming content: crops, soil, pests, weather, markets
  - Works for mixed Tamil + English text

If Gemini is unavailable (network error, quota), falls back to regex-only
de-identification for phone numbers (which are the highest-risk field) and
reports `fully_deidentified=False`. The failure is logged but never surfaces
to the farmer. The caller (farmer_memory.store_transcript) discards any turn
that isn't fully de-identified rather than storing the regex-only fallback
text — the consent form promises only de-identified text is ever kept.
"""

import logging
import os
import re

from google import genai
from google.genai import types

log = logging.getLogger("voicebot.deidentify")

GCP_PROJECT = os.environ.get("GCP_PROJECT", "")

# Regex fallback for Indian phone numbers (10-digit, with or without +91 / 0)
_PHONE_RE = re.compile(
    r"(\+91[\s\-]?|0)?[6-9]\d{9}",
    re.UNICODE,
)


def deidentify_text(text: str) -> tuple[str, bool]:
    """
    Remove PII from a transcript string.

    Returns:
        (deidentified_text, fully_deidentified)
        fully_deidentified is False when Gemini was unavailable and
        only regex fallback ran.
    """
    if not text or not text.strip():
        return text, True

    # Always apply phone-number regex first (fast, deterministic)
    text_no_phones = _PHONE_RE.sub("[PHONE]", text)

    try:
        api_key = os.environ.get("GEMINI_API_KEY")
        client  = (
            genai.Client(api_key=api_key) if api_key
            else genai.Client(vertexai=True, project=GCP_PROJECT, location="us-central1")
        )

        prompt = f"""You are a de-identification engine for research data.
Your task: remove personal identifiers from this Tamil/English farmer conversation transcript.

REDACT (replace with placeholder):
- Personal names (people's names) → [NAME]
- Specific village, street, or landmark names → [LOCATION]
- Any remaining phone or ID numbers → [ID]

KEEP AS-IS (do NOT redact):
- Crop names (groundnut, paddy, tomato, etc.)
- Soil types, fertilisers, pesticides
- General district name "Vellore" is fine to keep
- Weather descriptions, seasons, market prices
- All agricultural advisory content
- General location words like "my farm", "our land", "the field"

Return ONLY the de-identified text. Same language/structure as input.
Do not add explanations.

TEXT TO DE-IDENTIFY:
{text_no_phones}"""

        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.0,
                max_output_tokens=512,
                # Disable "thinking" — it eats the output budget and can
                # return an empty redaction (see farmer_memory for details).
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
        result = (resp.text or "").strip()
        if not result:
            log.warning("Gemini returned empty de-identification response; using phone-only")
            return text_no_phones, False

        log.debug("De-identified: %r → %r", text[:60], result[:60])
        return result, True

    except Exception as exc:
        log.warning("De-identification Gemini call failed (%s); using phone-regex only", exc)
        return text_no_phones, False
