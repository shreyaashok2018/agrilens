"""Tests for stt — audio format auto-detection from magic bytes."""

from google.cloud import speech  # stubbed in conftest; attribute identity still holds

from stt import _detect_encoding

_ENC = speech.RecognitionConfig.AudioEncoding


def test_webm_magic_bytes():
    enc, rate = _detect_encoding(b"\x1a\x45\xdf\xa3" + b"\x00" * 16)
    assert enc is _ENC.WEBM_OPUS
    assert rate == 48000


def test_ogg_magic_bytes():
    enc, rate = _detect_encoding(b"OggS" + b"\x00" * 16)
    assert enc is _ENC.OGG_OPUS
    assert rate == 48000


def test_wav_magic_bytes():
    enc, rate = _detect_encoding(b"RIFF" + b"\x00" * 16)
    assert enc is _ENC.LINEAR16
    assert rate == 16000


def test_unknown_format_defaults_to_webm():
    enc, rate = _detect_encoding(b"\x00\x01\x02\x03junk")
    assert enc is _ENC.WEBM_OPUS
    assert rate == 48000


def test_long_audio_results_are_joined(monkeypatch):
    # Google splits long utterances into multiple results — the transcript
    # must join all of them, not just the first phrase.
    from types import SimpleNamespace

    import stt

    def _result(text):
        return SimpleNamespace(
            alternatives=[SimpleNamespace(transcript=text, confidence=0.9)]
        )

    fake_client = SimpleNamespace(
        recognize=lambda config, audio: SimpleNamespace(
            results=[_result("நெல் வயலில்"), _result("தண்ணீர் எவ்வளவு விட வேண்டும்")]
        )
    )
    monkeypatch.setattr(stt.speech, "SpeechClient", lambda: fake_client)

    out = stt.transcribe_audio(b"RIFF" + b"\x00" * 16)
    assert out == "நெல் வயலில் தண்ணீர் எவ்வளவு விட வேண்டும்"
