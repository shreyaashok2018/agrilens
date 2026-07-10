"""Tests for farmer_memory — context loading, profile merge, prompt formatting."""

from datetime import datetime, timedelta, timezone

import pytest

import farmer_memory
from farmer_memory import format_for_prompt, load_context, upsert_profile


def _iso(days_ago: int = 0) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


# ── load_context + 60s cache ──────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _fresh_cache():
    farmer_memory._CONTEXT_CACHE.clear()
    yield
    farmer_memory._CONTEXT_CACHE.clear()


def test_load_context_defaults_for_new_farmer(monkeypatch):
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: {})
    ctx = load_context("new-farmer")
    assert ctx["profile"]["district"] == "Vellore"
    assert ctx["snippets"] == []


def test_load_context_cached_within_ttl(monkeypatch):
    calls = {"n": 0}

    def _raw(fid, env=None):
        calls["n"] += 1
        return {"profile": {"name": "M"}, "snippets": []}

    monkeypatch.setattr(farmer_memory, "_load_raw", _raw)
    load_context("f1")
    load_context("f1")
    assert calls["n"] == 1  # second call served from cache, no GCS read


def test_invalidate_forces_refetch(monkeypatch):
    calls = {"n": 0}

    def _raw(fid, env=None):
        calls["n"] += 1
        return {"profile": {"name": "M"}, "snippets": []}

    monkeypatch.setattr(farmer_memory, "_load_raw", _raw)
    load_context("f1")
    farmer_memory.invalidate_farmer_cache("f1")
    load_context("f1")
    assert calls["n"] == 2


def test_cached_context_is_not_shared_mutable_state(monkeypatch):
    monkeypatch.setattr(
        farmer_memory, "_load_raw",
        lambda fid, env=None: {"profile": {"name": "M"}, "snippets": [{"text": "s"}]},
    )
    first = load_context("f1")
    first["snippets"].append({"text": "INJECTED"})
    first["profile"]["name"] = "TAMPERED"
    second = load_context("f1")
    # A caller mutating its copy must not corrupt the cache for the next turn
    assert len(second["snippets"]) == 1
    assert second["profile"]["name"] == "M"


# ── upsert_profile ────────────────────────────────────────────────────────────

def test_upsert_merges_only_provided_fields(monkeypatch):
    existing = {
        "profile": {"name": "Murugan", "village": "Katpadi", "crops_sown": ["rice"]},
        "snippets": [],
    }
    saved = {}
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: existing)
    monkeypatch.setattr(farmer_memory, "_save_raw",
                        lambda fid, d, env=None: saved.update(d))

    upsert_profile("f1", crops_sown=["rice", "banana"], name=None)

    assert saved["profile"]["crops_sown"] == ["rice", "banana"]
    # None values must not clobber existing data
    assert saved["profile"]["name"] == "Murugan"
    assert saved["profile"]["village"] == "Katpadi"


# ── store_audio ───────────────────────────────────────────────────────────────

def test_each_turn_gets_a_distinct_audio_file(monkeypatch):
    # Regression: filenames were just {session_id}.wav, so every turn in a
    # conversation overwrote the previous recording — one file per session.
    from types import SimpleNamespace

    stored_paths = []

    class _FakeBucket:
        def blob(self, path):
            stored_paths.append(path)
            return SimpleNamespace(upload_from_string=lambda *a, **k: None)

    monkeypatch.setattr(
        farmer_memory.storage, "Client",
        lambda: SimpleNamespace(bucket=lambda name: _FakeBucket()),
    )

    farmer_memory.store_audio("f1", b"RIFFfake", "session-abc")
    farmer_memory.store_audio("f1", b"RIFFfake", "session-abc")

    assert len(stored_paths) == 2
    assert stored_paths[0] != stored_paths[1]          # no overwrite
    assert all("session-abc" in p for p in stored_paths)  # still greppable by session
    assert all(p.endswith(".wav") for p in stored_paths)
    # local test process has no K_SERVICE → data goes to the demo tree
    assert all(p.startswith("farmers/demo/f1/audio/") for p in stored_paths)


def test_env_separates_farmer_data_paths():
    assert farmer_memory._gcs_path("f1", "prod") == "farmers/prod/f1/context.json"
    assert farmer_memory._gcs_path("f1", "demo") == "farmers/demo/f1/context.json"


def test_cache_is_env_scoped(monkeypatch):
    # The same uid read under prod and demo must not share cache entries
    seen = []
    monkeypatch.setattr(farmer_memory, "_load_raw",
                        lambda fid, env=None: seen.append(env) or {})
    load_context("f1", "prod")
    load_context("f1", "demo")
    assert seen == ["prod", "demo"]   # second call was NOT served from cache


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
