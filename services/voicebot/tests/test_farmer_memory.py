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
        "profile": {"taluk": "Vellore", "soil_type": ["red"], "crops_sown": ["rice"]},
        "snippets": [],
    }
    saved = {}
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: existing)
    monkeypatch.setattr(farmer_memory, "_save_raw",
                        lambda fid, d, env=None: saved.update(d))

    upsert_profile("f1", crops_sown=["rice", "banana"], taluk=None)

    assert saved["profile"]["crops_sown"] == ["rice", "banana"]
    # None values must not clobber existing data
    assert saved["profile"]["taluk"] == "Vellore"
    assert saved["profile"]["soil_type"] == ["red"]


def test_env_separates_farmer_data_paths():
    assert farmer_memory._gcs_path("f1", "prod") == "farmers/prod/f1/context.json"
    assert farmer_memory._gcs_path("f1", "demo") == "farmers/demo/f1/context.json"


# ── recent_turns — session-continuity persistence layer ──────────────────────
# The in-process SessionStore (session.py) is wiped by a Cloud Run cold start
# or an app restart; recent_turns is the durable fallback main.py reads to
# recover conversation continuity (see _seed_session_from_recent_turns).

def test_load_context_surfaces_recent_turns(monkeypatch):
    turn = {"role": "user", "text": "hi", "ts": _iso()}
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: {
        "profile": {}, "snippets": [], "recent_turns": [turn],
    })
    ctx = load_context("f1")
    assert ctx["recent_turns"] == [turn]


def test_load_context_defaults_recent_turns_to_empty(monkeypatch):
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: {})
    assert load_context("new-farmer")["recent_turns"] == []


def test_append_recent_turns_persists_both_sides_of_a_turn(monkeypatch):
    saved = {}
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: {})
    monkeypatch.setattr(farmer_memory, "_save_raw",
                        lambda fid, d, env=None: saved.update(d))

    farmer_memory._append_recent_turns("f1", "நெல் எப்படி?", "நன்றாக உள்ளது")

    turns = saved["recent_turns"]
    assert [t["role"] for t in turns] == ["user", "model"]
    assert turns[0]["text"] == "நெல் எப்படி?"
    assert turns[1]["text"] == "நன்றாக உள்ளது"


def test_append_recent_turns_caps_at_max(monkeypatch):
    existing = {"recent_turns": [
        {"role": "user", "text": f"q{i}", "ts": _iso()} for i in range(20)
    ]}
    saved = {}
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: existing)
    monkeypatch.setattr(farmer_memory, "_save_raw",
                        lambda fid, d, env=None: saved.update(d))

    farmer_memory._append_recent_turns("f1", "new question", "new answer")

    assert len(saved["recent_turns"]) == farmer_memory.MAX_RECENT_TURNS
    # newest turn survives the cap; oldest were dropped
    assert saved["recent_turns"][-2]["text"] == "new question"
    assert saved["recent_turns"][-1]["text"] == "new answer"


def test_store_transcript_also_updates_recent_turns(monkeypatch):
    from types import SimpleNamespace

    # De-identification isn't under test here — pass text straight through.
    monkeypatch.setattr(farmer_memory, "deidentify_text", lambda t: (t, True))
    monkeypatch.setattr(
        farmer_memory.storage, "Client",
        lambda: SimpleNamespace(bucket=lambda name: SimpleNamespace(
            blob=lambda path: SimpleNamespace(
                exists=lambda: False, upload_from_string=lambda *a, **k: None))),
    )
    saved = {}
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: {})
    monkeypatch.setattr(farmer_memory, "_save_raw",
                        lambda fid, d, env=None: saved.update(d))

    farmer_memory.store_transcript("f1", "நெல் எப்படி?", "நன்றாக உள்ளது")

    assert len(saved["recent_turns"]) == 2
    assert saved["recent_turns"][0]["text"] == "நெல் எப்படி?"


def test_store_transcript_survives_recent_turns_failure(monkeypatch):
    # The transcript log (the permanent research record) must be written
    # even if the best-effort continuity layer fails for any reason.
    from types import SimpleNamespace

    monkeypatch.setattr(farmer_memory, "deidentify_text", lambda t: (t, True))
    uploaded = {}
    monkeypatch.setattr(
        farmer_memory.storage, "Client",
        lambda: SimpleNamespace(bucket=lambda name: SimpleNamespace(
            blob=lambda path: SimpleNamespace(
                exists=lambda: False,
                upload_from_string=lambda body, **k: uploaded.update(body=body)))),
    )
    def _boom(*a, **k):
        raise RuntimeError("GCS unavailable")
    monkeypatch.setattr(farmer_memory, "_load_raw", _boom)

    farmer_memory.store_transcript("f1", "q", "a")  # must not raise
    assert "query_deidentified" in uploaded["body"]


# ── store_transcript — must discard, never partially store, a turn whose ────
# de-identification was incomplete (the consent form promises ONLY
# de-identified text is ever kept, so a Gemini-unavailable turn must not be
# persisted "as a best effort" with names/locations still in plaintext).

def test_store_transcript_discards_when_query_deidentification_incomplete(monkeypatch):
    from types import SimpleNamespace

    # query fails de-id (regex-only fallback), response succeeds
    monkeypatch.setattr(farmer_memory, "deidentify_text",
                        lambda t: (t, False) if t == "q" else (t, True))
    uploaded = {}
    monkeypatch.setattr(
        farmer_memory.storage, "Client",
        lambda: SimpleNamespace(bucket=lambda name: SimpleNamespace(
            blob=lambda path: SimpleNamespace(
                exists=lambda: False,
                upload_from_string=lambda body, **k: uploaded.update(body=body)))),
    )
    recent_turns_called = []
    monkeypatch.setattr(farmer_memory, "_append_recent_turns",
                        lambda *a, **k: recent_turns_called.append(True))

    farmer_memory.store_transcript("f1", "q", "a")

    assert uploaded == {}  # nothing written to the transcript log
    assert recent_turns_called == []  # nor to recent_turns


def test_store_transcript_discards_when_response_deidentification_incomplete(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(farmer_memory, "deidentify_text",
                        lambda t: (t, False) if t == "a" else (t, True))
    uploaded = {}
    monkeypatch.setattr(
        farmer_memory.storage, "Client",
        lambda: SimpleNamespace(bucket=lambda name: SimpleNamespace(
            blob=lambda path: SimpleNamespace(
                exists=lambda: False,
                upload_from_string=lambda body, **k: uploaded.update(body=body)))),
    )

    farmer_memory.store_transcript("f1", "q", "a")

    assert uploaded == {}


def test_store_transcript_discards_when_deidentify_raises(monkeypatch):
    def _boom(text):
        raise RuntimeError("Gemini unavailable")
    monkeypatch.setattr(farmer_memory, "deidentify_text", _boom)

    farmer_memory.store_transcript("f1", "q", "a")  # must not raise, must not store anything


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
            "taluk": "Vellore",
            "farm_size_acres": 2.5, "soil_type": "red",
            "crops_sown": ["rice", "groundnut"], "livestock": ["goat"],
        },
        "snippets": [],
    }
    out = format_for_prompt(ctx)
    assert "Vellore" in out
    assert "rice, groundnut" in out
    assert "2.5 acres" in out


def test_name_and_village_never_rendered():
    # 2026-08: personalization-by-name was dropped entirely so the model
    # never has the farmer's name to leak into its own generated text; village
    # was dropped in favour of the coarser, non-identifying district field.
    # Even if a caller passes them in (e.g. stale data from before this
    # change), format_for_prompt must never surface them.
    ctx = {
        "profile": {
            "name": "Murugan", "village": "Katpadi", "taluk": "Vellore",
            "crops_sown": ["rice"],
        },
        "snippets": [],
    }
    out = format_for_prompt(ctx)
    assert "Murugan" not in out
    assert "Katpadi" not in out
    assert "Vellore" in out  # taluk still renders


def test_only_last_10_snippets_most_recent_first():
    snippets = [
        {"text": f"fact {i}", "crop": None, "category": "general", "created_at": _iso()}
        for i in range(15)
    ]
    out = format_for_prompt({"profile": {"crops_sown": ["rice"],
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
    out = format_for_prompt({"profile": {"crops_sown": ["rice"],
                                          "farm_size_acres": 1}, "snippets": snippets})
    assert "today" in out
    assert "3d ago" in out


def test_incomplete_profile_triggers_collection_nudge():
    out = format_for_prompt({"profile": {}, "snippets": []})
    assert "PROFILE INCOMPLETE" in out
    assert "which crops they currently grow" in out


def test_nudge_suppressed_after_three_snippets():
    snippets = [
        {"text": f"s{i}", "crop": None, "category": "general", "created_at": _iso()}
        for i in range(3)
    ]
    out = format_for_prompt({"profile": {}, "snippets": snippets})
    assert "PROFILE INCOMPLETE" not in out


def test_malformed_snippet_skipped_not_fatal():
    snippets = [{"text": "no timestamp"}]  # missing created_at
    out = format_for_prompt({"profile": {"crops_sown": ["rice"],
                                          "farm_size_acres": 1}, "snippets": snippets})
    assert "no timestamp" not in out  # skipped silently
    assert "Murugan" not in out       # sanity: unrelated


# ── add_snippet — mechanical exact-duplicate backstop ─────────────────────────
# extract_and_store_facts() asks the LLM not to re-extract a known fact, but
# that's a judgment call, not a guarantee — add_snippet() backstops it with a
# cheap, deterministic exact-text check so an identical restatement can never
# slip through even if the model ignores the instruction.

def test_add_snippet_stores_first_occurrence(monkeypatch):
    saved = {}
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: {})
    monkeypatch.setattr(farmer_memory, "_save_raw",
                        lambda fid, d, env=None: saved.update(d))

    stored = farmer_memory.add_snippet("f1", "Applied urea to groundnut today",
                                       crop="groundnut", category="fertilizer")

    assert stored is True
    assert len(saved["snippets"]) == 1
    assert saved["snippets"][0]["text"] == "Applied urea to groundnut today"


def test_add_snippet_skips_exact_duplicate(monkeypatch):
    existing = {"snippets": [{"text": "Did not irrigate paddy for 3 days",
                              "crop": "paddy", "category": "irrigation",
                              "created_at": _iso()}]}
    saved = {}
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: existing)
    monkeypatch.setattr(farmer_memory, "_save_raw",
                        lambda fid, d, env=None: saved.update(d))

    stored = farmer_memory.add_snippet("f1", "Did not irrigate paddy for 3 days",
                                       crop="paddy", category="irrigation")

    assert stored is False
    assert "snippets" not in saved  # _save_raw never even called


def test_add_snippet_dedup_ignores_case_and_whitespace(monkeypatch):
    # A restatement with different casing/spacing is still the same fact.
    existing = {"snippets": [{"text": "Applied urea to groundnut today",
                              "crop": "groundnut", "category": "fertilizer",
                              "created_at": _iso()}]}
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: existing)
    monkeypatch.setattr(farmer_memory, "_save_raw", lambda fid, d, env=None: None)

    stored = farmer_memory.add_snippet(
        "f1", "  applied   UREA to groundnut   today  ",
        crop="groundnut", category="fertilizer")

    assert stored is False


def test_add_snippet_allows_genuinely_new_fact(monkeypatch):
    existing = {"snippets": [{"text": "Applied urea to groundnut today",
                              "crop": "groundnut", "category": "fertilizer",
                              "created_at": _iso()}]}
    saved = {}
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: existing)
    monkeypatch.setattr(farmer_memory, "_save_raw",
                        lambda fid, d, env=None: saved.update(d))

    stored = farmer_memory.add_snippet("f1", "Yellowing on paddy leaves noticed",
                                       crop="paddy", category="disease")

    assert stored is True
    assert len(saved["snippets"]) == 2


def test_add_snippet_created_at_is_hour_truncated(monkeypatch):
    saved = {}
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: {})
    monkeypatch.setattr(farmer_memory, "_save_raw",
                        lambda fid, d, env=None: saved.update(d))

    farmer_memory.add_snippet("f1", "some fact")

    ts = datetime.fromisoformat(saved["snippets"][0]["created_at"])
    assert ts.minute == 0 and ts.second == 0 and ts.microsecond == 0


# ── extract_and_store_facts — existing snippets fed back for LLM-level dedup ──

def test_extract_and_store_facts_prompt_includes_existing_snippets(monkeypatch):
    existing = {"snippets": [{"text": "Applied urea to groundnut today",
                              "crop": "groundnut", "category": "fertilizer",
                              "created_at": _iso()}]}
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: existing)

    captured = {}
    class _FakeModels:
        def generate_content(self, model, contents, config):
            captured["prompt"] = contents
            from types import SimpleNamespace
            return SimpleNamespace(text="[]")
    class _FakeClient:
        def __init__(self, **kw): self.models = _FakeModels()
    monkeypatch.setattr(farmer_memory.genai, "Client", lambda **kw: _FakeClient())

    farmer_memory.extract_and_store_facts("f1", "இன்னிக்கும் உரம் போட்டேன்", "நல்லது")

    assert "Applied urea to groundnut today" in captured["prompt"]


def test_extract_and_store_facts_prompt_forbids_identity_details(monkeypatch):
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: {})
    captured = {}
    class _FakeModels:
        def generate_content(self, model, contents, config):
            captured["prompt"] = contents
            from types import SimpleNamespace
            return SimpleNamespace(text="[]")
    class _FakeClient:
        def __init__(self, **kw): self.models = _FakeModels()
    monkeypatch.setattr(farmer_memory.genai, "Client", lambda **kw: _FakeClient())

    farmer_memory.extract_and_store_facts("f1", "q", "a")

    assert "Do NOT extract personal identifying details" in captured["prompt"]


# ── extract_and_store_facts — every extracted fact is independently ─────────
# de-identified before storage (query/response are RAW text here, unlike
# store_transcript — a fact must never leak a name/village the LLM happened
# to lift out of the raw conversation despite the prompt instruction above).

def _fake_extraction_client(facts_json: str):
    from types import SimpleNamespace
    class _FakeModels:
        def generate_content(self, model, contents, config):
            return SimpleNamespace(text=facts_json)
    class _FakeClient:
        def __init__(self, **kw): self.models = _FakeModels()
    return lambda **kw: _FakeClient()


def test_extract_and_store_facts_deidentifies_each_fact(monkeypatch):
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: {})
    monkeypatch.setattr(
        farmer_memory.genai, "Client",
        _fake_extraction_client('[{"text": "Farmer name is Selvam", "crop": null, "category": "general"}]'),
    )
    # Simulate deidentify_text redacting the name.
    monkeypatch.setattr(farmer_memory, "deidentify_text",
                        lambda t: (t.replace("Selvam", "[NAME]"), True))
    stored = {}
    monkeypatch.setattr(farmer_memory, "add_snippet",
                        lambda fid, text, crop, category, env=None: stored.update(text=text))

    farmer_memory.extract_and_store_facts("f1", "q", "a")

    assert stored["text"] == "Farmer name is [NAME]"


def test_extract_and_store_facts_discards_fact_when_deidentification_fails(monkeypatch):
    monkeypatch.setattr(farmer_memory, "_load_raw", lambda fid, env=None: {})
    monkeypatch.setattr(
        farmer_memory.genai, "Client",
        _fake_extraction_client('[{"text": "Farmer name is Selvam", "crop": null, "category": "general"}]'),
    )
    monkeypatch.setattr(farmer_memory, "deidentify_text", lambda t: (t, False))
    called = []
    monkeypatch.setattr(farmer_memory, "add_snippet",
                        lambda *a, **k: called.append(True))

    farmer_memory.extract_and_store_facts("f1", "q", "a")

    assert called == []  # fact discarded, never stored
