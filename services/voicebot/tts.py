"""
Text-to-Speech with a pluggable engine.

Engines (TTS_ENGINE env var):
  edge    → Microsoft Edge neural voices via the edge-tts package (default).
            Free, no API key, no GPU, and the Tamil voice (ta-IN-Pallavi)
            sounds far more natural than Google's ta-IN WaveNet. Uses the
            same speech service that powers read-aloud in the Edge browser —
            unofficial, so any failure falls back to Google automatically.
  google  → Google Cloud TTS (previous default; also the fallback engine).

Returns (audio_bytes, mime_type, engine_used) — engine_used records which
engine actually produced the audio (fallbacks matter for the metrics log).
"""

import asyncio
import logging
import os

from google.cloud import texttospeech

log = logging.getLogger("voicebot.tts")

TTS_ENGINE = os.environ.get("TTS_ENGINE", "edge")

# Edge neural voices per app language.
# Other Tamil options: ta-IN-ValluvarNeural (male). List all with:
#   python -m edge_tts --list-voices | grep ta-IN
_EDGE_VOICES = {
    "ta": "ta-IN-PallaviNeural",   # female Tamil — natural conversational tone
    "en": "en-IN-NeerjaNeural",    # female Indian English
}

# Google voices per app language — used when TTS_ENGINE=google or as fallback.
_GOOGLE_VOICES = {
    "ta": ("ta-IN", "ta-IN-Wavenet-A"),
    "en": ("en-IN", "en-IN-Wavenet-A"),
}


def synthesize_speech(text: str, language: str = "ta") -> tuple[bytes, str, str]:
    """
    Convert text to speech in the farmer's language.

    Returns:
        (audio_bytes, mime_type, engine_used) — empty bytes on total failure.
    """
    if TTS_ENGINE == "edge":
        audio, mime = _synth_edge(text, language)
        if audio:
            return audio, mime, "edge"
        log.warning("Edge TTS failed — falling back to Google TTS")

    audio, mime = _synth_google(text, language)
    return audio, mime, "google"


# ── Edge TTS (free Microsoft neural voices) ───────────────────────────────────

async def _edge_stream(text: str, voice: str) -> bytes:
    import edge_tts  # lazy import — keeps the test suite dependency-free

    audio = b""
    communicate = edge_tts.Communicate(text, voice, rate="-10%")  # slightly slower
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio += chunk["data"]
    return audio


def _synth_edge(text: str, language: str) -> tuple[bytes, str]:
    voice = _EDGE_VOICES.get(language, _EDGE_VOICES["ta"])
    try:
        # Endpoints run this in a worker thread (no event loop), so
        # asyncio.run is safe here.
        audio = asyncio.run(_edge_stream(text, voice))
        if not audio:
            raise RuntimeError("empty audio stream")
        log.info("Edge TTS synthesized %d bytes (%s)", len(audio), voice)
        return audio, "audio/mpeg"
    except Exception as exc:
        log.error("Edge TTS failed: %s", exc)
        return b"", ""


# ── Google Cloud TTS (TTS_ENGINE=google / fallback) ───────────────────────────

def _synth_google(text: str, language: str) -> tuple[bytes, str]:
    lang_code, voice_name = _GOOGLE_VOICES.get(language, _GOOGLE_VOICES["ta"])

    client = texttospeech.TextToSpeechClient()
    synthesis_input = texttospeech.SynthesisInput(text=text)
    voice = texttospeech.VoiceSelectionParams(
        language_code=lang_code,
        name=voice_name,
    )
    audio_config = texttospeech.AudioConfig(
        audio_encoding=texttospeech.AudioEncoding.MP3,
        speaking_rate=0.9,    # slightly slower — easier for farmers to follow
        pitch=0.0,
    )

    try:
        response = client.synthesize_speech(
            input=synthesis_input,
            voice=voice,
            audio_config=audio_config,
        )
        log.info("Google TTS synthesized %d bytes", len(response.audio_content))
        return response.audio_content, "audio/mpeg"
    except Exception as e:
        log.error("Google TTS failed: %s", e)
        return b"", ""
