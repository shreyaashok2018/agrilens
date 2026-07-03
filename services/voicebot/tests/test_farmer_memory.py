"""Tests for farmer_memory — context loading, profile merge, prompt formatting."""

from datetime import datetime, timedelta, timezone

import farmer_memory
from farmer_memory import format_for_prompt, load_context, upsert_profile


def _iso(days_ago: int = 0) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


# ── load_context ──────────────────────────────────────────────────────────────

def test_load_context_defaults_for_new_farmer(monkeypatch):
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid: {})
    ctx = load_context("new-farmer")
    assert ctx["profile"]["district"] == "Vellore"
    assert ctx["snippets"] == []


# ── upsert_profile ────────────────────────────────────────────────────────────

def test_upsert_merges_only_provided_fields(monkeypatch):
    existing = {
        "profile": {"name": "Murugan", "village": "Katpadi", "crops_sown": ["rice"]},
        "snippets": [],
    }
    saved = {}
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid: existing)
    monkeypatch.setattr(farmer_memory, "_save_raw", lambda fid, d: saved.update(d))

    upsert_profile("f1", crops_sown=["rice", "banana"], name=None)

    assert saved["profile"]["crops_sown"] == ["rice", "banana"]
    # None values must not clobber existing data
    assert saved["profile"]["name"] == "Murugan"
    assert saved["profile"]["village"] == "Katpadi"


# ── format_for_prompt ─────────────────────────────────────────────────────────

def test_full_profile_rendered():
    ctx = {
        "profile": {
            "name": "Murugan", "village": "Katpadi", "taluk": "Vellore",
            "farm_size_acres": 2.5, "soil_type": "red",
            "crops_sown": ["rice", "groundnut"], "livestock": ["goat"],
        },
        "snippets": [],
    }
    out = format_for_prompt(ctx)
    assert "Murugan" in out
    assert "Katpadi" in out
    assert "rice, groundnut" in out
    assert "2.5 acres" in out


def test_only_last_10_snippets_most_recent_first():
    snippets = [
        {"text": f"fact {i}", "crop": None, "category": "general", "created_at": _iso()}
        for i in range(15)
    ]
    out = format_for_prompt({"profile": {"name": "M", "crops_sown": ["rice"],
                                          "farm_size_acres": 1}, "snippets": snippets})
    assert "fact 14" in out          # newest included
    assert "fact 4" not in out       # 11th-from-last excluded
    # Most recent first
    assert out.index("fact 14") < out.index("fact 5")


def test_snippet_age_labels():
    snippets = [
        {"text": "watered today", "crop": "rice", "category": "irrigation",
         "created_at": _iso(0)},
        {"text": "saw pests", "crop": "rice", "category": "pest",
         "created_at": _iso(3)},
    ]
    out = format_for_prompt({"profile": {"name": "M", "crops_sown": ["rice"],
                                          "farm_size_acres": 1}, "snippets": snippets})
    assert "today" in out
    assert "3d ago" in out


def test_incomplete_profile_triggers_collection_nudge():
    out = format_for_prompt({"profile": {}, "snippets": []})
    assert "PROFILE INCOMPLETE" in out
    assert "the farmer's name" in out


def test_nudge_suppressed_after_three_snippets():
    snippets = [
        {"text": f"s{i}", "crop": None, "category": "general", "created_at": _iso()}
        for i in range(3)
    ]
    out = format_for_prompt({"profile": {}, "snippets": snippets})
    assert "PROFILE INCOMPLETE" not in out


def test_malformed_snippet_skipped_not_fatal():
    snippets = [{"text": "no timestamp"}]  # missing created_at
    out = format_for_prompt({"profile": {"name": "M", "crops_sown": ["rice"],
                                          "farm_size_acres": 1}, "snippets": snippets})
    assert "no timestamp" not in out  # skipped silently
    assert "Murugan" not in out       # sanity: unrelated
