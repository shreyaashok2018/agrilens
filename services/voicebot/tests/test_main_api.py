"""Endpoint tests for main.py using FastAPI's TestClient.

STT / LLM / TTS / GCS calls are monkeypatched — these tests exercise routing,
validation, error paths, and response shapes.
"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import main
from stt import SttResult


def _stt(text: str, winner_lang: str = "ta", ta: float = 0.9, en: float = 0.1):
    """Build a fake transcribe_audio_detailed() return for tests."""
    return lambda *a, **k: SttResult(text=text, winner_lang=winner_lang,
                                     ta_confidence=ta, en_confidence=en)


def _neutralise_side_effects(monkeypatch):
    monkeypatch.setattr(main, "load_context", lambda fid, env=None: {"profile": {}, "snippets": []})
    monkeypatch.setattr(main, "format_for_prompt", lambda ctx: "")
    monkeypatch.setattr(main, "generate_response",
                        lambda q, s, farmer_context="", language="ta": f"பதில்: {q}")
    monkeypatch.setattr(main, "store_transcript", lambda *a, **k: None)
    monkeypatch.setattr(main, "extract_and_store_facts", lambda *a, **k: None)
    monkeypatch.setattr(main, "_background_text_pipeline", lambda *a, **k: None)
    # Prefetch would hit weather + GCS — endpoints under test just need a string
    monkeypatch.setattr(main, "build_prefetch_context", lambda crops, livestock: "")
    monkeypatch.setattr(main, "invalidate_farmer_cache", lambda fid, env=None: None)
    # Metrics land in GCS in production — capture instead
    recorded: list = []
    monkeypatch.setattr(main, "record_metrics",
                        lambda kind, **kw: recorded.append({"kind": kind, **kw}))
    main._test_recorded_metrics = recorded  # accessible to individual tests
    # Translation needs Gemini — identity by default; tests override to
    # exercise the translated path.
    monkeypatch.setattr(main, "maybe_translate", lambda text, lang: (text, False))


@pytest.fixture
def client(monkeypatch):
    """Authenticated client — token verification stubbed to return uid 'f1'."""
    _neutralise_side_effects(monkeypatch)
    main.app.dependency_overrides[main.verify_uid] = lambda: main.AuthContext(uid="f1")
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


@pytest.fixture
def unauthenticated_client(monkeypatch):
    """Client with REAL auth dependency — used to test 401/403 behaviour."""
    _neutralise_side_effects(monkeypatch)
    main.app.dependency_overrides.clear()
    return TestClient(main.app)


# ── /health ───────────────────────────────────────────────────────────────────

def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


# ── /text ─────────────────────────────────────────────────────────────────────

def test_text_generates_session_id_when_missing(client):
    r = client.post("/text", json={"query": "நெல் நிலை?"})
    assert r.status_code == 200
    body = r.json()
    assert body["response"].startswith("பதில்")
    assert len(body["session_id"]) == 36  # a fresh UUID


def test_text_echoes_provided_session_id(client):
    r = client.post("/text", json={"query": "hi", "session_id": "my-session-1"})
    assert r.json()["session_id"] == "my-session-1"


def test_text_missing_query_is_422(client):
    assert client.post("/text", json={}).status_code == 422


# ── /voice ────────────────────────────────────────────────────────────────────

def _post_voice(client, audio=b"RIFF" + b"\x00" * 64, **fields):
    return client.post(
        "/voice",
        files={"audio": ("rec.wav", audio, "audio/wav")},
        data={"farmer_id": "f1", "language": "ta", **fields},
    )


def test_voice_empty_audio_rejected(client):
    r = _post_voice(client, audio=b"")
    assert r.status_code == 400


def test_voice_success_path(client, monkeypatch):
    monkeypatch.setattr(main, "transcribe_audio_detailed", _stt("நெல் எப்படி?"))
    r = _post_voice(client)
    body = r.json()
    assert body["stt_error"] is False
    assert body["transcript"] == "நெல் எப்படி?"
    assert body["response"]


def test_voice_stt_failure_returns_tamil_error(client, monkeypatch):
    monkeypatch.setattr(main, "transcribe_audio_detailed", _stt("", winner_lang=""))
    r = _post_voice(client, language="ta")
    body = r.json()
    assert body["stt_error"] is True
    assert "மன்னிக்கவும்" in body["response"]


def test_voice_stt_failure_returns_english_error_for_en(client, monkeypatch):
    monkeypatch.setattr(main, "transcribe_audio_detailed", _stt("", winner_lang=""))
    r = _post_voice(client, language="en")
    assert "Sorry" in r.json()["response"]


def test_voice_preserves_client_session_id(client, monkeypatch):
    monkeypatch.setattr(main, "transcribe_audio_detailed", _stt("வணக்கம்"))
    r = _post_voice(client, session_id="abc-123")
    assert r.json()["session_id"] == "abc-123"


def test_voice_returns_session_header(client, monkeypatch):
    # Regression test for the session-continuity bug: the header is how the
    # Flutter app learns the session id, so it MUST be set on every response.
    monkeypatch.setattr(main, "transcribe_audio_detailed", _stt("வணக்கம்"))
    r = _post_voice(client)
    assert "x-session-id" in r.headers


def test_text_returns_session_header(client):
    r = client.post("/text", json={"query": "hi"})
    assert r.headers["x-session-id"] == r.json()["session_id"]


# ── Session continuity across a cold start (recent_turns seeding) ────────────

def _capture_history(monkeypatch):
    """Replaces generate_response with one that records session.history as
    the LLM would have seen it, instead of actually calling an LLM."""
    seen: dict = {}
    def _fake(q, s, farmer_context="", language="ta"):
        seen["history"] = list(s.history)
        return f"பதில்: {q}"
    monkeypatch.setattr(main, "generate_response", _fake)
    return seen


def test_voice_seeds_session_from_recent_turns_after_cold_start(client, monkeypatch):
    # Simulates a Cloud Run cold start: the in-memory SessionStore has
    # nothing for this session_id (fresh SessionStore, like a new instance),
    # but the farmer's persisted recent_turns should recover continuity.
    from session import SessionStore
    monkeypatch.setattr(main, "store", SessionStore())
    now = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(main, "load_context", lambda fid, env=None: {
        "profile": {}, "snippets": [],
        "recent_turns": [
            {"role": "user",  "text": "நெல் எப்படி இருக்கு?", "ts": now},
            {"role": "model", "text": "நெல் நன்றாக இருக்கு",   "ts": now},
        ],
    })
    seen = _capture_history(monkeypatch)
    monkeypatch.setattr(main, "transcribe_audio_detailed", _stt("இன்னும் என்ன செய்யணும்?"))

    r = _post_voice(client, session_id="cold-start-recovery")
    assert r.status_code == 200
    assert len(seen["history"]) == 2
    assert seen["history"][0]["parts"][0]["text"] == "நெல் எப்படி இருக்கு?"


def test_voice_does_not_seed_stale_recent_turns(client, monkeypatch):
    # Turns older than the continuity window must NOT be resurrected — after
    # a long gap, a clean session is the correct behaviour. 5h is clearly
    # outside RECENT_TURNS_MAX_AGE_HOURS (1h + 1h quantization buffer = 2h) —
    # not a boundary value, so this can't flake on execution timing.
    from session import SessionStore
    monkeypatch.setattr(main, "store", SessionStore())
    stale = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
    monkeypatch.setattr(main, "load_context", lambda fid, env=None: {
        "profile": {}, "snippets": [],
        "recent_turns": [{"role": "user",  "text": "old topic", "ts": stale},
                          {"role": "model", "text": "old reply", "ts": stale}],
    })
    seen = _capture_history(monkeypatch)
    monkeypatch.setattr(main, "transcribe_audio_detailed", _stt("hi"))

    _post_voice(client, session_id="stale-recovery-attempt")
    assert seen["history"] == []


def test_voice_live_session_history_is_never_overwritten_by_recent_turns(client, monkeypatch):
    # A session that's still alive in memory (normal continuation, no cold
    # start) must keep using its own history — recent_turns must never
    # clobber a live, non-empty in-memory session.
    from session import SessionStore
    fresh_store = SessionStore()
    monkeypatch.setattr(main, "store", fresh_store)
    live = fresh_store.get_or_create("still-live-session")
    live.history = [{"role": "user", "parts": [{"text": "LIVE Q"}]},
                     {"role": "model", "parts": [{"text": "LIVE A"}]}]
    monkeypatch.setattr(main, "load_context", lambda fid, env=None: {
        "profile": {}, "snippets": [],
        "recent_turns": [{"role": "user", "text": "SHOULD NOT APPEAR",
                          "ts": datetime.now(timezone.utc).isoformat()}],
    })
    seen = _capture_history(monkeypatch)
    monkeypatch.setattr(main, "transcribe_audio_detailed", _stt("hi"))

    _post_voice(client, session_id="still-live-session")
    assert seen["history"][0]["parts"][0]["text"] == "LIVE Q"


# ── Authentication ────────────────────────────────────────────────────────────

def test_missing_token_is_401(unauthenticated_client):
    r = unauthenticated_client.post("/text", json={"query": "hi"})
    assert r.status_code == 401


def test_garbage_token_is_401(unauthenticated_client, monkeypatch):
    monkeypatch.setattr(
        main.google_id_token, "verify_firebase_token",
        lambda *a, **k: (_ for _ in ()).throw(ValueError("bad token")),
    )
    r = unauthenticated_client.post(
        "/text", json={"query": "hi"},
        headers={"Authorization": "Bearer not-a-real-token"},
    )
    assert r.status_code == 401


def test_valid_token_uid_is_used(unauthenticated_client, monkeypatch):
    monkeypatch.setattr(
        main.google_id_token, "verify_firebase_token",
        lambda *a, **k: {"sub": "farmer-42"},
    )
    r = unauthenticated_client.post(
        "/text", json={"query": "hi", "farmer_id": "farmer-42"},
        headers={"Authorization": "Bearer good-token"},
    )
    assert r.status_code == 200


def test_mismatched_farmer_id_is_403(client):
    # client is authenticated as uid "f1" — acting on another farmer is forbidden
    r = client.post("/text", json={"query": "hi", "farmer_id": "someone-else"})
    assert r.status_code == 403


def test_cannot_delete_another_farmers_account(client, monkeypatch):
    monkeypatch.setattr(main, "_move_gcs_folder", lambda fid, env=None: 0)
    r = client.post("/delete_account", json={"farmer_id": "victim-uid"})
    assert r.status_code == 403


def test_health_needs_no_auth(unauthenticated_client):
    assert unauthenticated_client.get("/health").status_code == 200


# ── /tts ──────────────────────────────────────────────────────────────────────

def test_tts_empty_text_rejected(client):
    assert client.post("/tts", json={"text": "  "}).status_code == 400


def test_tts_returns_mp3(client, monkeypatch):
    monkeypatch.setattr(main, "synthesize_speech",
                        lambda t, language="ta": (b"ID3fakemp3", "audio/mpeg", "edge"))
    r = client.post("/tts", json={"text": "வணக்கம்"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/mpeg"
    assert r.content == b"ID3fakemp3"


def test_tts_mime_passthrough(client, monkeypatch):
    # The endpoint must forward whatever mime the engine produced
    monkeypatch.setattr(main, "synthesize_speech",
                        lambda t, language="ta": (b"RIFFfake", "audio/wav", "edge"))
    r = client.post("/tts", json={"text": "வணக்கம்"})
    assert r.headers["content-type"] == "audio/wav"


def test_tts_engine_failure_is_500(client, monkeypatch):
    monkeypatch.setattr(main, "synthesize_speech",
                        lambda t, language="ta": (b"", "", "google"))
    assert client.post("/tts", json={"text": "hi"}).status_code == 500


def test_tts_records_metrics(client, monkeypatch):
    monkeypatch.setattr(main, "synthesize_speech",
                        lambda t, language="ta": (b"ID3x", "audio/mpeg", "edge"))
    client.post("/tts", json={"text": "வணக்கம்"})
    rec = main._test_recorded_metrics[-1]
    assert rec["kind"] == "tts"
    assert rec["engine"] == "edge"
    assert rec["tts_ms"] >= 0


# ── Technical metrics (research-paper stats) ──────────────────────────────────

def test_text_response_includes_timings_and_usage(client):
    r = client.post("/text", json={"query": "நெல் நிலை?"})
    body = r.json()
    assert body["timings_ms"]["llm_ms"] >= 0
    assert "input_tokens" in body["usage"]
    assert "tools_called" in body["usage"]


def test_text_turn_recorded_to_metrics_log(client):
    client.post("/text", json={"query": "hello", "language": "en"})
    rec = main._test_recorded_metrics[-1]
    assert rec["kind"] == "text"
    assert rec["language"] == "en"
    assert rec["query_chars"] == 5
    assert rec["llm_ms"] >= 0
    # farmer id must never be logged raw — only the short hash
    assert rec["farmer"] != "f1" and len(rec["farmer"]) == 12


def test_voice_turn_recorded_with_stage_timings(client, monkeypatch):
    monkeypatch.setattr(main, "transcribe_audio_detailed", _stt("வணக்கம்"))
    r = _post_voice(client)
    assert r.json()["timings_ms"]["stt_ms"] >= 0
    rec = main._test_recorded_metrics[-1]
    assert rec["kind"] == "voice"
    assert {"stt_ms", "llm_ms", "total_ms"} <= set(rec)


def test_voice_turn_records_stt_winner_and_confidences(client, monkeypatch):
    # New: which language pass won + both confidences, so the paper can
    # quantify how often farmers code-switch relative to their app language.
    monkeypatch.setattr(main, "transcribe_audio_detailed",
                        _stt("what to do", winner_lang="en", ta=0.4, en=0.95))
    _post_voice(client, language="ta")
    rec = main._test_recorded_metrics[-1]
    assert rec["stt_winner_lang"] == "en"
    assert rec["stt_ta_confidence"] == 0.4
    assert rec["stt_en_confidence"] == 0.95


def test_stt_failure_is_recorded(client, monkeypatch):
    monkeypatch.setattr(main, "transcribe_audio_detailed", _stt("", winner_lang=""))
    _post_voice(client)
    rec = main._test_recorded_metrics[-1]
    assert rec["stt_failed"] is True
    assert rec["stt_winner_lang"] == ""


def test_stt_failure_metrics_respect_demo_routing(client, monkeypatch):
    # Regression: this call site was missing force_demo=auth.is_demo, so every
    # STT-failure metric from a demo/team-tester account was silently written
    # to metrics/prod/ instead of metrics/demo/ (Cloud Run always sets
    # K_SERVICE, so APP_ENV defaults to "prod" wherever force_demo isn't
    # explicitly passed) — contaminating real farmer data with test noise.
    # `client` authenticates as a usernameless uid, which AuthContext.is_demo
    # treats as demo, so force_demo must come through as True here.
    monkeypatch.setattr(main, "transcribe_audio_detailed", _stt("", winner_lang=""))
    _post_voice(client)
    rec = main._test_recorded_metrics[-1]
    assert rec["force_demo"] is True


def test_responses_report_active_model(client, monkeypatch):
    monkeypatch.setattr(main, "active_model_name", lambda: "llama-3.1-8b")
    r = client.post("/text", json={"query": "hi"})
    assert r.json()["model"] == "llama-3.1-8b"
    assert r.headers["x-model"] == "llama-3.1-8b"


# ── /profile ──────────────────────────────────────────────────────────────────

def test_profile_update_calls_upsert(client, monkeypatch):
    calls = {}
    monkeypatch.setattr(main, "upsert_profile",
                        lambda fid, **kw: calls.update({"fid": fid, **kw}))
    r = client.post("/profile", json={
        "farmer_id": "f1", "taluk": "Vellore", "crops_sown": ["rice"],
    })
    assert r.status_code == 200
    # env is threaded through so profile data lands in the right GCS tree
    assert calls == {"fid": "f1", "env": "demo", "taluk": "Vellore",
                     "crops_sown": ["rice"]}
    assert set(r.json()["updated_fields"]) == {"taluk", "crops_sown"}


def test_profile_no_fields_rejected(client):
    r = client.post("/profile", json={"farmer_id": "f1"})
    assert r.status_code == 400


def test_profile_name_and_village_never_reach_backend(client, monkeypatch):
    # 2026-08: ProfileUpdate no longer has name/village fields at all — an
    # app build that still sends them (old cache, in-flight update) must not
    # leak them through. Pydantic silently drops unknown fields, so they
    # should never appear in what's passed to upsert_profile.
    calls = {}
    monkeypatch.setattr(main, "upsert_profile",
                        lambda fid, **kw: calls.update({"fid": fid, **kw}))
    r = client.post("/profile", json={
        "farmer_id": "f1", "name": "Murugan", "village": "Katpadi",
        "crops_sown": ["rice"],
    })
    assert r.status_code == 200
    assert "name" not in calls
    assert "village" not in calls
    assert calls["crops_sown"] == ["rice"]


# ── /advisories ───────────────────────────────────────────────────────────────

def test_advisories_returns_bundle(client, monkeypatch):
    captured = {}

    def _bundle(crops):
        captured["crops"] = crops
        return {
            "weather": {"current": {"temperature_c": 33}},
            "market_prices": [],
            "bulletin": {"bulletin_date": "2026-07-01", "crop_advisories": []},
            "contacts": {"kvk_contact": "KVK Vellore — 0416-2209560"},
        }

    monkeypatch.setattr(main, "get_advisory_bundle", _bundle)
    monkeypatch.setattr(main, "load_context",
                        lambda fid, env=None: {"profile": {"crops_sown": ["rice"]}, "snippets": []})
    r = client.get("/advisories")
    assert r.status_code == 200
    assert r.json()["bulletin"]["bulletin_date"] == "2026-07-01"
    assert captured["crops"] == ["rice"]  # farmer's crops drive the price lookups


def test_advisories_requires_auth(unauthenticated_client):
    assert unauthenticated_client.get("/advisories").status_code == 401


# ── /delete_account ───────────────────────────────────────────────────────────

def test_delete_requires_farmer_id_in_dev_mode(monkeypatch):
    # In dev mode (REQUIRE_AUTH=0 → uid "") there is no token uid to fall back
    # on, so an empty farmer_id must be rejected.
    _neutralise_side_effects(monkeypatch)
    main.app.dependency_overrides[main.verify_uid] = lambda: main.AuthContext(uid="")
    try:
        c = TestClient(main.app)
        assert c.post("/delete_account", json={"farmer_id": ""}).status_code == 400
    finally:
        main.app.dependency_overrides.clear()


def test_empty_farmer_id_falls_back_to_token_uid(client, monkeypatch):
    # Authenticated as f1 with no farmer_id in the request → acts on f1's data.
    moved = {}
    monkeypatch.setattr(main, "_move_gcs_folder", lambda fid, env=None: moved.update(fid=fid) or 3)
    r = client.post("/delete_account", json={"farmer_id": ""})
    assert r.status_code == 200
    assert moved["fid"] == "f1"


def test_delete_moves_blobs_and_reports_count(client, monkeypatch):
    monkeypatch.setattr(main, "_move_gcs_folder", lambda fid, env=None: 7)
    r = client.post("/delete_account", json={"farmer_id": "f1"})
    assert r.status_code == 200
    assert r.json()["blobs_moved"] == 7


def test_delete_gcs_failure_still_returns_ok(client, monkeypatch):
    # Design decision: GCS failure must not block client-side auth/Firestore deletion
    def boom(fid, env=None):
        raise RuntimeError("gcs down")
    monkeypatch.setattr(main, "_move_gcs_folder", boom)
    r = client.post("/delete_account", json={"farmer_id": "f1"})
    assert r.status_code == 200
    assert r.json()["blobs_moved"] == 0


def test_team_username_metrics_routed_to_demo(monkeypatch):
    # A team tester (username in DEMO_USERNAMES) hitting PRODUCTION must have
    # their metrics forced to the demo bucket — field data stays farmers-only.
    import metrics_log
    monkeypatch.setattr(metrics_log, "DEMO_USERNAMES", {"shreya"})
    _neutralise_side_effects(monkeypatch)
    main.app.dependency_overrides[main.verify_uid] = \
        lambda: main.AuthContext(uid="f1", username="shreya")
    try:
        c = TestClient(main.app)
        c.post("/text", json={"query": "hi"})
    finally:
        main.app.dependency_overrides.clear()
    rec = main._test_recorded_metrics[-1]
    assert rec["force_demo"] is True


def test_farmer_username_metrics_stay_prod(monkeypatch):
    import metrics_log
    monkeypatch.setattr(metrics_log, "DEMO_USERNAMES", {"shreya"})
    _neutralise_side_effects(monkeypatch)
    main.app.dependency_overrides[main.verify_uid] = \
        lambda: main.AuthContext(uid="f1", username="some_farmer")
    try:
        c = TestClient(main.app)
        c.post("/text", json={"query": "hi"})
    finally:
        main.app.dependency_overrides.clear()
    assert main._test_recorded_metrics[-1]["force_demo"] is False


# ── /app_events (UI telemetry) ────────────────────────────────────────────────

def test_app_events_recorded_as_batch(client, monkeypatch):
    batches = []
    monkeypatch.setattr(main, "record_metrics_batch",
                        lambda kind, entries, force_demo: batches.append(
                            (kind, entries, force_demo)))
    r = client.post("/app_events", json={"events": [
        {"name": "voice_turn", "ms": 4200, "tag": "ok"},
        {"name": "tts_replay"},
        {"name": "onboarding_done", "ms": 95000, "n": 3},
    ]})
    assert r.status_code == 200
    assert r.json()["recorded"] == 3
    kind, entries, force_demo = batches[0]
    assert kind == "app"
    assert entries[0]["event"] == "voice_turn" and entries[0]["ms"] == 4200
    assert entries[2]["n"] == 3
    # uid is hashed, never raw
    assert entries[0]["farmer"] != "f1" and len(entries[0]["farmer"]) == 12


def test_app_events_batch_capped(client, monkeypatch):
    monkeypatch.setattr(main, "record_metrics_batch", lambda *a, **k: None)
    r = client.post("/app_events",
                    json={"events": [{"name": "x"}] * 51})
    assert r.status_code == 400


def test_app_events_require_auth(unauthenticated_client):
    r = unauthenticated_client.post("/app_events", json={"events": []})
    assert r.status_code == 401


def test_tts_translates_on_language_mismatch(client, monkeypatch):
    # Tamil bubble replayed with the toggle on English → backend translates,
    # speaks the translation, and reports it in X-Spoken-Text (base64).
    import base64
    monkeypatch.setattr(main, "maybe_translate",
                        lambda text, lang: ("Water your paddy field today.", True))
    spoken = {}
    monkeypatch.setattr(main, "synthesize_speech",
                        lambda t, language="ta": spoken.update(text=t) or
                        (b"WAVDATA", "audio/wav", "gemini"))
    r = client.post("/tts", json={"text": "நெல் வயலுக்கு தண்ணீர்", "language": "en"})
    assert r.status_code == 200
    assert spoken["text"] == "Water your paddy field today."   # speaks the translation
    decoded = base64.b64decode(r.headers["x-spoken-text"]).decode("utf-8")
    assert decoded == "Water your paddy field today."
    assert main._test_recorded_metrics[-1]["translated"] is True


def test_tts_no_header_when_not_translated(client, monkeypatch):
    monkeypatch.setattr(main, "synthesize_speech",
                        lambda t, language="ta": (b"WAV", "audio/wav", "gemini"))
    r = client.post("/tts", json={"text": "வணக்கம்", "language": "ta"})
    assert "x-spoken-text" not in r.headers
