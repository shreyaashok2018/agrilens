"""
Speech-to-Text: converts audio bytes to Tamil text.
Uses Google Cloud Speech-to-Text API with ta-IN (Tamil India) model.

Auto-detects audio format from magic bytes so browsers don't need
to specify encoding — Chrome sends WEBM_OPUS, Firefox sends OGG_OPUS.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from google.cloud import speech

log = logging.getLogger("voicebot.stt")


@dataclass
class SttResult:
    """Full outcome of a dual-language recognition pass — used where the
    caller wants more than just the winning transcript (e.g. research
    metrics on how often farmers code-switch relative to their app-language
    setting). winner_lang is "" when both passes failed."""
    text:           str
    winner_lang:    str
    ta_confidence:  float
    en_confidence:  float

# Audio format magic bytes
_WEBM_MAGIC = b'\x1a\x45\xdf\xa3'   # EBML header — WEBM/MKV
_OGG_MAGIC  = b'OggS'               # OGG container
_RIFF_MAGIC = b'RIFF'               # WAV (LINEAR16)


def _detect_encoding(audio_bytes: bytes) -> tuple:
    """Returns (AudioEncoding, sample_rate) based on file magic bytes."""
    if audio_bytes[:4] == _WEBM_MAGIC:
        log.info("Detected WEBM_OPUS audio")
        return speech.RecognitionConfig.AudioEncoding.WEBM_OPUS, 48000
    if audio_bytes[:4] == _OGG_MAGIC:
        log.info("Detected OGG_OPUS audio")
        return speech.RecognitionConfig.AudioEncoding.OGG_OPUS, 48000
    if audio_bytes[:4] == _RIFF_MAGIC:
        log.info("Detected LINEAR16 (WAV) audio")
        return speech.RecognitionConfig.AudioEncoding.LINEAR16, 16000
    # Default fallback — assume WEBM from browser
    log.warning("Unknown audio format, defaulting to WEBM_OPUS")
    return speech.RecognitionConfig.AudioEncoding.WEBM_OPUS, 48000


def _recognize(audio_bytes: bytes, encoding, rate: int,
               primary: str, alternates: list[str]) -> tuple[str, float]:
    """One recognition pass with the given primary language.
    Returns (transcript, confidence); ("", 0.0) on failure."""
    client = speech.SpeechClient()
    config = speech.RecognitionConfig(
        encoding=encoding,
        sample_rate_hertz=rate,
        language_code=primary,
        alternative_language_codes=alternates,
        enable_automatic_punctuation=True,
        model="latest_long",
    )
    try:
        response = client.recognize(
            config=config,
            audio=speech.RecognitionAudio(content=audio_bytes),
        )
        if not response.results:
            return "", 0.0
        # Long audio is split into multiple results — join them all,
        # otherwise only the first phrase of the farmer's question survives.
        transcript = " ".join(
            r.alternatives[0].transcript.strip()
            for r in response.results
            if r.alternatives
        ).strip()
        confidence = response.results[0].alternatives[0].confidence
        return transcript, confidence
    except Exception as e:
        log.error("STT (%s) failed: %s", primary, e)
        return "", 0.0


def transcribe_audio_detailed(audio_bytes: bytes, sample_rate: int = None,
                              language: str = "ta") -> SttResult:
    """
    Converts audio bytes to text, handling BOTH Tamil and English well
    regardless of the app's language setting.

    Google's recognizer is strongly biased toward its PRIMARY language —
    English spoken to a Tamil-primary recognizer comes back transliterated
    into Tamil script ("வாட்ஸ் த …"). So we run TWO recognitions in
    parallel (Tamil-primary and English-primary; same wall-clock time as
    one) and keep the higher-confidence transcript, with a small tie-break
    bonus for the farmer's app language.

    Returns an SttResult — text plus which pass won and both confidences,
    so callers that care (research metrics) can see how often the
    non-app-language pass won, i.e. how often farmers code-switch.
    """
    encoding, detected_rate = _detect_encoding(audio_bytes)
    rate = sample_rate or detected_rate

    passes = {
        "ta": ("ta-IN", ["en-IN"]),
        "en": ("en-IN", ["ta-IN"]),
    }
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {
            tag: pool.submit(_recognize, audio_bytes, encoding, rate, primary, alts)
            for tag, (primary, alts) in passes.items()
        }
        results = {tag: f.result() for tag, f in futures.items()}

    best_tag, best_text, best_score = "", "", -1.0
    for tag, (text, confidence) in results.items():
        if not text:
            continue
        score = confidence + (0.05 if tag == language else 0.0)
        if score > best_score:
            best_tag, best_text, best_score = tag, text, score

    ta_conf, en_conf = results["ta"][1], results["en"][1]

    if not best_text:
        log.warning("STT returned no results in either language")
        return SttResult(text="", winner_lang="", ta_confidence=ta_conf, en_confidence=en_conf)

    log.info(
        "Transcribed [%s-primary won] ta=%.2f en=%.2f: %s",
        best_tag, ta_conf, en_conf, best_text,
    )
    return SttResult(text=best_text, winner_lang=best_tag,
                      ta_confidence=ta_conf, en_confidence=en_conf)


def transcribe_audio(audio_bytes: bytes, sample_rate: int = None,
                     language: str = "ta") -> str:
    """Back-compat wrapper — just the transcript text. Callers that want the
    winner language / confidences should use transcribe_audio_detailed()."""
    return transcribe_audio_detailed(audio_bytes, sample_rate, language).text
