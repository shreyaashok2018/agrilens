"""Endpoint tests for main.py using FastAPI's TestClient.

STT / LLM / TTS / GCS calls are monkeypatched — these tests exercise routing,
validation, error paths, and response shapes.
"""

import pytest
from fastapi.testclient import TestClient

import main


def _neutralise_side_effects(monkeypatch):
    monkeypatch.setattr(main, "load_context", lambda fid: {"profile": {}, "snippets": []})
    monkeypatch.setattr(main, "format_for_prompt", lambda ctx: "")
    monkeypatch.setattr(main, "generate_response",
                        lambda q, s, farmer_context="": f"பதில்: {q}")
    monkeypatch.setattr(main, "deidentify_audio", lambda b: (b"", False))
    monkeypatch.setattr(main, "store_audio", lambda *a, **k: None)
    monkeypatch.setattr(main, "store_transcript", lambda *a, **k: None)
    monkeypatch.setattr(main, "extract_and_store_facts", lambda *a, **k: None)
    monkeypatch.setattr(main, "_background_audio_pipeline", lambda *a, **k: None)


@pytest.fixture
def client(monkeypatch):
    """Authenticated client — token verification stubbed to return uid 'f1'."""
    _neutralise_side_effects(monkeypatch)
    main.app.dependency_overrides[main.verify_uid] = lambda: "f1"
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
    monkeypatch.setattr(main, "transcribe_audio", lambda b: "நெல் எப்படி?")
    r = _post_voice(client)
    body = r.json()
    assert body["stt_error"] is False
    assert body["transcript"] == "நெல் எப்படி?"
    assert body["response"]


def test_voice_stt_failure_returns_tamil_error(client, monkeypatch):
    monkeypatch.setattr(main, "transcribe_audio", lambda b: "")
    r = _post_voice(client, language="ta")
    body = r.json()
    assert body["stt_error"] is True
    assert "மன்னிக்கவும்" in body["response"]


def test_voice_stt_failure_returns_english_error_for_en(client, monkeypatch):
    monkeypatch.setattr(main, "transcribe_audio", lambda b: "")
    r = _post_voice(client, language="en")
    assert "Sorry" in r.json()["response"]


def test_voice_preserves_client_session_id(client, monkeypatch):
    monkeypatch.setattr(main, "transcribe_audio", lambda b: "வணக்கம்")
    r = _post_voice(client, session_id="abc-123")
    assert r.json()["session_id"] == "abc-123"


def test_voice_returns_session_header(client, monkeypatch):
    # Regression test for the session-continuity bug: the header is how the
    # Flutter app learns the session id, so it MUST be set on every response.
    monkeypatch.setattr(main, "transcribe_audio", lambda b: "வணக்கம்")
    r = _post_voice(client)
    assert "x-session-id" in r.headers


def test_text_returns_session_header(client):
    r = client.post("/text", json={"query": "hi"})
    assert r.headers["x-session-id"] == r.json()["session_id"]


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
    monkeypatch.setattr(main, "_move_gcs_folder", lambda fid: 0)
    r = client.post("/delete_account", json={"farmer_id": "victim-uid"})
    assert r.status_code == 403


def test_health_needs_no_auth(unauthenticated_client):
    assert unauthenticated_client.get("/health").status_code == 200


# ── /tts ──────────────────────────────────────────────────────────────────────

def test_tts_empty_text_rejected(client):
    assert client.post("/tts", json={"text": "  "}).status_code == 400


def test_tts_returns_mp3(client, monkeypatch):
    monkeypatch.setattr(main, "synthesize_speech", lambda t: b"ID3fakemp3")
    r = client.post("/tts", json={"text": "வணக்கம்"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/mpeg"
    assert r.content == b"ID3fakemp3"


def test_tts_engine_failure_is_500(client, monkeypatch):
    monkeypatch.setattr(main, "synthesize_speech", lambda t: b"")
    assert client.post("/tts", json={"text": "hi"}).status_code == 500


# ── /profile ──────────────────────────────────────────────────────────────────

def test_profile_update_calls_upsert(client, monkeypatch):
    calls = {}
    monkeypatch.setattr(main, "upsert_profile",
                        lambda fid, **kw: calls.update({"fid": fid, **kw}))
    r = client.post("/profile", json={
        "farmer_id": "f1", "name": "Murugan", "crops_sown": ["rice"],
    })
    assert r.status_code == 200
    assert calls == {"fid": "f1", "name": "Murugan", "crops_sown": ["rice"]}
    assert set(r.json()["updated_fields"]) == {"name", "crops_sown"}


def test_profile_no_fields_rejected(client):
    r = client.post("/profile", json={"farmer_id": "f1"})
    assert r.status_code == 400


# ── /delete_account ───────────────────────────────────────────────────────────

def test_delete_requires_farmer_id_in_dev_mode(monkeypatch):
    # In dev mode (REQUIRE_AUTH=0 → uid "") there is no token uid to fall back
    # on, so an empty farmer_id must be rejected.
    _neutralise_side_effects(monkeypatch)
    main.app.dependency_overrides[main.verify_uid] = lambda: ""
    try:
        c = TestClient(main.app)
        assert c.post("/delete_account", json={"farmer_id": ""}).status_code == 400
    finally:
        main.app.dependency_overrides.clear()


def test_empty_farmer_id_falls_back_to_token_uid(client, monkeypatch):
    # Authenticated as f1 with no farmer_id in the request → acts on f1's data.
    moved = {}
    monkeypatch.setattr(main, "_move_gcs_folder", lambda fid: moved.update(fid=fid) or 3)
    r = client.post("/delete_account", json={"farmer_id": ""})
    assert r.status_code == 200
    assert moved["fid"] == "f1"


def test_delete_moves_blobs_and_reports_count(client, monkeypatch):
    monkeypatch.setattr(main, "_move_gcs_folder", lambda fid: 7)
    r = client.post("/delete_account", json={"farmer_id": "f1"})
    assert r.status_code == 200
    assert r.json()["blobs_moved"] == 7


def test_delete_gcs_failure_still_returns_ok(client, monkeypatch):
    # Design decision: GCS failure must not block client-side auth/Firestore deletion
    def boom(fid):
        raise RuntimeError("gcs down")
    monkeypatch.setattr(main, "_move_gcs_folder", boom)
    r = client.post("/delete_account", json={"farmer_id": "f1"})
    assert r.status_code == 200
    assert r.json()["blobs_moved"] == 0
