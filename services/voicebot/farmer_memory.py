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
is decided in main.py (server environment + DEMO_USERNAMES) and passed
into every function here; when omitted it defaults to the server's own env.
"""

import json
import logging
import os
import time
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

# Recent-turns continuity layer: the in-process SessionStore (session.py) is
# wiped on every Cloud Run cold start (routine now that min-instances=0) and
# on every app restart (the client mints a fresh session_id). Persisting the
# last few de-identified turns here lets main.py re-seed a session's history
# instead of the farmer losing conversational context mid-topic. 12 = 6
# complete turns, matching session.py's own MAX_HISTORY_TURNS cap.
MAX_RECENT_TURNS = 12

_EMPTY_PROFILE = {
    "taluk":            None,
    "district":         "Vellore",
    "language":         "ta",
    "farm_size_acres":  None,
    "soil_type":        None,
    "crops_sown":       [],
    "livestock":        [],
}
# name/village are deliberately NOT part of this schema (2026-08): the
# farmer's name lives in Firestore only and is never sent to or stored by
# this backend (personalization-by-name was dropped entirely — see
# format_for_prompt below); village was dropped in favour of the coarser,
# non-identifying district field. See CONTEXT.md bug #16.


# ── Storage backend (swap these two for Firestore migration) ──────────────────

def _env(env: str | None) -> str:
    return env or APP_ENV


def _gcs_path(farmer_id: str, env: str | None = None) -> str:
    return f"farmers/{_env(env)}/{farmer_id}/context.json"


def _hour_iso() -> str:
    """Current UTC time truncated to the hour (minutes/seconds zeroed).

    Every timestamp persisted for a farmer (profile updated_at, snippet
    created_at, recent_turns ts, transcript ts) uses this — coarse enough to
    avoid recording a farmer's precise minute-by-minute activity pattern,
    while still keeping enough resolution for day-level snippet aging and
    the recent_turns continuity check (see main._seed_session_from_recent_turns,
    which treats "same hour or the immediately preceding hour" as resumable).
    """
    return datetime.now(timezone.utc).replace(
        minute=0, second=0, microsecond=0
    ).isoformat()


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
        data["updated_at"] = _hour_iso()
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
        "profile":      raw.get("profile", dict(_EMPTY_PROFILE)),
        "snippets":     raw.get("snippets", []),
        "recent_turns": raw.get("recent_turns", []),
    }
    _CONTEXT_CACHE[cache_key] = {"data": result, "ts": now}
    return _copy_context(result)


def _copy_context(ctx: dict) -> dict:
    """Shallow copy so callers can't mutate the cached object in place."""
    return {
        "profile":      dict(ctx["profile"]),
        "snippets":     list(ctx["snippets"]),
        "recent_turns": list(ctx.get("recent_turns", [])),
    }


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


def store_transcript(farmer_id: str, query: str, response: str,
                     env: str | None = None) -> None:
    """
    De-identify a conversation turn and append it to the farmer's transcript log.
    This is the ONLY durable record of a conversation turn — audio (raw or
    de-identified) is never written anywhere; it exists only transiently in
    memory during STT and is discarded immediately after.

    Storage path: gs://{GCS_BUCKET}/farmers/{env}/{farmer_id}/transcripts/YYYY-MM-DD.jsonl

    Each line is a JSON object: {ts, query_deidentified, response_deidentified}

    If de-identification is incomplete for either side of the turn (Gemini
    unavailable/quota/empty response — see deidentify.py's regex-only
    fallback), the turn is discarded entirely: nothing is written to the
    transcript log or to recent_turns. The consent form promises only
    de-identified text is ever kept, so a partially-redacted turn (e.g. phone
    numbers stripped but names/locations still present) must never be
    persisted "as a best effort" — that would be storing what we told
    farmers we wouldn't.

    Also updates the farmer's rolling recent_turns (same de-identified text) —
    see _append_recent_turns — so session continuity survives a cold start
    without ever persisting raw conversation text.

    Runs in a background task; failures are logged and swallowed.
    """
    try:
        query_clean,    q_ok = deidentify_text(query)
        response_clean, r_ok = deidentify_text(response)
    except Exception as exc:
        log.error("deidentify_text failed for %s: %s", farmer_id, exc)
        return

    if not (q_ok and r_ok):
        log.warning(
            "De-identification incomplete for %s — turn discarded, nothing stored",
            farmer_id,
        )
        return

    try:
        record = {
            "ts":                    _hour_iso(),
            "query_deidentified":    query_clean,
            "response_deidentified": response_clean,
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
        log.info("Transcript stored for %s", farmer_id)
    except Exception as exc:
        log.error("store_transcript failed for %s: %s", farmer_id, exc)

    # Best-effort, independent of the transcript-log write above — a failure
    # here must never block or be masked by the transcript log succeeding.
    try:
        _append_recent_turns(farmer_id, query_clean, response_clean, env)
    except Exception as exc:
        log.error("_append_recent_turns failed for %s: %s", farmer_id, exc)


def _append_recent_turns(farmer_id: str, query_clean: str, response_clean: str,
                         env: str | None = None) -> None:
    """
    Persists the last few DE-IDENTIFIED turns to the farmer's context.json so
    conversation continuity survives a Cloud Run cold start or app restart —
    the in-process SessionStore (session.py) is wiped by either. Only ever
    stores the same de-identified text already written to the transcript
    log — never raw conversation text — consistent with the consent form's
    "conversation text, after names/numbers are removed" wording.

    Read back via load_context()["recent_turns"]; main.py seeds a fresh
    Session's history from it (subject to the same idle TTL as session.py)
    when the in-memory store has nothing for that session_id.
    """
    raw = _load_raw(farmer_id, env)
    turns = raw.setdefault("recent_turns", [])
    ts = _hour_iso()
    turns.append({"role": "user",  "text": query_clean,    "ts": ts})
    turns.append({"role": "model", "text": response_clean, "ts": ts})
    raw["recent_turns"] = turns[-MAX_RECENT_TURNS:]
    _save_raw(farmer_id, raw, env)
    # Deliberately NOT invalidating the 60s context cache here (unlike a
    # profile edit): session.history already carries continuity for a live,
    # in-memory session, so recent_turns is only ever consulted after a cold
    # start — at which point the cache is empty anyway. Force-invalidating on
    # every turn would defeat the cache during an active back-and-forth chat.


def add_snippet(
    farmer_id: str,
    text: str,
    crop: Optional[str] = None,
    category: str = "general",
    env: str | None = None,
) -> bool:
    """
    Stores a single observed fact about the farmer's current situation.
    Kept permanently during the pilot. Category is metadata for later analysis.

    Mechanical exact-duplicate backstop: extract_and_store_facts() already
    asks the LLM not to re-extract a fact it's already told about, but that's
    a judgment call, not a guarantee — this catches identical restatements
    the LLM's own dedup missed. Returns False (skipped) or True (stored).
    """
    raw = _load_raw(farmer_id, env)
    raw.setdefault("profile",  dict(_EMPTY_PROFILE))
    raw.setdefault("snippets", [])

    normalized = " ".join(text.strip().lower().split())
    if any(" ".join(s.get("text", "").strip().lower().split()) == normalized
           for s in raw["snippets"]):
        log.info("Skipped duplicate snippet for %s: %s", farmer_id, text)
        return False

    raw["snippets"].append({
        "text":       text,
        "crop":       crop,
        "category":   category,
        "created_at": _hour_iso(),
    })

    # Cap at MAX_SNIPPETS — drop oldest when exceeded
    if len(raw["snippets"]) > MAX_SNIPPETS:
        raw["snippets"] = raw["snippets"][-MAX_SNIPPETS:]

    _save_raw(farmer_id, raw, env)
    return True


def extract_and_store_facts(farmer_id: str, query: str, response: str,
                            env: str | None = None) -> None:
    """
    Runs a Gemini call to extract notable facts from a conversation turn and
    stores them in the farmer's memory.

    The existing snippet list is included in the prompt so the model can
    skip re-extracting something it already told us — the previous version
    of this function had no such guard and would happily add a fresh, near-
    identical snippet every time a farmer mentioned the same ongoing fact
    (e.g. "still no rain") across several turns. add_snippet() also applies
    a mechanical exact-duplicate check as a backstop.

    query/response here are the RAW turn text (unlike store_transcript,
    which only ever persists de-identified text) — this function must never
    let identity details leak into a stored fact. The prompt instructs the
    model not to extract them, and as a backstop each extracted fact's text
    is independently run through deidentify_text() before storage; if that
    fails, the fact is discarded rather than stored partially-redacted —
    same rule store_transcript follows for the transcript log.

    Runs as a FastAPI BackgroundTask — never blocks the voice response.
    Failures are logged and swallowed; the farmer is never affected.
    """
    existing = load_context(farmer_id, env).get("snippets", [])[-15:]
    existing_block = "\n".join(f"- {s['text']}" for s in existing) or "(none yet)"

    prompt = f"""From this farmer conversation, extract specific observable facts about the farmer's current farming situation.
Only extract concrete facts the farmer stated — not questions they asked, not advisory recommendations.

Do NOT extract personal identifying details, even if the farmer mentioned them —
no names, exact village/street/landmark names, or phone/ID numbers. Only
farming-relevant facts: crops, soil, irrigation, pests, disease, fertilizer,
harvest, livestock, weather impact. The general district name "Vellore" is
fine to keep if it comes up, but nothing more specific than that.

ALREADY KNOWN FACTS about this farmer — do NOT extract anything that restates,
paraphrases, or is a trivial variation of any of these:
{existing_block}

Farmer said: "{query}"
Assistant said: "{response}"

Return a JSON array (empty [] if nothing NEW to extract). Each item:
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
Do NOT extract names, addresses, or any other personal identifying detail.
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
            if not (isinstance(fact, dict) and fact.get("text")):
                continue
            # Backstop behind the prompt instruction above: independently
            # de-identify the fact text itself before it's ever written to
            # GCS. If de-identification is incomplete, discard the fact —
            # never store it partially-redacted (same rule store_transcript
            # follows).
            text_clean, ok = deidentify_text(fact["text"])
            if not ok:
                log.warning(
                    "Fact de-identification incomplete for %s — fact discarded", farmer_id
                )
                continue
            add_snippet(
                farmer_id,
                text=text_clean,
                crop=fact.get("crop"),
                category=fact.get("category", "general"),
                env=env,
            )
            log.info("Stored fact for %s: %s", farmer_id, text_clean)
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

    # No farmer name here by design (2026-08) — personalizing replies with
    # the farmer's name meant that name inevitably showed up in the model's
    # OWN generated text, which then had to be caught by de-identification
    # before storage. That redaction isn't 100% reliable for short/unusual
    # names (a real leak was found and fixed — CONTEXT.md bug #15) — the
    # simplest durable fix is to never give the model the name at all, so
    # there's nothing for it to leak. Replies are warm but generic instead
    # of name-personalized. Same logic applies to village, below.
    location_parts = [x for x in [profile.get("taluk"), "Vellore district"] if x]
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
