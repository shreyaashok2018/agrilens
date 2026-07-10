"""Tests for tts — engine toggle and Edge→Google fallback."""

from types import SimpleNamespace

import pytest

import tts


@pytest.fixture
def google_ok(monkeypatch):
    """Stubbed Google TTS returning recognisable MP3 bytes."""
    fake_client = SimpleNamespace(
        synthesize_speech=lambda **kw: SimpleNamespace(audio_content=b"GOOGLE_MP3"))
    monkeypatch.setattr(tts.texttospeech, "TextToSpeechClient", lambda: fake_client)


def test_google_engine(monkeypatch, google_ok):
    monkeypatch.setattr(tts, "TTS_ENGINE", "google")
    audio, mime, engine = tts.synthesize_speech("வணக்கம்")
    assert audio == b"GOOGLE_MP3"
    assert mime == "audio/mpeg"
    assert engine == "google"


def test_edge_engine_used_by_default(monkeypatch, google_ok):
    monkeypatch.setattr(tts, "TTS_ENGINE", "edge")
    captured = {}

    def _fake_edge(text, language):
        captured["text"] = text
        return b"EDGE_MP3", "audio/mpeg"

    monkeypatch.setattr(tts, "_synth_edge", _fake_edge)
    audio, mime, engine = tts.synthesize_speech("வணக்கம்")
    assert audio == b"EDGE_MP3"
    assert engine == "edge"
    assert captured["text"] == "வணக்கம்"


def test_edge_failure_falls_back_to_google(monkeypatch, google_ok):
    # Edge service unreachable → farmer still gets a voice, from Google
    monkeypatch.setattr(tts, "TTS_ENGINE", "edge")
    monkeypatch.setattr(tts, "_synth_edge", lambda text, language: (b"", ""))
    audio, mime, engine = tts.synthesize_speech("வணக்கம்")
    assert audio == b"GOOGLE_MP3"
    assert mime == "audio/mpeg"
    assert engine == "google"   # fallback engine recorded truthfully


def test_edge_voice_selection_by_language():
    assert tts._EDGE_VOICES["ta"].startswith("ta-IN")
    assert tts._EDGE_VOICES["en"].startswith("en-IN")
