"""Tests for metrics_log — env separation, privacy, safe single-file append."""

import json
from types import SimpleNamespace

import pytest

import metrics_log
from metrics_log import farmer_hash


@pytest.fixture(autouse=True)
def _no_retry_sleep(monkeypatch):
    monkeypatch.setattr(metrics_log.time, "sleep", lambda s: None)


def test_farmer_hash_is_short_and_stable():
    h = farmer_hash("some-firebase-uid")
    assert len(h) == 12
    assert h == farmer_hash("some-firebase-uid")   # deterministic
    assert h != farmer_hash("another-uid")
    assert "some" not in h                          # not reversible/recognisable
    assert farmer_hash("") == ""


class _FakeBlob:
    """In-memory blob that enforces GCS generation preconditions."""

    def __init__(self, store, path):
        self.store = store
        self.path = path

    def exists(self):
        return self.path in self.store

    def reload(self):
        pass

    @property
    def generation(self):
        return self.store[self.path]["gen"]

    def download_as_text(self):
        return self.store[self.path]["content"]

    def upload_from_string(self, content, content_type="", if_generation_match=None):
        current = self.store.get(self.path)
        current_gen = current["gen"] if current else 0
        if if_generation_match is not None and if_generation_match != current_gen:
            raise RuntimeError("412 precondition failed")  # what GCS raises
        self.store[self.path] = {"content": content, "gen": current_gen + 1}


def _fake_gcs(monkeypatch):
    store: dict = {}
    monkeypatch.setattr(
        metrics_log.storage, "Client",
        lambda: SimpleNamespace(
            bucket=lambda name: SimpleNamespace(
                blob=lambda p: _FakeBlob(store, p))),
    )
    return store


def test_appends_to_single_daily_file(monkeypatch):
    store = _fake_gcs(monkeypatch)
    monkeypatch.setattr(metrics_log, "APP_ENV", "demo")

    metrics_log.record("text", llm_ms=850, model="llama-3.1-8b")
    metrics_log.record("text", llm_ms=900, model="llama-3.1-8b")

    # ONE file per day, both lines present in order
    assert len(store) == 1
    path = next(iter(store))
    assert path.startswith("metrics/demo/") and path.endswith(".jsonl")
    lines = [json.loads(l) for l in store[path]["content"].strip().splitlines()]
    assert [l["llm_ms"] for l in lines] == [850, 900]
    assert all(l["env"] == "demo" and "ts" in l for l in lines)


def test_concurrent_append_conflict_is_retried_not_lost(monkeypatch):
    # Simulate another server instance appending BETWEEN our read and write:
    # the precondition rejects our stale write, we re-read and retry, and
    # both lines survive.
    store = _fake_gcs(monkeypatch)
    monkeypatch.setattr(metrics_log, "APP_ENV", "prod")

    real_download = _FakeBlob.download_as_text
    interfered = {"done": False}

    def download_with_interference(self):
        content = real_download(self)
        if not interfered["done"]:
            interfered["done"] = True
            # another instance sneaks a line in after our read
            self.store[self.path] = {
                "content": content + '{"kind": "other-instance"}\n',
                "gen": self.store[self.path]["gen"] + 1,
            }
        return content

    metrics_log.record("text", llm_ms=1)          # creates the file
    monkeypatch.setattr(_FakeBlob, "download_as_text", download_with_interference)
    metrics_log.record("text", llm_ms=2)          # hits the conflict, retries

    path = next(iter(store))
    lines = store[path]["content"].strip().splitlines()
    assert len(lines) == 3                        # nothing lost
    assert '"other-instance"' in lines[1]


def test_force_demo_overrides_prod_env(monkeypatch):
    # Team tester traffic on the PROD server still lands in metrics/demo/
    store = _fake_gcs(monkeypatch)
    monkeypatch.setattr(metrics_log, "APP_ENV", "prod")

    metrics_log.record("voice", force_demo=True, total_ms=1200)
    metrics_log.record("voice", force_demo=False, total_ms=1300)

    paths = sorted(store)
    assert paths[0].startswith("metrics/demo/")
    assert paths[1].startswith("metrics/prod/")
    assert json.loads(store[paths[0]]["content"])["env"] == "demo"


def test_demo_username_matching(monkeypatch):
    monkeypatch.setattr(metrics_log, "DEMO_USERNAMES", {"shreya", "teammate1"})
    assert metrics_log.is_demo_username("shreya")
    assert metrics_log.is_demo_username("SHREYA")   # case-insensitive
    assert not metrics_log.is_demo_username("some_farmer")
    assert not metrics_log.is_demo_username("")


def test_gcs_failure_falls_back_to_local_file(monkeypatch):
    monkeypatch.setattr(
        metrics_log.storage, "Client",
        lambda: (_ for _ in ()).throw(OSError("no creds")),
    )
    local = {}
    monkeypatch.setattr(metrics_log, "_append_local",
                        lambda env, line: local.update(env=env, line=line))

    metrics_log.record("tts", engine="edge", tts_ms=300)
    assert json.loads(local["line"])["engine"] == "edge"


def test_record_never_raises(monkeypatch):
    # Even if BOTH sinks fail, a metrics problem must never break a request
    monkeypatch.setattr(metrics_log.storage, "Client",
                        lambda: (_ for _ in ()).throw(OSError("gcs down")))
    monkeypatch.setattr(metrics_log, "_append_local",
                        lambda env, line: (_ for _ in ()).throw(OSError("disk full")))
    metrics_log.record("voice", total_ms=1)  # must not raise


def test_record_batch_writes_all_lines_in_one_append(monkeypatch):
    store = _fake_gcs(monkeypatch)
    monkeypatch.setattr(metrics_log, "APP_ENV", "prod")

    metrics_log.record_batch("app", [
        {"event": "voice_turn", "ms": 4000},
        {"event": "tts_replay"},
    ], force_demo=True)

    path = next(iter(store))
    assert path.startswith("metrics/demo/")   # team/anon events → demo
    lines = [json.loads(l) for l in store[path]["content"].strip().splitlines()]
    assert [l["event"] for l in lines] == ["voice_turn", "tts_replay"]
    assert all(l["kind"] == "app" and l["env"] == "demo" for l in lines)
