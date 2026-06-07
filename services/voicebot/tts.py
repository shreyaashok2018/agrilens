"""
Text-to-Speech: converts Tamil text to audio bytes.
Uses Google Cloud Text-to-Speech API with ta-IN WaveNet voice.
"""

import logging
from google.cloud import texttospeech

log = logging.getLogger("voicebot.tts")

# WaveNet voices sound more natural than Standard voices
# ta-IN-Wavenet-A = female, ta-IN-Wavenet-B = male
TTS_VOICE = "ta-IN-Wavenet-A"


def synthesize_speech(text: str) -> bytes:
    """
    Converts Tamil text to MP3 audio bytes.

    Args:
        text: Tamil text to speak aloud

    Returns:
        MP3 audio bytes, or empty bytes on failure.
    """
    client = texttospeech.TextToSpeechClient()

    synthesis_input = texttospeech.SynthesisInput(text=text)

    voice = texttospeech.VoiceSelectionParams(
        language_code="ta-IN",
        name=TTS_VOICE,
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
        log.info("TTS synthesized %d bytes of audio", len(response.audio_content))
        return response.audio_content
    except Exception as e:
        log.error("TTS failed: %s", e)
        return b""
