"""
AgriLens Voicebot — Farmer Memory

Per-farmer persistent context with two layers:
  1. Profile   — stable details from onboarding (crops sown, farm size, soil type)
  2. Snippets  — facts extracted from conversations, stored permanently for pilot

Pilot phase: no TTL. Every observation is kept for the full research period
so you have a complete record to analyse. Category is retained as metadata
for future analysis (irrigation patterns, pest events, etc.) and to make
switching to TTL later a one-line change.

Storage:  gs://{GCS_BUCKET}/farmers/{env}/{farmer_id}/context.json

`env` keeps research data clean: real farmers live under farmers/prod/,
team testers and local/eval runs under farmers/demo/. The per-request env
is decided in main.py (server environment + DEMO_PHONE_NUMBERS) and passed
into every function here; when omitted it defaults to the server's own env.
"""

import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Optional

from deidentify import deidentify_text
from metrics_log import APP_ENV

from google import genai
from google.cloud import storage
from google.genai import types

log = logging.getLogger("voicebot.farmer_memory")

GCS_BUCKET  = os.environ.get("GCS_BUCKET", "agrilens-all")
GCP_PROJECT = os.environ.get("GCP_PROJECT", "")

# Per-farmer in-memory cache: {farmer_id: {"data": dict, "ts": float}}
# 60-second TTL — short enough to see profile updates quickly, long enough to
# save a GCS read on every voice turn within the same conversation.
_CONTEXT_CACHE: dict[str, dict] = {}
CONTEXT_CACHE_TTL = 60  # seconds

# Pilot: keep all snippets up to this cap; oldest dropped when exceeded.
# 200 covers a full growing season of daily interactions with headroom.
MAX_SNIPPETS = 200

_EMPTY_PROFILE = {
    "name":             None,
    "village":          None,
    "taluk":            None,
    "district":         "Vellore",
    "language":         "ta",
    "farm_size_acres":  None,
    "soil_type":        None,
    "crops_sown":       [],
    "livestock":        [],
}


# ── Storage backend (swap these two for Firestore migration) ──────────────────

def _env(env: str | None) -> str:
    return env or APP_ENV


def _gcs_path(farmer_id: str, env: str | None = None) -> str:
    return f"farmers/{_env(env)}/{farmer_id}/context.json"


def _load_raw(farmer_id: str, env: str | None = None) -> dict:
    try:
        client = storage.Client()
        blob   = client.bucket(GCS_BUCKET).blob(_gcs_path(farmer_id, env))
        if not blob.exists():
            return {}
        return json.loads(blob.download_as_text())
    except Exception as exc:
        log.error("load_raw failed for %s: %s", farmer_id, exc)
        return {}


def _save_raw(farmer_id: str, data: dict, env: str | None = None) -> None:
    try:
        data["farmer_id"]  = farmer_id
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        client = storage.Client()
        client.bucket(GCS_BUCKET).blob(_gcs_path(farmer_id, env)).upload_from_string(
            json.dumps(data, ensure_ascii=False, indent=2),
            content_type="application/json",
        )
    except Exception as exc:
        log.error("_save_raw failed for %s: %s", farmer_id, exc)


# ── Public API ────────────────────────────────────────────────────────────────

def load_context(farmer_id: str, env: str | None = None) -> dict:
    """
    Returns the farmer's profile + all stored snippets.
    In-memory cache with 60s TTL — avoids a GCS read on every voice turn.
    Safe to call on first use — returns empty defaults if no context exists yet.
    """
    cache_key = f"{_env(env)}:{farmer_id}"
    now = time.monotonic()
    cached = _CONTEXT_CACHE.get(cache_key)
    if cached and (now - cached["ts"]) < CONTEXT_CACHE_TTL:
        return _copy_context(cached["data"])

    raw = _load_raw(farmer_id, env)
    result = {
        "profile":  raw.get("profile", dict(_EMPTY_PROFILE)),
        "snippets": raw.get("snippets", []),
    }
    _CONTEXT_CACHE[cache_key] = {"data": result, "ts": now}
    return _copy_context(result)


def _copy_context(ctx: dict) -> dict:
    """Shallow copy so callers can't mutate the cached object in place."""
    return {"profile": dict(ctx["profile"]), "snippets": list(ctx["snippets"])}


def invalidate_farmer_cache(farmer_id: str, env: str | None = None) -> None:
    """
    Evicts a farmer's context from the in-memory cache.
    Call this after any profile update so the next voice request
    fetches the latest data from GCS.
    """
    _CONTEXT_CACHE.pop(f"{_env(env)}:{farmer_id}", None)
    log.info("Context cache invalidated for farmer %s", farmer_id)


def upsert_profile(farmer_id: str, env: str | None = None, **updates) -> None:
    """
    Merge profile field updates for this farmer.
    Called from the app backend when onboarding data changes.
    Example:  upsert_profile("f123", crops_sown=["paddy", "groundnut"], soil_type="clay")
    """
    raw = _load_raw(farmer_id, env)
    raw.setdefault("profile",  dict(_EMPTY_PROFILE))
    raw.setdefault("snippets", [])
    raw["profile"].update({k: v for k, v in updates.items() if v is not None})
    _save_raw(farmer_id, raw, env)


def store_audio(farmer_id: str, wav_bytes: bytes, session_id: str,
                env: str | None = None) -> None:
    """
    Store a de-identified WAV file in GCS.

    Path: gs://{GCS_BUCKET}/farmers/{env}/{farmer_id}/audio/YYYY-MM-DD/{session_id}_{HHMMSS}_{rand}.wav

    The name must be unique PER TURN — naming the file after the session alone
    made every turn overwrite the previous one, leaving a single audio file
    per conversation.

    Runs in a background task; failures are logged and swallowed.
    Only call this with output from audio_deidentify.deidentify_audio() —
    never store raw audio.
    """
    if not wav_bytes:
        log.warning("store_audio called with empty bytes for %s — skipping", farmer_id)
        return
    try:
        now       = datetime.now(timezone.utc)
        date_str  = now.strftime("%Y-%m-%d")
        turn_tag  = f"{now.strftime('%H%M%S')}_{uuid.uuid4().hex[:6]}"
        blob_path = (f"farmers/{_env(env)}/{farmer_id}/audio/"
                     f"{date_str}/{session_id}_{turn_tag}.wav")

        client = storage.Client()
        bucket = client.bucket(GCS_BUCKET)
        bucket.blob(blob_path).upload_from_string(wav_bytes, content_type="audio/wav")

        size_kb = len(wav_bytes) / 1024
        log.info("Stored de-identified audio for %s at %s (%.1f KB)", farmer_id, blob_path, size_kb)
    except Exception as exc:
        log.error("store_audio failed for %s: %s", farmer_id, exc)


def store_transcript(farmer_id: str, query: str, response: str,
                     env: str | None = None) -> None:
    """
    De-identify a conversation turn and append it to the farmer's transcript log.

    Storage path: gs://{GCS_BUCKET}/farmers/{env}/{farmer_id}/transcripts/YYYY-MM-DD.jsonl

    Each line is a JSON object:
      {ts, query_deidentified, response_deidentified, fully_deidentified}

    Runs in a background task; failures are logged and swallowed.
    """
    try:
        query_clean,    q_ok = deidentify_text(query)
        response_clean, r_ok = deidentify_text(response)

        record = {
            "ts":                   datetime.now(timezone.utc).isoformat(),
            "query_deidentified":   query_clean,
            "response_deidentified": response_clean,
            "fully_deidentified":   q_ok and r_ok,
        }
        line = json.dumps(record, ensure_ascii=False)

        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        blob_path = f"farmers/{_env(env)}/{farmer_id}/transcripts/{date_str}.jsonl"

        client = storage.Client()
        bucket = client.bucket(GCS_BUCKET)
        blob   = bucket.blob(blob_path)

        # Append by downloading existing content, appending, re-uploading.
        # For the pilot scale this is fine; swap to GCS compose or Firestore at scale.
        existing = ""
        if blob.exists():
            existing = blob.download_as_text()

        blob.upload_from_string(
            existing + line + "\n",
            content_type="application/x-ndjson",
        )
        log.info(
            "Transcript stored for %s (fully_deidentified=%s)", farmer_id, q_ok and r_ok
        )
    except Exception as exc:
        log.error("store_transcript failed for %s: %s", farmer_id, exc)


def add_snippet(
    farmer_id: str,
    text: str,
    crop: Optional[str] = None,
    category: str = "general",
    env: str | None = None,
) -> None:
    """
    Stores a single observed fact about the farmer's current situation.
    Kept permanently during the pilot. Category is metadata for later analysis.
    """
    raw = _load_raw(farmer_id, env)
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

    _save_raw(farmer_id, raw, env)


def extract_and_store_facts(farmer_id: str, query: str, response: str,
                            env: str | None = None) -> None:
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
                max_output_tokens=512,
                # Without this, Gemini 2.5's hidden "thinking" tokens consume
                # the output budget and the JSON comes back empty —
                # json.loads then fails and no facts are ever stored.
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
        if not resp.text:
            log.warning("Fact extraction returned empty response for %s", farmer_id)
            return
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
                    env=env,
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
    location_parts = [x for x in [profile.get("village"), profile.get("taluk"), "Vellore district"] if x]
    if location_parts:
        lines.append(f"Location: {', '.join(location_parts)}, Tamil Nadu")
    crops = profile.get("crops_sown") or []
    if crops:
        lines.append(f"Crops currently sown: {', '.join(crops)}")
    livestock = profile.get("livestock") or []
    if livestock:
        lines.append(f"Livestock reared: {', '.join(livestock)}")
    if profile.get("farm_size_acres"):
        lines.append(f"Farm size: {profile['farm_size_acres']} acres")
    soil = profile.get("soil_type")
    if soil:
        # Stored as a list (multi-select) or a legacy single string
        lines.append(f"Soil type: {', '.join(soil) if isinstance(soil, list) else soil}")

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

    # Prompt to collect missing profile fields during early interactions only
    # (avoid repeating the ask on every turn once the farmer has chatted a few times).
    if len(snippets) < 3:
        missing: list[str] = []
        if not profile.get("name"):
            missing.append("the farmer's name")
        if not profile.get("crops_sown"):
            missing.append("which crops they currently grow")
        if not profile.get("farm_size_acres"):
            missing.append("their farm size in acres")
        if missing:
            lines.append(
                "\nPROFILE INCOMPLETE — if not already asked this session, naturally ask for: "
                + ", ".join(missing)
                + ". Weave it into the conversation; don't just list questions."
            )

    if not lines:
        return ""

    return (
        "\nFARMER CONTEXT — use this to personalise your response:\n"
        + "\n".join(lines)
        + "\n"
    )
