"""
AgriLens Voicebot — Farmer Memory

Per-farmer persistent context with two layers:
  1. Profile   — stable details from onboarding (crops sown, farm size, soil type)
  2. Snippets  — facts extracted from conversations, stored permanently for pilot

Pilot phase: no TTL. Every observation is kept for the full research period
so you have a complete record to analyse. Category is retained as metadata
for future analysis (irrigation patterns, pest events, etc.) and to make
switching to TTL later a one-line change.

Storage:  gs://{GCS_BUCKET}/farmers/{farmer_id}/context.json
          Swap _load_raw / _save_raw for Firestore calls when you scale up.
"""

import json
import logging
import os
from datetime import datetime, timezone
from typing import Optional

from google import genai
from google.cloud import storage
from google.genai import types

log = logging.getLogger("voicebot.farmer_memory")

GCS_BUCKET  = os.environ.get("GCS_BUCKET", "agrilens-all")
GCP_PROJECT = os.environ.get("GCP_PROJECT", "")

# Pilot: keep all snippets up to this cap; oldest dropped when exceeded.
# 200 covers a full growing season of daily interactions with headroom.
MAX_SNIPPETS = 200

_EMPTY_PROFILE = {
    "name":             None,
    "district":         "Vellore",
    "language":         "ta",
    "farm_size_acres":  None,
    "soil_type":        None,
    "crops_sown":       [],   # populated from onboarding screen 4
}


# ── Storage backend (swap these two for Firestore migration) ──────────────────

def _gcs_path(farmer_id: str) -> str:
    return f"farmers/{farmer_id}/context.json"


def _load_raw(farmer_id: str) -> dict:
    try:
        client = storage.Client()
        blob   = client.bucket(GCS_BUCKET).blob(_gcs_path(farmer_id))
        if not blob.exists():
            return {}
        return json.loads(blob.download_as_text())
    except Exception as exc:
        log.error("load_raw failed for %s: %s", farmer_id, exc)
        return {}


def _save_raw(farmer_id: str, data: dict) -> None:
    try:
        data["farmer_id"]  = farmer_id
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        client = storage.Client()
        client.bucket(GCS_BUCKET).blob(_gcs_path(farmer_id)).upload_from_string(
            json.dumps(data, ensure_ascii=False, indent=2),
            content_type="application/json",
        )
    except Exception as exc:
        log.error("_save_raw failed for %s: %s", farmer_id, exc)


# ── Public API ────────────────────────────────────────────────────────────────

def load_context(farmer_id: str) -> dict:
    """
    Returns the farmer's profile + all stored snippets.
    Safe to call on first use — returns empty defaults if no context exists yet.
    """
    raw = _load_raw(farmer_id)
    return {
        "profile":  raw.get("profile", dict(_EMPTY_PROFILE)),
        "snippets": raw.get("snippets", []),
    }


def upsert_profile(farmer_id: str, **updates) -> None:
    """
    Merge profile field updates for this farmer.
    Called from the app backend when onboarding data changes.
    Example:  upsert_profile("f123", crops_sown=["paddy", "groundnut"], soil_type="clay")
    """
    raw = _load_raw(farmer_id)
    raw.setdefault("profile",  dict(_EMPTY_PROFILE))
    raw.setdefault("snippets", [])
    raw["profile"].update({k: v for k, v in updates.items() if v is not None})
    _save_raw(farmer_id, raw)


def add_snippet(
    farmer_id: str,
    text: str,
    crop: Optional[str] = None,
    category: str = "general",
) -> None:
    """
    Stores a single observed fact about the farmer's current situation.
    Kept permanently during the pilot. Category is metadata for later analysis.
    """
    raw = _load_raw(farmer_id)
    raw.setdefault("profile",  dict(_EMPTY_PROFILE))
    raw.setdefault("snippets", [])

    raw["snippets"].append({
        "text":       text,
        "crop":       crop,
        "category":   category,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })

    # Cap at MAX_SNIPPETS — drop oldest when exceeded
    if len(raw["snippets"]) > MAX_SNIPPETS:
        raw["snippets"] = raw["snippets"][-MAX_SNIPPETS:]

    _save_raw(farmer_id, raw)


def extract_and_store_facts(farmer_id: str, query: str, response: str) -> None:
    """
    Runs a Gemini call to extract notable facts from a conversation turn and
    stores them in the farmer's memory.

    Runs as a FastAPI BackgroundTask — never blocks the voice response.
    Failures are logged and swallowed; the farmer is never affected.
    """
    prompt = f"""From this farmer conversation, extract specific observable facts about the farmer's current farming situation.
Only extract concrete facts the farmer stated — not questions they asked, not advisory recommendations.

Farmer said: "{query}"
Assistant said: "{response}"

Return a JSON array (empty [] if nothing to extract). Each item:
{{
  "text": "brief English fact, max 15 words",
  "crop": "crop name if applicable, else null",
  "category": "irrigation | pest | disease | fertilizer | harvest | crop_stage | weather | general"
}}

Good examples:
- {{"text": "Did not irrigate paddy for 3 days", "crop": "paddy", "category": "irrigation"}}
- {{"text": "Applied urea to groundnut today", "crop": "groundnut", "category": "fertilizer"}}
- {{"text": "Yellowing on paddy leaves noticed", "crop": "paddy", "category": "disease"}}
- {{"text": "Paddy at tillering stage", "crop": "paddy", "category": "crop_stage"}}

Do NOT extract advisory content — only facts the farmer stated about their own farm.
Return ONLY the JSON array."""

    try:
        api_key = os.environ.get("GEMINI_API_KEY")
        client  = genai.Client(api_key=api_key) if api_key else genai.Client(vertexai=True, project=GCP_PROJECT, location="us-central1")
        resp   = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.0,
                max_output_tokens=256,
            ),
        )
        facts = json.loads(resp.text)
        if not isinstance(facts, list):
            return
        for fact in facts:
            if isinstance(fact, dict) and fact.get("text"):
                add_snippet(
                    farmer_id,
                    text=fact["text"],
                    crop=fact.get("crop"),
                    category=fact.get("category", "general"),
                )
                log.info("Stored fact for %s: %s", farmer_id, fact["text"])
    except Exception as exc:
        log.warning("Fact extraction skipped for %s: %s", farmer_id, exc)


def format_for_prompt(context: dict) -> str:
    """
    Formats farmer context into a string for injection into the LLM system prompt.
    Shows the most recent 10 snippets so the prompt stays bounded.
    Returns empty string if there's nothing useful to inject.
    """
    profile  = context.get("profile", {})
    snippets = context.get("snippets", [])

    lines: list[str] = []

    if profile.get("name"):
        lines.append(f"Farmer name: {profile['name']}")
    crops = profile.get("crops_sown") or []
    if crops:
        lines.append(f"Crops currently sown: {', '.join(crops)}")
    if profile.get("farm_size_acres"):
        lines.append(f"Farm size: {profile['farm_size_acres']} acres")
    if profile.get("soil_type"):
        lines.append(f"Soil type: {profile['soil_type']}")

    if snippets:
        now = datetime.now(timezone.utc)
        lines.append("Observations from this farmer (most recent first):")
        for s in reversed(snippets[-10:]):   # last 10, most recent first
            try:
                created  = datetime.fromisoformat(s["created_at"])
                days_ago = (now - created).days
                age      = "today" if days_ago == 0 else (
                           "yesterday" if days_ago == 1 else f"{days_ago}d ago"
                )
                crop_tag = f" [{s['crop']}]" if s.get("crop") else ""
                lines.append(f"  • {age}{crop_tag}: {s['text']}")
            except (KeyError, ValueError):
                pass

    if not lines:
        return ""

    return (
        "\nFARMER CONTEXT — use this to personalise your response:\n"
        + "\n".join(lines)
        + "\n"
    )
