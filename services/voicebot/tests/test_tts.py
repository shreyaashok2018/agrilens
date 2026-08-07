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


def test_gemini_engine_is_default(monkeypatch, google_ok):
    monkeypatch.setattr(tts, "TTS_ENGINE", "gemini")
    monkeypatch.setattr(tts, "_synth_gemini",
                        lambda text: (b"GEMINI_WAV", "audio/wav"))
    audio, mime, engine = tts.synthesize_speech("வணக்கம்")
    assert (audio, mime, engine) == (b"GEMINI_WAV", "audio/wav", "gemini")


def test_gemini_failure_falls_back_to_google(monkeypatch, google_ok):
    monkeypatch.setattr(tts, "TTS_ENGINE", "gemini")
    monkeypatch.setattr(tts, "_synth_gemini", lambda text: (b"", ""))
    audio, mime, engine = tts.synthesize_speech("வணக்கம்")
    assert audio == b"GOOGLE_MP3"
    assert engine == "google"


def test_pcm_wrapped_as_valid_wav():
    wav = tts._pcm_to_wav(b"\x00\x01" * 100, rate=24000)
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"


def test_edge_engine_when_selected(monkeypatch, google_ok):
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


# ── Language-mismatch detection (pure logic; the Gemini call is separate) ─────

def test_no_translation_when_language_matches_script():
    text, translated = tts.maybe_translate("நெல் வயலுக்கு தண்ணீர் விடவும்", "ta")
    assert translated is False and "நெல்" in text
    text, translated = tts.maybe_translate("Water the paddy field", "en")
    assert translated is False


def test_numbers_only_text_never_translates():
    assert tts.maybe_translate("2500", "en") == ("2500", False)
    assert tts.maybe_translate("₹1,650 / 100 kg", "ta")[1] is False  # no latin words? has kg
