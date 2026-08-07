"""
Text-to-Speech with a pluggable engine.

Engines (TTS_ENGINE env var):
  gemini  → Gemini native TTS (default). State-of-the-art expressive speech
            with strong Tamil; uses the same auth as the LLM (GEMINI_API_KEY
            locally, Vertex workload identity on Cloud Run). Voice selectable
            via GEMINI_TTS_VOICE. Any failure falls back to Google Cloud TTS.
  edge    → Microsoft Edge neural voices (free, unofficial). Kept for A/B
            comparison; judged too robotic for the pilot.
  google  → Google Cloud TTS WaveNet (also the universal fallback).

Returns (audio_bytes, mime_type, engine_used) — engine_used records which
engine actually produced the audio (fallbacks matter for the metrics log).
"""

import asyncio
import io
import logging
import os
import re
import struct

from google.cloud import texttospeech

log = logging.getLogger("voicebot.tts")

# Default: Google Cloud TTS with Chirp3-HD voices — same HD quality as Gemini
# native TTS (same "Aoede" voice) but ~1s latency instead of Gemini's 5-10s,
# which matters a lot for a voice-first app. Set TTS_ENGINE=gemini to switch
# back to Gemini native TTS if you prefer its expressiveness over speed.
TTS_ENGINE = os.environ.get("TTS_ENGINE", "google")

# Gemini TTS prebuilt voices are multilingual (the model reads the text's
# language). "Aoede" is a warm female voice; override with GEMINI_TTS_VOICE.
GEMINI_TTS_VOICE = os.environ.get("GEMINI_TTS_VOICE", "Aoede")
# Try GA name first, then the preview alias (deployments vary).
_GEMINI_TTS_MODELS = ["gemini-2.5-flash-tts", "gemini-2.5-flash-preview-tts"]
_gemini_tts_model: str | None = None   # remembered after the first success
GCP_PROJECT = os.environ.get("GCP_PROJECT", "")

# Edge neural voices per app language.
# Other Tamil options: ta-IN-ValluvarNeural (male). List all with:
#   python -m edge_tts --list-voices | grep ta-IN
_EDGE_VOICES = {
    "ta": "ta-IN-PallaviNeural",   # female Tamil — natural conversational tone
    "en": "en-IN-NeerjaNeural",    # female Indian English
}

# Google voices per app language — used when TTS_ENGINE=google (default) or as
# fallback. Chirp3-HD are Google's newest HD neural voices (fast + very natural);
# "Aoede" matches the voice previously used via Gemini TTS.
_GOOGLE_VOICES = {
    "ta": ("ta-IN", "ta-IN-Chirp3-HD-Aoede"),
    "en": ("en-IN", "en-IN-Chirp3-HD-Aoede"),
}


def synthesize_speech(text: str, language: str = "ta") -> tuple[bytes, str, str]:
    """
    Convert text to speech in the farmer's language.

    Returns:
        (audio_bytes, mime_type, engine_used) — empty bytes on total failure.
    """
    if TTS_ENGINE == "gemini":
        audio, mime = _synth_gemini(text)
        if audio:
            return audio, mime, "gemini"
        log.warning("Gemini TTS failed — falling back to Google TTS")
    elif TTS_ENGINE == "edge":
        audio, mime = _synth_edge(text, language)
        if audio:
            return audio, mime, "edge"
        log.warning("Edge TTS failed — falling back to Google TTS")

    audio, mime = _synth_google(text, language)
    return audio, mime, "google"


# ── Gemini native TTS (state-of-the-art, same auth as the LLM) ────────────────

def _pcm_to_wav(pcm: bytes, rate: int = 24000) -> bytes:
    """Gemini TTS returns raw 16-bit PCM; wrap it in a WAV header so the app
    (and browsers) can play it directly."""
    buf = io.BytesIO()
    buf.write(b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVE")
    buf.write(b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16))
    buf.write(b"data" + struct.pack("<I", len(pcm)) + pcm)
    return buf.getvalue()


def _synth_gemini(text: str) -> tuple[bytes, str]:
    global _gemini_tts_model
    try:
        from google import genai
        from google.genai import types as gtypes

        api_key = os.environ.get("GEMINI_API_KEY")
        client = (genai.Client(api_key=api_key) if api_key
                  else genai.Client(vertexai=True, project=GCP_PROJECT,
                                    location="us-central1"))

        models = [_gemini_tts_model] if _gemini_tts_model else _GEMINI_TTS_MODELS
        last_exc: Exception | None = None
        for model in models:
            try:
                resp = client.models.generate_content(
                    model=model,
                    contents=text,
                    config=gtypes.GenerateContentConfig(
                        response_modalities=["AUDIO"],
                        speech_config=gtypes.SpeechConfig(
                            voice_config=gtypes.VoiceConfig(
                                prebuilt_voice_config=gtypes.PrebuiltVoiceConfig(
                                    voice_name=GEMINI_TTS_VOICE))),
                    ),
                )
                pcm = resp.candidates[0].content.parts[0].inline_data.data
                if not pcm:
                    raise RuntimeError("empty audio")
                _gemini_tts_model = model
                log.info("Gemini TTS (%s/%s) synthesized %d bytes",
                         model, GEMINI_TTS_VOICE, len(pcm))
                return _pcm_to_wav(pcm), "audio/wav"
            except Exception as exc:
                last_exc = exc
        raise last_exc
    except Exception as exc:
        log.error("Gemini TTS failed: %s", exc)
        return b"", ""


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
    # Chirp3-HD voices reject the `pitch` field; speaking_rate is supported.
    audio_config = texttospeech.AudioConfig(
        audio_encoding=texttospeech.AudioEncoding.MP3,
        speaking_rate=0.95,   # slightly slower — easier for farmers to follow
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


# ── Language-mismatch translation (for TTS replays after a toggle switch) ─────

_TAMIL_CHARS = re.compile(r"[\u0b80-\u0bff]")
_LATIN_CHARS = re.compile(r"[A-Za-z]")


def _tamil_ratio(text: str) -> float:
    letters = len(_TAMIL_CHARS.findall(text)) + len(_LATIN_CHARS.findall(text))
    return len(_TAMIL_CHARS.findall(text)) / letters if letters else 0.0


def maybe_translate(text: str, language: str) -> tuple[str, bool]:
    """If the text's script doesn't match the requested speech language
    (farmer flipped the toggle, then replayed an old answer), translate it —
    otherwise an English voice reads Tamil text as just its stray numbers.

    Returns (text_to_speak, was_translated). Any failure returns the
    original text — a mismatched voice beats silence.
    """
    ratio = _tamil_ratio(text)
    latin_letters = len(_LATIN_CHARS.findall(text))
    if language == "en" and ratio > 0.3:
        target = "English"
    # ≥4 latin letters so unit tokens in numeric text ("100 kg") don't
    # trigger a pointless translation call.
    elif language == "ta" and ratio < 0.1 and latin_letters >= 4:
        target = "Tamil"
    else:
        return text, False

    try:
        from google import genai
        from google.genai import types as gtypes

        api_key = os.environ.get("GEMINI_API_KEY")
        client = (genai.Client(api_key=api_key) if api_key
                  else genai.Client(vertexai=True, project=GCP_PROJECT,
                                    location="us-central1"))
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=(f"Translate this agricultural advisory to natural spoken "
                      f"{target}. Keep crop names, numbers and units accurate. "
                      f"Return ONLY the translation.\n\n{text}"),
            config=gtypes.GenerateContentConfig(
                # Tamil tokenizes heavily — a generous cap so long advisories
                # never come back truncated mid-sentence.
                temperature=0.0, max_output_tokens=2048,
                thinking_config=gtypes.ThinkingConfig(thinking_budget=0),
            ),
        )
        translated = (resp.text or "").strip()
        if translated:
            log.info("TTS translate → %s (%d chars)", target, len(translated))
            return translated, True
    except Exception as exc:
        log.warning("TTS translation failed (%s) — speaking original text", exc)
    return text, False
