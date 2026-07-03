"""
AgriLens Voicebot — Data Sources
Provides filtered, cached access to all data the LLM may cite.

Sources:
  - advisory    : GCS processed/vellore/latest.json  (Gemini-parsed bulletin)
  - prediction  : stub — wire up model API when ready
  - climate     : stub — wire up IMD API when ready
"""

import json
import logging
import os
import time

from google.cloud import storage

log = logging.getLogger("voicebot.data_sources")

GCS_BUCKET          = os.environ.get("GCS_BUCKET", "agrilens-all")
LATEST_ADVISORY_BLOB = "processed/vellore/latest.json"
ADVISORY_CACHE_TTL  = 300  # seconds — re-fetch at most every 5 min

# ── Crop synonym map — normalises what Gemini passes to what the advisory uses ─
# Keys are any variant a farmer or Gemini might use; values are canonical search terms.
# All lowercase. A query term expands to its whole synonym group before matching.
_CROP_SYNONYMS: dict[str, list[str]] = {
    # Rice / Paddy
    "rice":      ["rice", "paddy", "நெல்", "நில்", "nel", "nellu", "அரிசி"],
    "paddy":     ["rice", "paddy", "நெல்", "நில்", "nel", "nellu", "அரிசி"],
    "நெல்":      ["rice", "paddy", "நெல்", "நில்", "nel", "nellu", "அரிசி"],
    "நில்":      ["rice", "paddy", "நெல்", "நில்", "nel", "nellu", "அரிசி"],
    "nel":       ["rice", "paddy", "நெல்", "நில்", "nel", "nellu", "அரிசி"],
    "nellu":     ["rice", "paddy", "நெல்", "நில்", "nel", "nellu", "அரிசி"],
    # Groundnut
    "groundnut": ["groundnut", "peanut", "கடலை", "வேர்க்கடலை", "verkadalai"],
    "peanut":    ["groundnut", "peanut", "கடலை", "வேர்க்கடலை", "verkadalai"],
    "கடலை":     ["groundnut", "peanut", "கடலை", "வேர்க்கடலை", "verkadalai"],
    # Banana
    "banana":    ["banana", "plantain", "வாழை", "vazhai"],
    "வாழை":     ["banana", "plantain", "வாழை", "vazhai"],
    # Sugarcane
    "sugarcane": ["sugarcane", "கரும்பு", "karumbu"],
    "கரும்பு":  ["sugarcane", "கரும்பு", "karumbu"],
    # Maize / Corn
    "maize":     ["maize", "corn", "சோளம்", "cholam"],
    "corn":      ["maize", "corn", "சோளம்", "cholam"],
    "சோளம்":    ["maize", "corn", "சோளம்", "cholam"],
    # Cotton
    "cotton":    ["cotton", "பருத்தி", "parutti"],
    "பருத்தி":  ["cotton", "பருத்தி", "parutti"],
    # Tomato
    "tomato":    ["tomato", "தக்காளி", "thakkali"],
    "தக்காளி":  ["tomato", "தக்காளி", "thakkali"],
    # Onion
    "onion":     ["onion", "வெங்காயம்", "vengayam"],
    "வெங்காயம்": ["onion", "வெங்காயம்", "vengayam"],
    # Black gram / Urad
    "blackgram": ["blackgram", "black gram", "உளுந்து", "ulundu"],
    "ulundu":    ["blackgram", "black gram", "உளுந்து", "ulundu"],
    "உளுந்து":  ["blackgram", "black gram", "உளுந்து", "ulundu"],
    # Green gram / Moong
    "greengram": ["greengram", "green gram", "moong", "பாசிப்பயறு"],
    "moong":     ["greengram", "green gram", "moong", "பாசிப்பயறு"],
    # Cowpea
    "cowpea":    ["cowpea", "தட்டைப்பயறு", "karamani"],
    "karamani":  ["cowpea", "தட்டைப்பயறு", "karamani"],
}


def _expand_crop_terms(crop_name: str) -> list[str]:
    """Returns all synonyms for a crop name to use in matching."""
    key = crop_name.lower().strip()
    if key in _CROP_SYNONYMS:
        return _CROP_SYNONYMS[key]
    # Partial match — either name contains the other (e.g. "paddy crop" ↔ "paddy")
    for k, variants in _CROP_SYNONYMS.items():
        if key in k or k in key:
            return variants
    return [key]  # no synonym found, use as-is


# ── Module-level advisory cache (single Cloud Run instance) ──────────────────
_advisory_cache: dict = {}
_advisory_cache_ts: float = 0.0


# ── Internal: GCS fetch with cache ───────────────────────────────────────────

def _fetch_advisory_raw() -> dict:
    """Fetches advisory JSON from GCS, with 5-minute in-memory cache."""
    global _advisory_cache, _advisory_cache_ts
    now = time.monotonic()
    if _advisory_cache and (now - _advisory_cache_ts) < ADVISORY_CACHE_TTL:
        return _advisory_cache
    try:
        client = storage.Client()
        blob   = client.bucket(GCS_BUCKET).blob(LATEST_ADVISORY_BLOB)
        if not blob.exists():
            log.warning("No advisory at gs://%s/%s", GCS_BUCKET, LATEST_ADVISORY_BLOB)
            return {}
        data = json.loads(blob.download_as_text())
        _advisory_cache    = data
        _advisory_cache_ts = now
        log.info("Advisory loaded: %s  (%d crop, %d livestock advisories)",
                 data.get("bulletin_date"),
                 len(data.get("crop_advisories", [])),
                 len(data.get("livestock_advisories", [])))
        return data
    except Exception as e:
        log.error("Failed to fetch advisory: %s", e)
        return {}


# ── Public tool functions (called by Gemini via function calling) ─────────────

def get_crop_advisory(crop_name: str) -> dict:
    """
    Returns advisory rows for a specific crop, or all crops if crop_name is empty.
    Result shape is safe to JSON-dump and pass back to Gemini.
    """
    advisory = _fetch_advisory_raw()
    if not advisory:
        return {"error": "Advisory not available. Please try again later."}

    all_rows = advisory.get("crop_advisories", [])
    meta = {
        "bulletin_date":   advisory.get("bulletin_date"),
        "forecast_period": advisory.get("forecast_period"),
        "district":        advisory.get("district", "Vellore"),
    }

    if not crop_name:
        return {**meta, "crop_advisories": all_rows}

    # Expand synonyms, then match against English or Tamil crop name
    search_terms = _expand_crop_terms(crop_name)
    matched = [
        r for r in all_rows
        if any(
            term in r.get("crop", "").lower() or term in r.get("crop_ta", "").lower()
            for term in search_terms
        )
    ]

    if not matched:
        available = sorted({r["crop"] for r in all_rows})
        return {
            **meta,
            "message": f"No advisory found for '{crop_name}' in today's bulletin.",
            "available_crops": available,
        }

    return {**meta, "crop_advisories": matched}


def get_livestock_advisory(animal_type: str) -> dict:
    """
    Returns advisory rows for a livestock type, or all livestock if animal_type is 'all'.
    """
    advisory = _fetch_advisory_raw()
    if not advisory:
        return {"error": "Advisory not available. Please try again later."}

    all_rows = advisory.get("livestock_advisories", [])
    meta = {
        "bulletin_date":   advisory.get("bulletin_date"),
        "forecast_period": advisory.get("forecast_period"),
        "district":        advisory.get("district", "Vellore"),
    }

    if not animal_type or animal_type.lower() == "all":
        return {**meta, "livestock_advisories": all_rows}

    at = animal_type.lower()
    matched = [
        r for r in all_rows
        if at in r.get("animal", "").lower() or at in r.get("animal_ta", "").lower()
    ]

    if not matched:
        available = sorted({r["animal"] for r in all_rows})
        return {
            **meta,
            "message": f"No advisory found for '{animal_type}' in today's bulletin.",
            "available_animals": available,
        }

    return {**meta, "livestock_advisories": matched}


def get_weather_forecast() -> dict:
    """Returns the forecast period and district from the latest bulletin."""
    advisory = _fetch_advisory_raw()
    if not advisory:
        return {"error": "Weather forecast not available. Please try again later."}
    return {
        "district":        advisory.get("district", "Vellore"),
        "bulletin_date":   advisory.get("bulletin_date"),
        "forecast_period": advisory.get("forecast_period"),
        # IMD climate API integration goes here
    }


def get_crop_prediction(crop_name: str) -> dict:
    """
    STUB — yield / disease-risk prediction for a crop.
    Replace with actual model endpoint call when the prediction service is ready.
    """
    log.info("Prediction stub called for crop: %s", crop_name)
    return {
        "status":  "not_available",
        "message": "Crop prediction model is not yet connected.",
        "crop":    crop_name,
    }
