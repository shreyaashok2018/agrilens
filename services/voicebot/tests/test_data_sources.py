"""Tests for data_sources — advisory matching, synonyms, weather, TNAU fallback.

The Open-Meteo call is always mocked: tests must be deterministic and must
never depend on the network.
"""

import io
import json
import urllib.parse

import pytest

import data_sources
from data_sources import (
    _expand_crop_terms,
    build_prefetch_context,
    get_advisory_bundle,
    get_crop_advisory,
    get_general_advice,
    get_livestock_advisory,
    get_weather_forecast,
)

ADVISORY = {
    "bulletin_date": "2026-07-01",
    "forecast_period": "01–05 July 2026",
    "district": "Vellore",
    # Mirrors the real pdf_pipeline output: rows carry action/reason fields
    # (bilingual) + priority/category — there is no single "advisory" field.
    "crop_advisories": [
        {"crop": "Rice", "crop_ta": "நெல்", "priority": "high",
         "category": "irrigation", "action": "Maintain 2cm water level.",
         "action_ta": "2 செமீ நீர் நிலை.", "reason": "Tillering stage."},
        {"crop": "Groundnut", "crop_ta": "நிலக்கடலை", "priority": "medium",
         "category": "pest", "action": "Spray for leaf miner.",
         "action_ta": "இலை சுரங்கப்பூச்சிக்கு தெளிக்கவும்.", "reason": "Pest pressure."},
        {"crop": "Banana", "crop_ta": "வாழை", "priority": "low",
         "category": "general", "action": "Prop up bunches.",
         "action_ta": "குலைகளுக்கு முட்டு கொடுக்கவும்.", "reason": None},
    ],
    "livestock_advisories": [
        {"animal": "Cattle", "animal_ta": "மாடு", "priority": "medium",
         "category": "health", "action": "Deworm before monsoon.",
         "action_ta": "மழைக்கு முன் குடற்புழு நீக்கம்.", "reason": "Worm load rises."},
        {"animal": "Poultry", "animal_ta": "கோழி", "priority": "high",
         "category": "health", "action": "Vaccinate chicks.",
         "action_ta": "குஞ்சுகளுக்கு தடுப்பூசி.", "reason": "Disease season."},
    ],
}


@pytest.fixture(autouse=True)
def advisory_fixture(monkeypatch):
    """Fixed advisory instead of GCS; weather API offline; caches reset."""
    monkeypatch.setattr(data_sources, "_fetch_advisory_raw", lambda: ADVISORY)
    # Default: Open-Meteo unreachable. Individual tests override with _weather_ok.
    monkeypatch.setattr(
        data_sources.urllib.request, "urlopen",
        lambda *a, **k: (_ for _ in ()).throw(OSError("offline")),
    )
    data_sources._weather_cache = {}
    data_sources._weather_cache_ts = 0.0
    data_sources._market_cache.clear()
    data_sources._mandi_snapshot = {}
    data_sources._mandi_snapshot_ts = 0.0
    # Default: no GCS snapshot → tests exercise the live-API fallback path
    monkeypatch.setattr(data_sources, "_load_mandi_snapshot", lambda: {})
    yield
    data_sources._weather_cache = {}
    data_sources._weather_cache_ts = 0.0
    data_sources._market_cache.clear()


OPEN_METEO_RESPONSE = {
    "current": {
        "temperature_2m": 36.5, "relative_humidity_2m": 84,
        "wind_speed_10m": 12.0, "weather_code": 61,
    },
    "current_units": {}, "daily_units": {},
    "daily": {
        "time": ["2026-07-05", "2026-07-06", "2026-07-07"],
        "weather_code": [61, 63, 2],
        "temperature_2m_max": [34.0, 33.0, 35.0],
        "temperature_2m_min": [26.0, 25.5, 26.5],
        "precipitation_sum": [12.0, 55.0, 40.0],
        "wind_speed_10m_max": [20.0, 25.0, 15.0],
    },
}


def _weather_ok(monkeypatch, payload=None):
    """Point urlopen at a canned Open-Meteo response."""
    body = json.dumps(payload or OPEN_METEO_RESPONSE).encode()

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(
        data_sources.urllib.request, "urlopen", lambda *a, **k: _Resp(body)
    )


# ── Synonym expansion ─────────────────────────────────────────────────────────

def test_known_english_crop_expands_to_group():
    terms = _expand_crop_terms("rice")
    assert "paddy" in terms and "நெல்" in terms


def test_underscore_profile_keys_expand():
    # Profile keys use underscores (kCrops: 'pearl_millet', 'finger_millet');
    # the synonym table uses spaces. Regression: the literal underscore string
    # matched no market commodity, so those crops never showed prices.
    assert "bajra" in _expand_crop_terms("pearl_millet")
    assert "ragi" in _expand_crop_terms("finger_millet")


def test_tamil_crop_name_expands():
    terms = _expand_crop_terms("நெல்")
    assert "rice" in terms


def test_expansion_is_case_and_whitespace_insensitive():
    assert _expand_crop_terms("  Rice ") == _expand_crop_terms("rice")


def test_unknown_crop_does_not_match_rice():
    # Regression test for the `k in k` always-True bug that made every
    # unknown crop expand to the rice synonym group.
    terms = _expand_crop_terms("turmeric")
    assert terms == ["turmeric"]


# ── Crop advisory lookup ──────────────────────────────────────────────────────

def test_lookup_by_english_name():
    result = get_crop_advisory("rice")
    assert len(result["crop_advisories"]) == 1
    assert result["crop_advisories"][0]["crop"] == "Rice"


def test_lookup_by_synonym_paddy():
    result = get_crop_advisory("paddy")
    assert result["crop_advisories"][0]["crop"] == "Rice"


def test_lookup_by_tamil_name():
    result = get_crop_advisory("வாழை")
    assert result["crop_advisories"][0]["crop"] == "Banana"


def test_empty_crop_name_returns_all():
    result = get_crop_advisory("")
    assert len(result["crop_advisories"]) == 3


def test_metadata_always_present():
    result = get_crop_advisory("groundnut")
    assert result["bulletin_date"] == "2026-07-01"
    assert result["district"] == "Vellore"


def test_unlisted_crop_returns_not_found_message():
    # saffron is in neither the bulletin fixture nor generic_advice.json
    # (all 15 onboarding crops are covered there now)
    result = get_crop_advisory("saffron")
    assert result["source"] == "not_found"
    assert "message" in result
    assert "available_crops" in result


def test_bulletin_miss_falls_back_to_tnau_generic():
    # tomato is missing from the bulletin fixture but present in generic_advice.json
    result = get_crop_advisory("tomato")
    assert result["source"] == "tnau_generic"
    assert result["generic_advice"]["tamil_name"] == "தக்காளி"
    assert "note" in result  # tells Gemini it's general guidance, not today's bulletin


def test_no_bulletin_still_serves_generic_advice(monkeypatch):
    # Bulletin fetch fails entirely → verified TNAU data instead of an error
    monkeypatch.setattr(data_sources, "_fetch_advisory_raw", lambda: {})
    result = get_crop_advisory("rice")
    assert result["source"] == "tnau_generic"
    assert "generic_advice" in result


# ── Livestock advisory lookup ─────────────────────────────────────────────────

def test_livestock_exact_match():
    result = get_livestock_advisory("cattle")
    assert result["livestock_advisories"][0]["animal"] == "Cattle"


def test_livestock_all():
    result = get_livestock_advisory("all")
    assert len(result["livestock_advisories"]) == 2


def test_livestock_bulletin_miss_falls_back_to_generic():
    # goat is not in the bulletin fixture but is in generic_advice.json
    result = get_livestock_advisory("goat")
    assert result["source"] == "tnau_generic"
    assert "generic_advice" in result


def test_livestock_not_found_lists_available():
    result = get_livestock_advisory("rabbit")
    assert result["source"] == "not_found"
    # Bulletin animals plus every generic_advice livestock key
    assert {"Cattle", "Poultry", "goat", "sheep", "buffalo"} <= set(result["available_animals"])


# ── Weather (Open-Meteo, always mocked) ───────────────────────────────────────

def test_weather_live_success(monkeypatch):
    _weather_ok(monkeypatch)
    result = get_weather_forecast()
    assert result["source"].startswith("Open-Meteo")
    assert result["current"]["temperature_c"] == 36.5
    assert result["current"]["condition"] == "Slight rain"
    assert len(result["5_day_forecast"]) == 3
    assert result["5_day_forecast"][1]["rainfall_mm"] == 55.0


def test_weather_farming_notes_generated(monkeypatch):
    # 36.5°C + 84% humidity + 107mm week total → heat, fungal, heavy-rain notes
    _weather_ok(monkeypatch)
    notes = " ".join(get_weather_forecast()["farming_notes"])
    assert "humidity" in notes.lower()
    assert "rain" in notes.lower()


def test_weather_api_down_falls_back_to_bulletin_period():
    # autouse fixture leaves urlopen raising OSError
    result = get_weather_forecast()
    assert result["source"] == "bulletin_only"
    assert result["forecast_period"] == "01–05 July 2026"


def test_weather_failure_is_cached_not_retried_every_call(monkeypatch):
    calls = {"n": 0}

    def _boom(*a, **k):
        calls["n"] += 1
        raise OSError("offline")

    monkeypatch.setattr(data_sources.urllib.request, "urlopen", _boom)
    get_weather_forecast()
    get_weather_forecast()
    # Second call must be served from the negative cache — no new attempt,
    # so voice turns don't repeatedly pay the 5s timeout during an outage.
    assert calls["n"] == 1


# ── General advice (TNAU/ICAR bundled data) ───────────────────────────────────

def test_general_advice_direct_topic():
    result = get_general_advice("irrigation")
    assert result["source"] == "tnau_generic"
    assert result["topic"] == "irrigation"


def test_general_advice_alias_resolution():
    # "drip" is an alias that must resolve to the irrigation topic
    result = get_general_advice("drip")
    assert result["topic"] == "irrigation"


def test_general_advice_crop_lookup():
    result = get_general_advice("groundnut")
    assert result["source"] == "tnau_generic"


def test_general_advice_livestock_alias():
    result = get_general_advice("chicken")
    assert result["topic"] == "poultry"


def test_general_advice_unknown_topic_lists_options():
    result = get_general_advice("submarine")
    assert result["source"] == "not_found"
    assert "irrigation" in result["available_topics"]


# ── Prefetch context (injected into the system prompt) ───────────────────────

def test_prefetch_contains_weather_and_crop_data(monkeypatch):
    _weather_ok(monkeypatch)
    out = build_prefetch_context(["rice"], ["cattle"])
    assert "PRE-LOADED DATA" in out
    assert "WEATHER" in out
    assert "rice" in out
    assert "cattle" in out
    # The actual advisory text must be present (regression: the old code read
    # a nonexistent "advisory" field and dropped all the bulletin content)
    assert "Maintain 2cm water level" in out
    assert "Deworm before monsoon" in out


def test_prefetch_empty_profile_still_has_weather(monkeypatch):
    _weather_ok(monkeypatch)
    out = build_prefetch_context([], [])
    assert "WEATHER" in out


# ── Market prices (Agmarknet, always mocked) ─────────────────────────────────

_VELLORE_MANDI = {"records": [
    {"market": "Vellore APMC", "commodity": "Tomato", "variety": "Local",
     "arrival_date": "06/07/2026", "min_price": "1500", "modal_price": "1800",
     "max_price": "2100"},
    {"market": "Kahithapattarai(Uzhavar Sandhai )", "commodity": "Banana - Green",
     "variety": "Banana - Green", "arrival_date": "06/07/2026",
     "min_price": "5000", "modal_price": "5000", "max_price": "5000"},
    # Trap row: "Nelli" contains the rice synonym "nel" as a substring —
    # a paddy query must NOT match this (regression for the substring bug).
    {"market": "Vellore APMC", "commodity": "Amla(Nelli Kai)", "variety": "Amla",
     "arrival_date": "06/07/2026", "min_price": "8000", "modal_price": "8500",
     "max_price": "9000"},
]}

_TN_PADDY = {"records": [
    {"market": "Tiruvannamalai APMC", "commodity": "Paddy(Dhan)(Common)",
     "variety": "ADT 43", "arrival_date": "06/07/2026",
     "min_price": "2100", "modal_price": "2250", "max_price": "2400"},
]}


def _mandi_api(monkeypatch):
    """urlopen stub that answers district and commodity queries differently."""
    def _urlopen(req, timeout=0):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if "district" in url:
            payload = _VELLORE_MANDI
        elif "commodity" in url and "Paddy" in urllib.parse.unquote(url):
            payload = _TN_PADDY
        else:
            payload = {"records": []}
        body = json.dumps(payload).encode()

        class _Resp(io.BytesIO):
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                return False

        return _Resp(body)

    monkeypatch.setattr(data_sources, "DATA_GOV_API_KEY", "test-key")
    monkeypatch.setattr(data_sources.urllib.request, "urlopen", _urlopen)


def test_market_price_no_snapshot_no_key_deflects(monkeypatch):
    # Snapshot reads need no API key; the key only gates the live-API
    # fallback. With neither available, deflect to the helpline honestly.
    monkeypatch.setattr(data_sources, "DATA_GOV_API_KEY", "")
    result = data_sources.get_market_price("tomato")
    assert result["status"] == "unavailable"
    assert "1800-180-1551" in result["message"]  # LLM relays the helpline


def test_market_price_vellore_match(monkeypatch):
    _mandi_api(monkeypatch)
    result = data_sources.get_market_price("tomato")
    assert result["scope"] == "Vellore district markets"
    assert result["prices"][0]["price_modal"] == "1800"
    assert "quintal" in result["prices"][0]["unit"]


def test_market_price_tamil_input_matches_via_synonyms(monkeypatch):
    _mandi_api(monkeypatch)
    result = data_sources.get_market_price("தக்காளி")  # tomato in Tamil
    assert result["prices"][0]["commodity"] == "Tomato"


def test_market_price_state_fallback(monkeypatch):
    # Paddy isn't in the Vellore rows → falls back to TN-wide exact query
    _mandi_api(monkeypatch)
    result = data_sources.get_market_price("paddy")
    assert "Tamil Nadu" in result["scope"]
    assert result["prices"][0]["commodity"] == "Paddy(Dhan)(Common)"
    assert "note" in result


def test_paddy_does_not_match_amla_nelli_kai(monkeypatch):
    # Regression: rice synonym "nel" substring-matched "Amla(Nelli Kai)" and
    # returned amla prices for paddy questions. Whole-word matching fixes it.
    _mandi_api(monkeypatch)
    result = data_sources.get_market_price("paddy")
    commodities = [p["commodity"] for p in result.get("prices", [])]
    assert "Amla(Nelli Kai)" not in commodities


def test_market_price_no_data_lists_todays_commodities(monkeypatch):
    _mandi_api(monkeypatch)
    result = data_sources.get_market_price("saffron")
    assert result["status"] == "no_data"
    assert "Tomato" in result["commodities_in_vellore_today"]


def test_market_price_no_substring_false_positives(monkeypatch):
    # Regression: the paddy synonym "nel" substring-matched "Amla(Nelli Kai)"
    # and quoted gooseberry prices for rice questions. Whole-word matching
    # must reject it (rice then falls through to the TN-wide paddy fallback).
    amla = {"records": [
        {"market": "Vellore APMC", "commodity": "Amla(Nelli Kai)", "variety": "Amla",
         "arrival_date": "06/07/2026", "min_price": "8000", "modal_price": "8500",
         "max_price": "9000"},
    ]}

    def _urlopen(req, timeout=0):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        payload = amla if "district" in url else (
            _TN_PADDY if "Paddy" in urllib.parse.unquote(url) else {"records": []})
        body = json.dumps(payload).encode()

        class _Resp(io.BytesIO):
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                return False

        return _Resp(body)

    monkeypatch.setattr(data_sources, "DATA_GOV_API_KEY", "test-key")
    monkeypatch.setattr(data_sources.urllib.request, "urlopen", _urlopen)

    result = data_sources.get_market_price("rice")
    commodities = [p["commodity"] for p in result.get("prices", [])]
    assert "Amla(Nelli Kai)" not in commodities
    assert result["prices"][0]["commodity"] == "Paddy(Dhan)(Common)"


def test_market_price_api_down(monkeypatch):
    # autouse fixture leaves urlopen raising; just provide a key
    monkeypatch.setattr(data_sources, "DATA_GOV_API_KEY", "test-key")
    result = data_sources.get_market_price("tomato")
    assert result["status"] == "unavailable"


# ── Advisories-tab bundle ─────────────────────────────────────────────────────

def test_advisory_bundle_shape(monkeypatch):
    _weather_ok(monkeypatch)
    bundle = get_advisory_bundle()
    assert bundle["bulletin"]["bulletin_date"] == "2026-07-01"
    assert len(bundle["bulletin"]["crop_advisories"]) == 3
    assert bundle["weather"]["current"]["temperature_c"] == 36.5
    assert "kvk_contact" in bundle["contacts"]
    assert bundle["market_prices"] == []  # no crops passed


def test_advisory_bundle_includes_farmer_crop_prices(monkeypatch):
    # Weather mocked separately from mandi API: bundle fetches weather first.
    _mandi_api(monkeypatch)
    bundle = get_advisory_bundle(["tomato", "custom:Guava"])
    prices = bundle["market_prices"]
    assert prices, "expected a price entry for tomato"
    assert prices[0]["crop"] == "tomato"
    assert prices[0]["top"]["price_modal"] == "1800"


def test_market_price_prefers_gcs_snapshot(monkeypatch):
    # Production path: data.gov.in blocks Cloud Run IPs, so prices come from
    # the GitHub-Actions snapshot in GCS, filtered locally — no live API call.
    monkeypatch.setattr(data_sources, "DATA_GOV_API_KEY", "test-key")
    monkeypatch.setattr(data_sources, "_load_mandi_snapshot", lambda: {
        "vellore": [
            {"district": "Vellore", "market": "Vellore APMC", "commodity": "Tomato",
             "variety": "Local", "arrival_date": "09/07/2026",
             "min_price": "1500", "modal_price": "1800", "max_price": "2100"},
        ],
        "tn": [
            {"district": "Salem", "market": "Salem APMC", "commodity": "Turmeric",
             "variety": "Finger", "arrival_date": "09/07/2026",
             "min_price": "6000", "modal_price": "6400", "max_price": "7000"},
        ],
    })
    api_calls = {"n": 0}
    monkeypatch.setattr(data_sources, "_fetch_mandi_rows",
                        lambda **kw: api_calls.update(n=api_calls["n"] + 1) or [])

    r = data_sources.get_market_price("tomato")
    assert r["scope"] == "Vellore district markets"
    assert r["prices"][0]["price_modal"] == "1800"

    # State-wide fallback also comes from the snapshot, filtered locally
    r2 = data_sources.get_market_price("turmeric")
    assert "Tamil Nadu" in r2["scope"]
    assert r2["prices"][0]["commodity"] == "Turmeric"

    assert api_calls["n"] == 0   # live API never touched


# ── IMD official weather (warnings, rainfall, nowcast) ────────────────────────
# Real sample shapes below are taken verbatim from the live api.imd.gov.in
# response for Vellore (Obj_id 79) — not invented, to keep the field-name
# quirks (typos, mixed date formats) honest.

_IMD_WARNING_SAMPLE = {
    "Obj_id": "79", "Date": "2026-08-06", "District": "VELLORE",
    "Day_1": "4", "Day_2": "4", "Day_3": "4", "Day_4": "1", "Day_5": "1",
    "Day1_Color": "3", "Day2_Color": "3", "Day3_Color": "3",
    "Day4_Color": "4", "Day5_Color": "4",
    "updated_at": "2026-08-06 14:34:34",
}

_IMD_RAINFALL_SAMPLE = {
    "OBJ_ID": "79", "District": "VELLORE", "State": "TAMIL NADU", "Date": "2026-08-06",
    "Daily Actual": "0.30", "Daily Normal": "2.60", "Daily Departure Per": "-90%",
    "Daily Category": "LD",
    "Week Date": "06-08-2026", "Weekly Actual": "0.30", "Weekly Normal": "2.60",
    "Weekly Departure Per": "-90%", "Weekly Category": "LD",
    "Cumulative Date": "2026-06-01", "Cumulative Actual": "103.40",
    "Cumulative Normal": "179.80", "Cumulative Departue Per": "-42%",  # sic, IMD's typo
    "Cumulative Category": "D",
    "Monthly Date": ",,From 01-08-2026 To 06-08-2026,,,,,,,,\r",
    "Monthly Acutual": "32.30",  # sic, IMD's typo
    "Monthly Normal": "17.50", "Monthly Departure Per": "85%", "Monthly Category": "LE",
}

_IMD_NOWCAST_ACTIVE_SAMPLE = {
    "Obj_id": "79", "State_District": "VELLORE", "Date": "2026-08-06",
    "cat1": "0", "cat2": "0", "cat3": "0", "cat4": "4", "cat5": "0", "cat6": "0",
    "cat7": "7", "cat8": "0", "cat9": "0", "cat10": "0", "cat11": "0", "cat12": "0",
    "cat13": "0", "cat14": "0", "cat15": "0", "cat16": "", "cat17": "0",
    "cat18": "0", "cat19": "0", "message": "", "toi": "1900", "vupto": "2200",
    "color": "2",
}

_IMD_NOWCAST_CLEAR_SAMPLE = {
    "Obj_id": "79", "State_District": "VELLORE", "Date": "2026-08-06",
    "cat1": "1", "cat2": "0", "cat3": "0", "cat4": "0", "cat5": "0", "cat6": "0",
    "cat7": "0", "cat8": "0", "cat9": "0", "cat10": "0", "cat11": "0", "cat12": "0",
    "cat13": "0", "cat14": "0", "cat15": "0", "cat16": "", "cat17": "0",
    "cat18": "0", "cat19": "0", "message": "", "toi": "1600", "vupto": "1900",
    "color": "1",
}


def test_parse_imd_warning_decodes_codes_and_colors():
    out = data_sources._parse_imd_warning(_IMD_WARNING_SAMPLE)
    assert out["district"] == "VELLORE"
    day1, day4 = out["days"][0], out["days"][3]
    assert day1["hazards"] == ["Thunderstorm & Lightning, Squall"]
    # districtwarning's OWN color scale: 3 = Yellow (NOT the nowcast scale)
    assert day1["severity"] == "Yellow"
    # Day 4 code "1" (No Warning) must be dropped, not shown as a hazard
    assert day4["hazards"] == []
    assert day4["severity"] == "Green"


def test_parse_imd_warning_multiple_codes_one_day():
    w = dict(_IMD_WARNING_SAMPLE, Day_1="2,4", Day1_Color="1")
    out = data_sources._parse_imd_warning(w)
    assert out["days"][0]["hazards"] == ["Heavy Rain", "Thunderstorm & Lightning, Squall"]
    assert out["days"][0]["severity"] == "Red"   # warning scale: 1 = Red


def test_parse_imd_rainfall_decodes_categories_and_handles_imd_typos():
    out = data_sources._parse_imd_rainfall(_IMD_RAINFALL_SAMPLE)
    assert out["daily"]["category"] == "Large Deficient"
    assert out["daily"]["actual_mm"] == "0.30"
    assert out["season_to_date"]["category"] == "Deficient"
    assert out["season_to_date"]["departure_pct"] == "-42%"
    # "Monthly Acutual" (IMD's own typo) must still be read correctly
    assert out["monthly"]["actual_mm"] == "32.30"
    assert out["monthly"]["category"] == "Large Excess"


def test_parse_imd_nowcast_decodes_active_categories():
    out = data_sources._parse_imd_nowcast(_IMD_NOWCAST_ACTIVE_SAMPLE)
    assert out["district"] == "VELLORE"
    assert "Light thunderstorms" in out["active_conditions"]
    assert "Moderate rain" in out["active_conditions"]
    # nowcast's OWN color scale: 2 = Yellow (opposite direction of warning's)
    assert out["severity"] == "Yellow"
    assert out["valid_from_hhmm"] == "1900"
    assert out["valid_until_hhmm"] == "2200"


def test_parse_imd_nowcast_all_clear_has_no_active_conditions():
    out = data_sources._parse_imd_nowcast(_IMD_NOWCAST_CLEAR_SAMPLE)
    # cat1 = "No significant weather" must not be listed as an active hazard
    assert out["active_conditions"] == []
    assert out["severity"] == "Green"


def test_get_weather_warning_combines_all_three(monkeypatch):
    monkeypatch.setattr(data_sources, "_load_imd_snapshot", lambda: {
        "fetched_at": "2026-08-06T14:00:00+00:00",
        "warning": _IMD_WARNING_SAMPLE,
        "rainfall": _IMD_RAINFALL_SAMPLE,
        "nowcast": _IMD_NOWCAST_ACTIVE_SAMPLE,
    })
    out = data_sources.get_weather_warning()
    assert out["source"] == "IMD (India Meteorological Department)"
    assert out["warning"]["days"][0]["hazards"]
    assert out["rainfall"]["daily"]["category"] == "Large Deficient"
    assert out["nowcast"]["active_conditions"]


def test_get_weather_warning_missing_snapshot_returns_error(monkeypatch):
    monkeypatch.setattr(data_sources, "_load_imd_snapshot", lambda: {})
    out = data_sources.get_weather_warning()
    assert "error" in out


def test_prefetch_includes_active_warning(monkeypatch):
    _weather_ok(monkeypatch)
    monkeypatch.setattr(data_sources, "_load_imd_snapshot", lambda: {
        "fetched_at": "2026-08-06T14:00:00+00:00",
        "warning": _IMD_WARNING_SAMPLE, "rainfall": None, "nowcast": None,
    })
    out = build_prefetch_context([], [])
    assert "WEATHER WARNINGS" in out
    assert "Thunderstorm & Lightning" in out


def test_prefetch_omits_warning_section_when_all_clear(monkeypatch):
    _weather_ok(monkeypatch)
    all_clear_warning = dict(_IMD_WARNING_SAMPLE,
                             Day_1="1", Day_2="1", Day_3="1",
                             Day1_Color="4", Day2_Color="4", Day3_Color="4")
    monkeypatch.setattr(data_sources, "_load_imd_snapshot", lambda: {
        "fetched_at": "2026-08-06T14:00:00+00:00",
        "warning": all_clear_warning,
        "rainfall": dict(_IMD_RAINFALL_SAMPLE, **{
            "Daily Category": "N", "Cumulative Category": "N"}),
        "nowcast": _IMD_NOWCAST_CLEAR_SAMPLE,
    })
    out = build_prefetch_context([], [])
    # No active hazard, no notable rainfall departure, no active nowcast —
    # the section must be silent rather than adding "all clear" noise.
    assert "WEATHER WARNINGS" not in out


def test_advisory_bundle_includes_weather_warning(monkeypatch):
    _weather_ok(monkeypatch)
    monkeypatch.setattr(data_sources, "_load_imd_snapshot", lambda: {
        "fetched_at": "2026-08-06T14:00:00+00:00",
        "warning": _IMD_WARNING_SAMPLE, "rainfall": _IMD_RAINFALL_SAMPLE,
        "nowcast": _IMD_NOWCAST_ACTIVE_SAMPLE,
    })
    bundle = get_advisory_bundle()
    assert bundle["weather_warning"] is not None
    assert bundle["weather_warning"]["warning"]["days"][0]["hazards"]


def test_advisory_bundle_weather_warning_none_when_unavailable(monkeypatch):
    _weather_ok(monkeypatch)
    monkeypatch.setattr(data_sources, "_load_imd_snapshot", lambda: {})
    bundle = get_advisory_bundle()
    assert bundle["weather_warning"] is None
