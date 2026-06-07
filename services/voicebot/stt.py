"""
Speech-to-Text: converts Tamil audio bytes to Tamil text.
Uses Google Cloud Speech-to-Text API with ta-IN (Tamil India) model.
"""

import logging
from google.cloud import speech

log = logging.getLogger("voicebot.stt")


def transcribe_audio(audio_bytes: bytes, sample_rate: int = 16000) -> str:
    """
    Converts Tamil audio bytes to text.

    Args:
        audio_bytes: Raw audio in LINEAR16 (WAV) or OGG_OPUS format
        sample_rate: Sample rate in Hz (16000 recommended for speech)

    Returns:
        Transcribed Tamil text, or empty string if transcription failed.
    """
    client = speech.SpeechClient()

    audio = speech.RecognitionAudio(content=audio_bytes)
    config = speech.RecognitionConfig(
        encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
        sample_rate_hertz=sample_rate,
        language_code="ta-IN",          # Tamil (India)
        alternative_language_codes=["en-IN"],  # fallback if farmer speaks English
        enable_automatic_punctuation=True,
        model="latest_long",            # best accuracy for conversational speech
    )

    try:
        response = client.recognize(config=config, audio=audio)
        if not response.results:
            log.warning("STT returned no results")
            return ""
        transcript = response.results[0].alternatives[0].transcript
        confidence = response.results[0].alternatives[0].confidence
        log.info("Transcribed (confidence %.2f): %s", confidence, transcript)
        return transcript
    except Exception as e:
        log.error("STT failed: %s", e)
        return ""
