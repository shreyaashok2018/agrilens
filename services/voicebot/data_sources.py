"""
AgriLens Voicebot — Data Sources
Provides filtered, cached access to all data the LLM may cite.

Sources:
  - advisory      : GCS processed/vellore/latest.json  (Gemini-parsed bulletin)
  - weather       : Open-Meteo API (free, no key, Vellore lat/lon, 10-min cache)
  - generic_advice: data/generic_advice.json bundled in Docker image
                    — TNAU/ICAR verified data, never hallucinated from LLM
  - prediction    : stub — wire up model API when ready

Anti-hallucination design: when the live bulletin has no match for a crop/topic,
we return verified TNAU/ICAR data from generic_advice.json — not LLM knowledge.
"""

import json
import logging
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from google.cloud import storage

log = logging.getLogger("voicebot.data_sources")

GCS_BUCKET           = os.environ.get("GCS_BUCKET", "agrilens-all")
LATEST_ADVISORY_BLOB = "processed/vellore/latest.json"
ADVISORY_CACHE_TTL   = 300   # 5 min
WEATHER_CACHE_TTL    = 600   # 10 min
WEATHER_FAIL_TTL     = 60    # retry sooner after a failed fetch, but don't
                             # pay the 5s timeout on every single voice turn

# Official Agmarknet mandi prices via data.gov.in (Ministry of Agriculture).
# Key from https://data.gov.in — free registration. Never hardcode it here.
DATA_GOV_API_KEY  = os.environ.get("DATA_GOV_API_KEY", "")
MANDI_RESOURCE    = "9ef84268-d588-465a-a308-a864a43d0070"
MARKET_CACHE_TTL  = 1800   # 30 min — mandi data updates once daily

# Vellore coordinates
VELLORE_LAT = 12.9165
VELLORE_LON = 79.1325

# WMO weather code → plain description
_WMO_DESCRIPTIONS: dict[int, str] = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Foggy", 48: "Icy fog",
    51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
    61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    80: "Slight rain showers", 81: "Moderate rain showers", 82: "Heavy rain showers",
    95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Heavy thunderstorm with hail",
}

# ── Crop synonym map — normalises what Gemini passes to what the advisory uses ─
_CROP_SYNONYMS: dict[str, list[str]] = {
    "rice":      ["rice", "paddy", "நெல்", "நில்", "nel", "nellu", "அரிசி"],
    "paddy":     ["rice", "paddy", "நெல்", "நில்", "nel", "nellu", "அரிசி"],
    "நெல்":      ["rice", "paddy", "நெல்", "நில்", "nel", "nellu", "அரிசி"],
    "நில்":      ["rice", "paddy", "நெல்", "நில்", "nel", "nellu", "அரிசி"],
    "nel":       ["rice", "paddy", "நெல்", "நில்", "nel", "nellu", "அரிசி"],
    "nellu":     ["rice", "paddy", "நெல்", "நில்", "nel", "nellu", "அரிசி"],
    "groundnut": ["groundnut", "peanut", "கடலை", "வேர்க்கடலை", "verkadalai"],
    "peanut":    ["groundnut", "peanut", "கடலை", "வேர்க்கடலை", "verkadalai"],
    "கடலை":     ["groundnut", "peanut", "கடலை", "வேர்க்கடலை", "verkadalai"],
    "banana":    ["banana", "plantain", "வாழை", "vazhai"],
    "வாழை":     ["banana", "plantain", "வாழை", "vazhai"],
    "sugarcane": ["sugarcane", "கரும்பு", "karumbu"],
    "கரும்பு":  ["sugarcane", "கரும்பு", "karumbu"],
    "maize":     ["maize", "corn", "மக்காச்சோளம்", "makkacholam"],
    "corn":      ["maize", "corn", "மக்காச்சோளம்", "makkacholam"],
    "மக்காச்சோளம்": ["maize", "corn", "மக்காச்சோளம்", "makkacholam"],
    "cotton":    ["cotton", "பருத்தி", "parutti"],
    "பருத்தி":  ["cotton", "பருத்தி", "parutti"],
    "tomato":    ["tomato", "தக்காளி", "thakkali"],
    "தக்காளி":  ["tomato", "தக்காளி", "thakkali"],
    "onion":     ["onion", "வெங்காயம்", "vengayam"],
    "வெங்காயம்": ["onion", "வெங்காயம்", "vengayam"],
    "blackgram": ["blackgram", "black gram", "உளுந்து", "ulundu"],
    "ulundu":    ["blackgram", "black gram", "உளுந்து", "ulundu"],
    "உளுந்து":  ["blackgram", "black gram", "உளுந்து", "ulundu"],
    "greengram": ["greengram", "green gram", "moong", "பாசிப்பயறு"],
    "moong":     ["greengram", "green gram", "moong", "பாசிப்பயறு"],
    "cowpea":    ["cowpea", "தட்டைப்பயறு", "karamani"],
    "karamani":  ["cowpea", "தட்டைப்பயறு", "karamani"],
    "finger millet": ["finger millet", "ragi", "கேழ்வரகு", "kelvaragu"],
    "ragi":      ["finger millet", "ragi", "கேழ்வரகு", "kelvaragu"],
    "கேழ்வரகு": ["finger millet", "ragi", "கேழ்வரகு", "kelvaragu"],
    # NOTE: in Tamil Nadu usage சோளம் = sorghum/cholam (maize is மக்காச்சோளம்)
    "sorghum":   ["sorghum", "jowar", "சோளம்", "cholam"],
    "சோளம்":    ["sorghum", "jowar", "சோளம்", "cholam"],
    "pearl millet": ["pearl millet", "bajra", "கம்பு", "kambu"],
    "bajra":     ["pearl millet", "bajra", "கம்பு", "kambu"],
    "கம்பு":    ["pearl millet", "bajra", "கம்பு", "kambu"],
}

# Topic aliases for get_general_advice
_TOPIC_ALIASES: dict[str, str] = {
    # Weather / climate
    "weather": "weather_adaptation", "climate": "weather_adaptation",
    "rain": "weather_adaptation", "drought": "weather_adaptation",
    "flood": "weather_adaptation", "cyclone": "weather_adaptation",
    "heat": "weather_adaptation",
    # Soil
    "soil": "soil_health", "fertilizer": "soil_health",
    "compost": "soil_health", "organic": "soil_health",
    "zinc": "soil_health",
    # Irrigation
    "irrigation": "irrigation", "drip": "irrigation",
    "water": "irrigation", "sprinkler": "irrigation",
    # Pest
    "pest": "pest_scouting", "insect": "pest_scouting",
    "disease": "pest_scouting", "scouting": "pest_scouting",
    "ipm": "pest_scouting",
    # Post harvest
    "storage": "post_harvest", "harvest": "post_harvest",
    "post harvest": "post_harvest", "grading": "post_harvest",
    "market": "market_prices", "price": "market_prices",
    "msp": "market_prices", "sell": "market_prices",
    # Livestock
    "cattle": "cattle", "cow": "cattle", "dairy": "cattle",
    "buffalo": "buffalo",
    "goat": "goat", "ஆடு": "goat",
    "sheep": "sheep",
    "poultry": "poultry", "chicken": "poultry", "hen": "poultry",
    "கோழி": "poultry",
}


def _expand_crop_terms(crop_name: str) -> list[str]:
    key = crop_name.lower().strip()
    if key in _CROP_SYNONYMS:
        return _CROP_SYNONYMS[key]
    for k, variants in _CROP_SYNONYMS.items():
        if key in k or k in key:
            return variants
    return [key]


# ── Module-level caches ───────────────────────────────────────────────────────

_advisory_cache:    dict  = {}
_advisory_cache_ts: float = 0.0

_weather_cache:    dict  = {}
_weather_cache_ts: float = 0.0

# Loaded once at startup from the bundled JSON file
_generic_advice: dict = {}


def _load_generic_advice() -> dict:
    """Load TNAU/ICAR advice JSON bundled with the container."""
    global _generic_advice
    if _generic_advice:
        return _generic_advice
    candidates = [
        Path(__file__).parent / "data" / "generic_advice.json",
        Path("/app/data/generic_advice.json"),
    ]
    for path in candidates:
        if path.exists():
            try:
                _generic_advice = json.loads(path.read_text())
                log.info("Loaded generic_advice.json from %s", path)
                return _generic_advice
            except Exception as exc:
                log.error("Failed to parse generic_advice.json: %s", exc)
    log.warning("generic_advice.json not found; fallback data unavailable")
    return {}


# Load at import time so it's available immediately on startup
_load_generic_advice()


# ── GCS advisory ──────────────────────────────────────────────────────────────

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
        log.info(
            "Advisory loaded: %s  (%d crop, %d livestock advisories)",
            data.get("bulletin_date"),
            len(data.get("crop_advisories", [])),
            len(data.get("livestock_advisories", [])),
        )
        return data
    except Exception as e:
        log.error("Failed to fetch advisory: %s", e)
        return {}


# ── Weather (Open-Meteo) ──────────────────────────────────────────────────────

def _fetch_weather_from_api() -> dict:
    """Fetch real weather from Open-Meteo (free, no key). 10-min cache."""
    global _weather_cache, _weather_cache_ts
    now = time.monotonic()
    if _weather_cache and (now - _weather_cache_ts) < WEATHER_CACHE_TTL:
        return _weather_cache

    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={VELLORE_LAT}&longitude={VELLORE_LON}"
        f"&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code"
        f"&daily=weather_code,temperature_2m_max,temperature_2m_min,"
        f"precipitation_sum,wind_speed_10m_max"
        f"&timezone=Asia%2FKolkata&forecast_days=5"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "AgriLens/1.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = json.loads(resp.read())

        current  = raw.get("current", {})
        daily    = raw.get("daily", {})
        units_c  = raw.get("current_units", {})
        units_d  = raw.get("daily_units", {})
        dates    = daily.get("time", [])

        def wmo(code) -> str:
            return _WMO_DESCRIPTIONS.get(int(code) if code is not None else -1, "Unknown")

        days = []
        for i, date in enumerate(dates):
            days.append({
                "date":            date,
                "condition":       wmo(daily.get("weather_code", [None]*10)[i]),
                "temp_max_c":      daily.get("temperature_2m_max", [None]*10)[i],
                "temp_min_c":      daily.get("temperature_2m_min", [None]*10)[i],
                "rainfall_mm":     daily.get("precipitation_sum", [None]*10)[i],
                "wind_max_kmh":    daily.get("wind_speed_10m_max", [None]*10)[i],
            })

        result = {
            "source":          "Open-Meteo (openmeteo.com)",
            "district":        "Vellore",
            "current": {
                "temperature_c":    current.get("temperature_2m"),
                "humidity_pct":     current.get("relative_humidity_2m"),
                "wind_kmh":         current.get("wind_speed_10m"),
                "condition":        wmo(current.get("weather_code")),
            },
            "5_day_forecast":  days,
            "farming_notes": _farming_weather_notes(current, days),
        }
        _weather_cache    = result
        _weather_cache_ts = now
        log.info("Weather fetched from Open-Meteo: %s", result["current"])
        return result

    except Exception as exc:
        log.error("Open-Meteo fetch failed: %s", exc)
        # Fallback: try to get period from bulletin
        advisory = _fetch_advisory_raw()
        fallback = {
            "source":          "bulletin_only",
            "district":        advisory.get("district", "Vellore"),
            "bulletin_date":   advisory.get("bulletin_date"),
            "forecast_period": advisory.get("forecast_period"),
            "note":            "Live weather unavailable — showing bulletin period only",
        }
        # Negative-cache the failure: back-date the timestamp so the cache
        # expires after WEATHER_FAIL_TTL instead of the full WEATHER_CACHE_TTL.
        _weather_cache    = fallback
        _weather_cache_ts = now - (WEATHER_CACHE_TTL - WEATHER_FAIL_TTL)
        return fallback


def _farming_weather_notes(current: dict, forecast: list) -> list[str]:
    """Generate concise farming implications from weather data."""
    notes = []
    temp = current.get("temperature_2m")
    humidity = current.get("relative_humidity_2m")
    wcode = current.get("weather_code", 0)

    if temp is not None:
        if temp >= 38:
            notes.append("Extreme heat (≥38°C): irrigate in evening, avoid midday spray, protect livestock from heat stress")
        elif temp >= 35:
            notes.append("High temperature (≥35°C): may reduce fruit set in tomato and groundnut flowers")

    if humidity is not None:
        if humidity >= 80:
            notes.append("High humidity (≥80%): watch for fungal diseases — blast on rice, late blight on tomato, leaf spot on groundnut")
        elif humidity <= 40:
            notes.append("Low humidity (≤40%): thrips and mites may be active, monitor sucking pests")

    rain_days = sum(1 for d in forecast if (d.get("rainfall_mm") or 0) > 2)
    total_rain = sum((d.get("rainfall_mm") or 0) for d in forecast)
    if total_rain > 100:
        notes.append(f"Heavy rain expected this week ({total_rain:.0f}mm total): ensure field drainage, delay fertiliser application")
    elif total_rain > 20:
        notes.append(f"Rain expected this week ({total_rain:.0f}mm over {rain_days} days): good for irrigation savings, delay pesticide spray")
    elif total_rain == 0 and rain_days == 0:
        notes.append("No rain expected: irrigate crops at critical stages, livestock need extra water")

    if wcode in (95, 96, 99):
        notes.append("Thunderstorm warning: do not operate tractors/equipment in open fields")

    return notes


# ── Public tool functions (called by Gemini via function calling) ─────────────

def get_crop_advisory(crop_name: str) -> dict:
    """
    Returns advisory rows for a specific crop from today's bulletin.
    If not in bulletin, falls back to verified TNAU/ICAR generic advice.
    """
    advisory = _fetch_advisory_raw()
    all_rows = advisory.get("crop_advisories", []) if advisory else []
    meta = {
        "bulletin_date":   advisory.get("bulletin_date") if advisory else None,
        "forecast_period": advisory.get("forecast_period") if advisory else None,
        "district":        advisory.get("district", "Vellore") if advisory else "Vellore",
    }

    if not crop_name:
        return {**meta, "crop_advisories": all_rows}

    # Try live bulletin first
    search_terms = _expand_crop_terms(crop_name)
    matched = [
        r for r in all_rows
        if any(
            term in r.get("crop", "").lower() or term in r.get("crop_ta", "").lower()
            for term in search_terms
        )
    ]

    if matched:
        return {**meta, "crop_advisories": matched, "source": "bulletin"}

    # Bulletin miss → verified TNAU fallback
    generic = _load_generic_advice()
    crops_db = generic.get("crops", {})

    # Try to match crop key or synonym
    norm = crop_name.lower().strip()
    matched_key = None
    for key in crops_db:
        if norm in key or key in norm:
            matched_key = key
            break
        # Check tamil_name field
        tamil = crops_db[key].get("tamil_name", "")
        if norm in tamil:
            matched_key = key
            break
    if not matched_key:
        # Try via synonym expansion
        for term in search_terms:
            for key in crops_db:
                if term in key or key in term:
                    matched_key = key
                    break
            if matched_key:
                break

    available_crops = sorted(
        {r.get("crop", "") for r in all_rows if r.get("crop")} | set(crops_db.keys())
    )

    if matched_key:
        crop_data = crops_db[matched_key]
        return {
            **meta,
            "source":        "tnau_generic",
            "note":          f"No bulletin advisory for '{crop_name}' today. Showing verified TNAU/ICAR guidance for Vellore district.",
            "crop":          matched_key,
            "generic_advice": crop_data,
        }

    return {
        **meta,
        "source":          "not_found",
        "message":         f"No advisory or generic guidance found for '{crop_name}'.",
        "available_crops": available_crops,
    }


def get_livestock_advisory(animal_type: str) -> dict:
    """
    Returns advisory rows for a livestock type.
    Falls back to verified generic advice if not in today's bulletin.
    """
    advisory = _fetch_advisory_raw()
    all_rows = advisory.get("livestock_advisories", []) if advisory else []
    meta = {
        "bulletin_date":   advisory.get("bulletin_date") if advisory else None,
        "forecast_period": advisory.get("forecast_period") if advisory else None,
        "district":        advisory.get("district", "Vellore") if advisory else "Vellore",
    }

    if not animal_type or animal_type.lower() == "all":
        return {**meta, "livestock_advisories": all_rows}

    at = animal_type.lower()
    matched = [
        r for r in all_rows
        if at in r.get("animal", "").lower() or at in r.get("animal_ta", "").lower()
    ]

    if matched:
        return {**meta, "livestock_advisories": matched, "source": "bulletin"}

    # Fallback
    generic = _load_generic_advice()
    livestock_db = generic.get("livestock", {})
    matched_key = None
    for key in livestock_db:
        if at in key or key in at:
            matched_key = key
            break
        # check aliases
        if at in ("cow", "dairy") and key == "cattle":
            matched_key = "cattle"
            break
        if at in ("hen", "chicken", "natu kozhi") and key == "poultry":
            matched_key = "poultry"
            break

    available_animals = sorted(
        {r.get("animal", "") for r in all_rows if r.get("animal")} | set(livestock_db.keys())
    )

    if matched_key:
        return {
            **meta,
            "source":           "tnau_generic",
            "note":             f"No bulletin advisory for '{animal_type}' today. Showing verified TNAU/ICAR guidance.",
            "animal":           matched_key,
            "generic_advice":   livestock_db[matched_key],
        }

    return {
        **meta,
        "source":            "not_found",
        "message":           f"No advisory or generic guidance found for '{animal_type}'.",
        "available_animals": available_animals,
    }


def get_weather_forecast() -> dict:
    """
    Returns real-time weather for Vellore from Open-Meteo + farming implications.
    Falls back to bulletin period if the API is unreachable.
    """
    return _fetch_weather_from_api()


def get_general_advice(topic: str) -> dict:
    """
    Returns verified TNAU/ICAR guidance for general topics:
    pest_scouting, irrigation, soil_health, post_harvest, weather_adaptation,
    market_prices, or any crop/livestock name.

    Use this instead of guessing — it guarantees hallucination-free answers.
    """
    generic = _load_generic_advice()
    if not generic:
        return {"error": "General advice database not available."}

    norm = topic.lower().strip()

    # 1. Topic alias lookup
    resolved = _TOPIC_ALIASES.get(norm)
    if resolved:
        # Check if it resolves to a livestock key
        if resolved in generic.get("livestock", {}):
            return {
                "source":         "tnau_generic",
                "topic":          resolved,
                "advice":         generic["livestock"][resolved],
            }
        # Check general section
        general_section = generic.get("general", {})
        if resolved in general_section:
            return {
                "source": "tnau_generic",
                "topic":  resolved,
                "advice": general_section[resolved],
            }
        # Check crops
        if resolved in generic.get("crops", {}):
            return {
                "source": "tnau_generic",
                "topic":  resolved,
                "advice": generic["crops"][resolved],
            }

    # 2. Crop lookup
    crops_db = generic.get("crops", {})
    for key in crops_db:
        if norm in key or key in norm:
            return {"source": "tnau_generic", "topic": key, "advice": crops_db[key]}

    # 3. Livestock lookup
    livestock_db = generic.get("livestock", {})
    for key in livestock_db:
        if norm in key or key in norm:
            return {"source": "tnau_generic", "topic": key, "advice": livestock_db[key]}

    # 4. General section
    general_section = generic.get("general", {})
    for key in general_section:
        if norm in key or key in norm:
            return {"source": "tnau_generic", "topic": key, "advice": general_section[key]}

    return {
        "source":           "not_found",
        "message":          f"No verified guidance found for topic '{topic}'.",
        "available_topics": list(general_section.keys()) + list(crops_db.keys()) + list(livestock_db.keys()),
    }


def get_crop_prediction(crop_name: str) -> dict:
    """STUB — yield / disease-risk prediction for a crop."""
    log.info("Prediction stub called for crop: %s", crop_name)
    return {
        "status":  "not_available",
        "message": "Crop prediction model is not yet connected.",
        "crop":    crop_name,
    }


# ── Market prices (Agmarknet via data.gov.in) ────────────────────────────────

# Maps farmer/Gemini crop terms to exact Agmarknet commodity names, used for
# the state-wide fallback query (the API's commodity filter is exact-match).
# Within Vellore we substring-match locally instead, so this list only needs
# the common cash crops.
_AGMARKNET_NAMES: dict[str, list[str]] = {
    "rice":      ["Paddy(Dhan)(Common)", "Rice"],
    "paddy":     ["Paddy(Dhan)(Common)", "Rice"],
    "groundnut": ["Groundnut"],
    "tomato":    ["Tomato"],
    "onion":     ["Onion"],
    "banana":    ["Banana", "Banana - Green"],
    "maize":     ["Maize"],
    "sugarcane": ["Sugarcane"],
    "cotton":    ["Cotton"],
    "brinjal":   ["Brinjal"],
    "turmeric":  ["Turmeric"],
}

# {cache_key: (rows, fetched_at)}
_market_cache: dict[str, tuple[list, float]] = {}


def _fetch_mandi_rows(**filters) -> list[dict]:
    """One cached call to the data.gov.in mandi-price API."""
    cache_key = json.dumps(filters, sort_keys=True)
    now = time.monotonic()
    cached = _market_cache.get(cache_key)
    if cached and (now - cached[1]) < MARKET_CACHE_TTL:
        return cached[0]

    params = f"api-key={DATA_GOV_API_KEY}&format=json&limit=100"
    for field, value in filters.items():
        params += f"&filters%5B{field}%5D={urllib.parse.quote(value)}"
    url = f"https://api.data.gov.in/resource/{MANDI_RESOURCE}?{params}"

    # data.gov.in intermittently drops bare/datacenter-looking connections
    # ("Remote end closed connection without response" from Cloud Run).
    # Browser-style headers + a couple of retries make it reliable.
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36",
        "Accept": "application/json",
        "Accept-Language": "en-IN,en;q=0.9",
        "Connection": "close",
    })
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                rows = json.loads(resp.read()).get("records", [])
            _market_cache[cache_key] = (rows, now)
            return rows
        except Exception as exc:
            last_exc = exc
            log.warning("Mandi fetch attempt %d failed: %s", attempt + 1, exc)
            time.sleep(0.5 * (attempt + 1))
    raise last_exc


MANDI_SNAPSHOT_BLOB = "processed/mandi/tn_latest.json"
MANDI_SNAPSHOT_MAX_AGE_H = 26   # snapshot refreshes 6-hourly; data updates daily

_mandi_snapshot: dict = {}
_mandi_snapshot_ts: float = 0.0


def _load_mandi_snapshot() -> dict:
    """Mandi rows from the GCS snapshot (fetched 6-hourly by GitHub Actions —
    data.gov.in blocks Cloud Run's IPs, so the voicebot never calls it
    directly in production). Shape: {"vellore": [...], "tn": [...]}.
    Returns {} when the snapshot is missing or older than
    MANDI_SNAPSHOT_MAX_AGE_H."""
    global _mandi_snapshot, _mandi_snapshot_ts
    now = time.monotonic()
    if _mandi_snapshot and (now - _mandi_snapshot_ts) < MARKET_CACHE_TTL:
        return _mandi_snapshot
    try:
        client = storage.Client()
        blob = client.bucket(GCS_BUCKET).blob(MANDI_SNAPSHOT_BLOB)
        if not blob.exists():
            return {}
        data = json.loads(blob.download_as_text())
        fetched = datetime.fromisoformat(data.get("fetched_at", "1970-01-01T00:00:00+00:00"))
        age_h = (datetime.now(timezone.utc) - fetched).total_seconds() / 3600
        if age_h > MANDI_SNAPSHOT_MAX_AGE_H:
            log.warning("Mandi snapshot is %.0fh old — treating as stale", age_h)
            return {}
        _mandi_snapshot    = data
        _mandi_snapshot_ts = now
        log.info("Mandi snapshot loaded: %d Vellore + %d TN rows, %.1fh old",
                 len(data.get("vellore", [])), len(data.get("tn", [])), age_h)
        return data
    except Exception as exc:
        log.error("Mandi snapshot load failed: %s", exc)
        return {}


def _format_mandi_row(r: dict) -> dict:
    return {
        "market":       r.get("market"),
        "commodity":    r.get("commodity"),
        "variety":      r.get("variety"),
        "date":         r.get("arrival_date"),
        "price_min":    r.get("min_price"),
        "price_modal":  r.get("modal_price"),   # the typical traded price
        "price_max":    r.get("max_price"),
        "unit":         "Rs per quintal (100 kg)",
    }


def get_market_price(commodity: str) -> dict:
    """
    Today's mandi (APMC / Uzhavar Sandhai) prices from the official Agmarknet
    feed. Tries Vellore district markets first; falls back to Tamil Nadu-wide
    prices for the commodity when Vellore has no listing today.
    """
    term = (commodity or "").lower().strip()
    meta = {"source": "Agmarknet / data.gov.in (Ministry of Agriculture)"}

    def _matches(commodity_name: str, terms: list[str]) -> bool:
        # Whole-word matching, not substring: the rice group's romanized
        # synonym "nel" is a substring of "Amla(Nelli Kai)" and substring
        # matching returned amla prices for paddy queries. Long terms
        # (≥5 chars, incl. multi-word like "green gram") may substring-match.
        name  = commodity_name.lower()
        words = set(re.split(r"[^a-z஀-௿]+", name)) - {""}
        return any(t in words or (len(t) >= 5 and t in name) for t in terms)

    search_terms = [t.lower() for t in _expand_crop_terms(term)] if term else []

    # ── Primary path: the GCS snapshot, filtered locally ──────────────────────
    snapshot = _load_mandi_snapshot()
    if snapshot:
        vellore_rows = snapshot.get("vellore", [])
        tn_rows      = snapshot.get("tn", [])
        matched = [r for r in vellore_rows
                   if _matches(r.get("commodity", ""), search_terms)]
        if matched:
            return {**meta, "scope": "Vellore district markets",
                    "prices": [_format_mandi_row(r) for r in matched[:6]]}

        state_matched = [r for r in tn_rows
                         if _matches(r.get("commodity", ""), search_terms)]
        if state_matched:
            return {
                **meta,
                "scope": "Tamil Nadu (no Vellore listing today)",
                "note":  "No Vellore market listed this commodity today; "
                         "these are prices from other Tamil Nadu markets.",
                "prices": [_format_mandi_row(r) for r in state_matched[:6]],
            }

        available = sorted({r.get("commodity", "") for r in vellore_rows
                            if r.get("commodity")})
        return {
            **meta,
            "status":  "no_data",
            "message": f"No mandi price found for '{commodity}' today.",
            "commodities_in_vellore_today": available[:25],
        }

    # ── Fallback: live API (works from laptops/eval; data.gov.in blocks
    #    Cloud Run IPs, so in production the snapshot above is the real path).
    #    Only this path needs the API key — snapshot reads don't. ────────────
    if not DATA_GOV_API_KEY:
        return {
            "status":  "unavailable",
            "message": "Price data is not available right now. Advise the farmer "
                       "to check agmarknet.gov.in or call 1800-180-1551.",
        }
    try:
        vellore_rows = _fetch_mandi_rows(state="Tamil Nadu", district="Vellore")
        matched = [r for r in vellore_rows
                   if _matches(r.get("commodity", ""), search_terms)]
        if matched:
            return {**meta, "scope": "Vellore district markets",
                    "prices": [_format_mandi_row(r) for r in matched[:6]]}

        candidates: list[str] = []
        for t in search_terms:
            for name in _AGMARKNET_NAMES.get(t, []):
                if name not in candidates:
                    candidates.append(name)
        if term and not candidates:
            candidates = [term.title()]

        for name in candidates:
            state_rows = _fetch_mandi_rows(state="Tamil Nadu", commodity=name)
            if state_rows:
                return {
                    **meta,
                    "scope": "Tamil Nadu (no Vellore listing today)",
                    "note":  "No Vellore market listed this commodity today; "
                             "these are prices from other Tamil Nadu markets.",
                    "prices": [_format_mandi_row(r) for r in state_rows[:6]],
                }

        available = sorted({r.get("commodity", "") for r in vellore_rows
                            if r.get("commodity")})
        return {
            **meta,
            "status":  "no_data",
            "message": f"No mandi price found for '{commodity}' today.",
            "commodities_in_vellore_today": available[:25],
        }

    except Exception as exc:
        log.error("Mandi price fetch failed: %s", exc)
        return {
            "status":  "unavailable",
            "message": "Price service unreachable right now. Advise the farmer to "
                       "check agmarknet.gov.in or call 1800-180-1551.",
        }


# ── Advisories-tab bundle ─────────────────────────────────────────────────────

def get_advisory_bundle(crops: list[str] | None = None) -> dict:
    """
    Everything the app's Advisories tab needs in one call:
    live weather, today's mandi prices for the farmer's crops, the latest
    parsed bulletin, and verified contact numbers.
    All fields may be partially empty — the app renders what's available.
    """
    advisory = _fetch_advisory_raw()
    generic  = _load_generic_advice()

    # Today's price for each of the farmer's crops (top listing only).
    market_prices: list[dict] = []
    for crop in (crops or [])[:5]:
        name = crop[len("custom:"):] if crop.startswith("custom:") else crop
        result = get_market_price(name)
        if result.get("prices"):
            market_prices.append({
                "crop":  name,
                "scope": result.get("scope", ""),
                "top":   result["prices"][0],
            })

    return {
        "weather": _fetch_weather_from_api(),
        "market_prices": market_prices,
        "bulletin": {
            "bulletin_date":        advisory.get("bulletin_date"),
            "forecast_period":      advisory.get("forecast_period"),
            "district":             advisory.get("district", "Vellore"),
            "crop_advisories":      advisory.get("crop_advisories", []),
            "livestock_advisories": advisory.get("livestock_advisories", []),
        },
        "contacts": generic.get("_meta", {}),
    }


# ── Pre-fetch helper for latency reduction ────────────────────────────────────

def build_prefetch_context(crops: list[str], livestock: list[str]) -> str:
    """
    Pre-loads weather and per-crop/livestock advisories into a string.
    Injected into the LLM system prompt so the first Gemini call already has
    data — eliminating the first tool-call round-trip entirely.

    Called in main.py /voice and /text after load_context().
    """
    lines: list[str] = []

    # Weather
    try:
        wx = _fetch_weather_from_api()
        cur = wx.get("current", {})
        forecast = wx.get("5_day_forecast", [])
        notes = wx.get("farming_notes", [])
        lines.append("WEATHER (Vellore, live from Open-Meteo):")
        lines.append(
            f"  Now: {cur.get('condition')} | Temp {cur.get('temperature_c')}°C | "
            f"Humidity {cur.get('humidity_pct')}% | Wind {cur.get('wind_kmh')} km/h"
        )
        if forecast:
            lines.append("  5-day forecast:")
            for d in forecast[:5]:
                rain = d.get("rainfall_mm") or 0
                lines.append(
                    f"    {d['date']}: {d['condition']} | "
                    f"{d.get('temp_min_c')}–{d.get('temp_max_c')}°C | "
                    f"Rain {rain:.0f}mm"
                )
        if notes:
            lines.append("  Farming implications:")
            for n in notes:
                lines.append(f"    • {n}")
    except Exception as exc:
        log.warning("Weather prefetch failed: %s", exc)

    # Crop advisories
    if crops:
        lines.append("\nCROP ADVISORIES (today's bulletin + TNAU fallback):")
        for crop in crops[:5]:  # limit to avoid prompt bloat
            try:
                result = get_crop_advisory(crop)
                source = result.get("source", "unknown")
                if source == "bulletin" and result.get("crop_advisories"):
                    lines.append(f"  {crop} (bulletin {result.get('bulletin_date')}):")
                    # One row per advisory category (disease, irrigation, ...);
                    # rows carry action/reason fields, not a single "advisory".
                    for adv in result["crop_advisories"][:3]:
                        action = adv.get("action") or adv.get("action_ta") or ""
                        reason = adv.get("reason") or ""
                        if action:
                            tag = adv.get("category") or "advisory"
                            lines.append(f"    [{tag}] {action[:200]}"
                                         + (f" (why: {reason[:120]})" if reason else ""))
                elif source == "tnau_generic" and result.get("generic_advice"):
                    ga = result["generic_advice"]
                    lines.append(f"  {crop} (TNAU generic guidance):")
                    if ga.get("summary"):
                        lines.append(f"    Summary: {ga['summary']}")
                    if ga.get("common_pests"):
                        lines.append(f"    Watch: {', '.join(p['pest'] for p in ga['common_pests'][:2])}")
            except Exception as exc:
                log.warning("Prefetch advisory failed for %s: %s", crop, exc)

    # Livestock advisories
    if livestock:
        lines.append("\nLIVESTOCK ADVISORIES:")
        for animal in livestock[:3]:
            try:
                result = get_livestock_advisory(animal)
                source = result.get("source", "unknown")
                if source == "bulletin" and result.get("livestock_advisories"):
                    adv = result["livestock_advisories"][0]
                    lines.append(f"  {animal} (bulletin): {str(adv.get('action', ''))[:200]}")
                elif source == "tnau_generic" and result.get("generic_advice"):
                    ga = result["generic_advice"]
                    lines.append(f"  {animal} (TNAU): {ga.get('summary', '')[:200]}")
            except Exception as exc:
                log.warning("Prefetch advisory failed for %s: %s", animal, exc)

    if not lines:
        return ""

    return (
        "\nPRE-LOADED DATA (already fetched — do not call tools to re-fetch these unless "
        "the farmer asks a specific follow-up question requiring more detail):\n"
        + "\n".join(lines)
        + "\n"
    )
