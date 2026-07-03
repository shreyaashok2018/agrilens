"""Tests for session — in-memory session store, history trimming, expiry."""

import time

from session import MAX_HISTORY_TURNS, SESSION_TTL_SECONDS, SessionStore


def test_get_or_create_returns_same_session():
    store = SessionStore()
    a = store.get_or_create("s1")
    b = store.get_or_create("s1")
    assert a is b


def test_distinct_ids_get_distinct_sessions():
    store = SessionStore()
    assert store.get_or_create("s1") is not store.get_or_create("s2")


def test_save_trims_history_to_max_turns():
    store = SessionStore()
    s = store.get_or_create("s1")
    # 20 turns = 40 entries; cap is MAX_HISTORY_TURNS complete turns
    for i in range(20):
        s.history.append({"role": "user", "parts": [{"text": f"q{i}"}]})
        s.history.append({"role": "model", "parts": [{"text": f"a{i}"}]})
    store.save(s)
    assert len(s.history) == MAX_HISTORY_TURNS * 2
    # Oldest dropped, newest kept
    assert s.history[-1]["parts"][0]["text"] == "a19"


def test_clear_removes_session():
    store = SessionStore()
    store.get_or_create("s1")
    store.clear("s1")
    assert "s1" not in store._sessions


def test_cleanup_expires_idle_sessions():
    store = SessionStore()
    s = store.get_or_create("stale")
    fresh = store.get_or_create("fresh")
    s.last_active = time.monotonic() - SESSION_TTL_SECONDS - 1
    store._cleanup()
    assert "stale" not in store._sessions
    assert "fresh" in store._sessions
    assert fresh.session_id == "fresh"
