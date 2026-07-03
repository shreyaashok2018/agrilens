"""
Speech-to-Text: converts audio bytes to Tamil text.
Uses Google Cloud Speech-to-Text API with ta-IN (Tamil India) model.

Auto-detects audio format from magic bytes so browsers don't need
to specify encoding — Chrome sends WEBM_OPUS, Firefox sends OGG_OPUS.
"""

import logging
from google.cloud import speech

log = logging.getLogger("voicebot.stt")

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


def transcribe_audio(audio_bytes: bytes, sample_rate: int = None) -> str:
    """
    Converts audio bytes to Tamil text.
    Auto-detects format (WEBM_OPUS from Chrome, OGG_OPUS from Firefox, LINEAR16 from WAV).

    Returns transcribed text or empty string on failure.
    """
    encoding, detected_rate = _detect_encoding(audio_bytes)
    rate = sample_rate or detected_rate

    client = speech.SpeechClient()
    config = speech.RecognitionConfig(
        encoding=encoding,
        sample_rate_hertz=rate,
        language_code="ta-IN",
        alternative_language_codes=["en-IN"],
        enable_automatic_punctuation=True,
        model="latest_long",
    )

    try:
        response = client.recognize(
            config=config,
            audio=speech.RecognitionAudio(content=audio_bytes),
        )
        if not response.results:
            log.warning("STT returned no results")
            return ""
        # Long audio is split into multiple results — join them all,
        # otherwise only the first phrase of the farmer's question survives.
        transcript = " ".join(
            r.alternatives[0].transcript.strip()
            for r in response.results
            if r.alternatives
        ).strip()
        confidence = response.results[0].alternatives[0].confidence
        log.info("Transcribed (confidence %.2f): %s", confidence, transcript)
        return transcript
    except Exception as e:
        log.error("STT failed: %s", e)
        return ""
