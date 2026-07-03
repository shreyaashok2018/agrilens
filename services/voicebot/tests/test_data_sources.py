"""Tests for data_sources — crop/livestock advisory matching and synonyms."""

import pytest

import data_sources
from data_sources import (
    _expand_crop_terms,
    get_crop_advisory,
    get_livestock_advisory,
    get_weather_forecast,
)

ADVISORY = {
    "bulletin_date": "2026-07-01",
    "forecast_period": "01–05 July 2026",
    "district": "Vellore",
    "crop_advisories": [
        {"crop": "Rice", "crop_ta": "நெல்", "advisory": "Maintain 2cm water level."},
        {"crop": "Groundnut", "crop_ta": "நிலக்கடலை", "advisory": "Spray for leaf miner."},
        {"crop": "Banana", "crop_ta": "வாழை", "advisory": "Prop up bunches."},
    ],
    "livestock_advisories": [
        {"animal": "Cattle", "animal_ta": "மாடு", "advisory": "Deworm before monsoon."},
        {"animal": "Poultry", "animal_ta": "கோழி", "advisory": "Vaccinate chicks."},
    ],
}


@pytest.fixture(autouse=True)
def advisory_fixture(monkeypatch):
    """Serve a fixed advisory instead of GCS; reset the module cache each test."""
    monkeypatch.setattr(data_sources, "_fetch_advisory_raw", lambda: ADVISORY)
    yield


# ── Synonym expansion ─────────────────────────────────────────────────────────

def test_known_english_crop_expands_to_group():
    terms = _expand_crop_terms("rice")
    assert "paddy" in terms and "நெல்" in terms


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
    result = get_crop_advisory("mango")
    assert "message" in result
    assert "available_crops" in result


def test_no_advisory_available(monkeypatch):
    monkeypatch.setattr(data_sources, "_fetch_advisory_raw", lambda: {})
    assert "error" in get_crop_advisory("rice")


# ── Livestock advisory lookup ─────────────────────────────────────────────────

def test_livestock_exact_match():
    result = get_livestock_advisory("cattle")
    assert result["livestock_advisories"][0]["animal"] == "Cattle"


def test_livestock_all():
    result = get_livestock_advisory("all")
    assert len(result["livestock_advisories"]) == 2


def test_livestock_not_found_lists_available():
    result = get_livestock_advisory("rabbit")
    assert "message" in result
    assert result["available_animals"] == ["Cattle", "Poultry"]


# ── Weather ───────────────────────────────────────────────────────────────────

def test_weather_returns_bulletin_metadata():
    result = get_weather_forecast()
    assert result["forecast_period"] == "01–05 July 2026"
