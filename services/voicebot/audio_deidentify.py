"""
AgriLens — Audio De-identification

Anonymizes farmer voice recordings before they are stored in GCS.
The anonymized WAV is stored; the original audio is never persisted.

Method
------
1. Spectral envelope warping via a per-utterance McAdams coefficient.
   This modifies the resonant frequencies of the vocal tract (formants)
   so the voice sounds different but the speech remains intelligible.
   The coefficient is sampled randomly in [0.7, 0.95] per call — a different
   value each time makes it harder to de-anonymize by brute force.

2. Slight random pitch shift (±1–3 semitones) layered on top.

These two transformations together break the x-vector / d-vector speaker
fingerprint sufficiently for research-grade anonymization while preserving
enough of the acoustic signal for linguistic analysis.

Reference: McAdams et al. (1995), "Perceptual scaling of synthesized musical
timbers"; VoicePrivacy Challenge (2022) baseline system.

Dependencies (added to requirements.txt + Dockerfile):
    librosa >= 0.10
    soundfile >= 0.12
    numpy, scipy  (pulled in by librosa)
    pydub         (format conversion fallback — needs ffmpeg in container)
"""

import io
import logging
import random

import librosa
import numpy as np
import soundfile as sf
from scipy.signal import lfilter

log = logging.getLogger("voicebot.audio_deidentify")

# Target sample rate for stored anonymized audio.
TARGET_SR = 16_000

# McAdams coefficient range — a value in (0, 1) warps formants downward;
# above 1 warps upward. Keeping in [0.70, 0.95] gives a clearly different
# but still speech-like voice without the "chipmunk" effect.
_COEFF_MIN = 0.70
_COEFF_MAX = 0.95

# Pitch shift range in semitones
_PITCH_MIN = -3
_PITCH_MAX = +3


def _spectral_warp(y: np.ndarray, sr: int, coeff: float) -> np.ndarray:
    """
    Warp the spectral envelope using a power-law frequency map.

    Each frequency f is mapped to f^coeff * (sr/2)^(1-coeff), compressing or
    expanding the formant structure while leaving fundamental pitch roughly intact.

    y     — mono float32 waveform
    sr    — sample rate
    coeff — McAdams warp coefficient (e.g. 0.80)
    """
    n_fft      = 512
    hop_length = 128

    D         = librosa.stft(y, n_fft=n_fft, hop_length=hop_length)
    magnitude = np.abs(D)
    phase     = np.angle(D)

    # Frequency bins of the STFT
    freqs     = np.linspace(0, sr / 2, n_fft // 2 + 1)

    # Target frequencies under the warp
    nyq       = sr / 2
    warped    = (freqs ** coeff) * (nyq ** (1.0 - coeff))

    # Interpolate magnitude onto original frequency grid
    warped_mag = np.zeros_like(magnitude)
    for t in range(magnitude.shape[1]):
        warped_mag[:, t] = np.interp(freqs, warped, magnitude[:, t])

    D_warped = warped_mag * np.exp(1j * phase)
    return librosa.istft(D_warped, hop_length=hop_length, length=len(y))


def deidentify_audio(audio_bytes: bytes) -> tuple[bytes, bool]:
    """
    Anonymize a voice recording.

    Parameters
    ----------
    audio_bytes : raw audio in any format ffmpeg understands
                  (WEBM_OPUS, OGG_OPUS, WAV/LINEAR16, M4A)

    Returns
    -------
    (anonymized_wav_bytes, success)
        anonymized_wav_bytes — 16-bit PCM WAV at TARGET_SR
        success              — False means the original audio was returned as-is
                               (should never be stored if False)
    """
    try:
        # ── Load ────────────────────────────────────────────────────────────
        # librosa uses soundfile for WAV/FLAC and audioread (via ffmpeg) for
        # WEBM/OGG/M4A. ffmpeg must be installed in the container.
        y, sr = librosa.load(
            io.BytesIO(audio_bytes),
            sr=TARGET_SR,   # resample to 16 kHz on load
            mono=True,
        )
        log.debug("Loaded audio: %.2fs at %d Hz", len(y) / sr, sr)

        if len(y) < sr * 0.2:
            # Clip too short to process meaningfully (< 200 ms)
            log.warning("Audio clip too short for de-identification (%.0fms)", len(y) / sr * 1000)
            return _to_wav_bytes(y, sr), False

        # ── Randomised parameters (per utterance) ───────────────────────────
        coeff       = random.uniform(_COEFF_MIN, _COEFF_MAX)
        pitch_steps = random.uniform(_PITCH_MIN, _PITCH_MAX)
        log.info("Anonymizing: McAdams coeff=%.3f, pitch_shift=%.1f st", coeff, pitch_steps)

        # ── Spectral warping ────────────────────────────────────────────────
        y_warped = _spectral_warp(y, TARGET_SR, coeff)

        # ── Pitch shift ─────────────────────────────────────────────────────
        y_shifted = librosa.effects.pitch_shift(
            y_warped, sr=TARGET_SR, n_steps=pitch_steps
        )

        # ── Normalise amplitude ──────────────────────────────────────────────
        peak = np.max(np.abs(y_shifted))
        if peak > 0:
            y_shifted = y_shifted / peak * 0.9   # leave 10 % headroom

        log.info("Audio de-identification complete")
        return _to_wav_bytes(y_shifted, TARGET_SR), True

    except Exception as exc:
        log.error("Audio de-identification failed: %s", exc, exc_info=True)
        return b"", False


def _to_wav_bytes(y: np.ndarray, sr: int) -> bytes:
    """Encode a float32 waveform as 16-bit PCM WAV bytes."""
    buf = io.BytesIO()
    sf.write(buf, y, sr, format="WAV", subtype="PCM_16")
    buf.seek(0)
    return buf.read()
