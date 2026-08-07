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


def _dual_stt(monkeypatch, results_by_lang):
    """Fake SpeechClient whose answer depends on the primary language.
    results_by_lang: {"ta-IN": (transcript, confidence) | Exception, ...}"""
    from types import SimpleNamespace

    import stt

    captured = []

    def _fake_config(**kwargs):
        captured.append(kwargs)
        return SimpleNamespace(**kwargs)

    _fake_config.AudioEncoding = stt.speech.RecognitionConfig.AudioEncoding
    monkeypatch.setattr(stt.speech, "RecognitionConfig", _fake_config)

    def _recognize(config, audio):
        outcome = results_by_lang[config.language_code]
        if isinstance(outcome, Exception):
            raise outcome
        text, conf = outcome
        results = [] if not text else [SimpleNamespace(
            alternatives=[SimpleNamespace(transcript=text, confidence=conf)])]
        return SimpleNamespace(results=results)

    monkeypatch.setattr(
        stt.speech, "SpeechClient",
        lambda: SimpleNamespace(recognize=_recognize),
    )
    return captured


def test_both_languages_recognized_in_parallel(monkeypatch):
    import stt
    captured = _dual_stt(monkeypatch, {
        "ta-IN": ("நெல் விலை", 0.9), "en-IN": ("nel price", 0.4)})
    stt.transcribe_audio(b"RIFF" + b"\x00" * 16)
    primaries = {c["language_code"] for c in captured}
    assert primaries == {"ta-IN", "en-IN"}   # two passes, both languages


def test_higher_confidence_wins_regardless_of_app_language(monkeypatch):
    import stt
    # App set to Tamil, but the farmer spoke English — the English-primary
    # pass is far more confident and must win (this was the transliteration
    # bug: "வாட்ஸ் த டு பட் மை ரைஸ்").
    _dual_stt(monkeypatch, {
        "ta-IN": ("வாட்ஸ் த டு", 0.5), "en-IN": ("what to do", 0.9)})
    assert stt.transcribe_audio(b"RIFF" + b"\x00" * 16, language="ta") == "what to do"


def test_app_language_wins_close_calls(monkeypatch):
    import stt
    _dual_stt(monkeypatch, {
        "ta-IN": ("நெல் நிலை", 0.80), "en-IN": ("nel nilai", 0.82)})
    assert stt.transcribe_audio(b"RIFF" + b"\x00" * 16, language="ta") == "நெல் நிலை"


def test_one_pass_failing_uses_the_other(monkeypatch):
    import stt
    _dual_stt(monkeypatch, {
        "ta-IN": RuntimeError("quota"), "en-IN": ("tomato price", 0.7)})
    assert stt.transcribe_audio(b"RIFF" + b"\x00" * 16) == "tomato price"


def test_both_passes_empty_returns_empty(monkeypatch):
    import stt
    _dual_stt(monkeypatch, {"ta-IN": ("", 0.0), "en-IN": ("", 0.0)})
    assert stt.transcribe_audio(b"RIFF" + b"\x00" * 16) == ""


# ── transcribe_audio_detailed — winner language + both confidences ───────────
# (used by main.py to log how often farmers code-switch relative to their
# app-language setting; transcribe_audio() itself is unchanged, tested above)

def test_detailed_reports_winner_and_both_confidences(monkeypatch):
    import stt
    _dual_stt(monkeypatch, {
        "ta-IN": ("வாட்ஸ் த டு", 0.5), "en-IN": ("what to do", 0.9)})
    result = stt.transcribe_audio_detailed(b"RIFF" + b"\x00" * 16, language="ta")
    assert result.text == "what to do"
    assert result.winner_lang == "en"
    assert result.ta_confidence == 0.5
    assert result.en_confidence == 0.9


def test_detailed_reports_confidences_even_on_total_failure(monkeypatch):
    import stt
    _dual_stt(monkeypatch, {"ta-IN": ("", 0.0), "en-IN": ("", 0.0)})
    result = stt.transcribe_audio_detailed(b"RIFF" + b"\x00" * 16)
    assert result.text == ""
    assert result.winner_lang == ""
    assert result.ta_confidence == 0.0
    assert result.en_confidence == 0.0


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
