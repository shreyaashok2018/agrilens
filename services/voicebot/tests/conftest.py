"""
Test bootstrap for the voicebot backend.

The production modules import Google Cloud SDKs (storage, speech, texttospeech,
genai) and heavy audio libraries (librosa, numpy, soundfile, scipy) at module
level. None of these are needed to test the request routing, matching, and
formatting logic, so they are replaced with MagicMock stubs *before* the
modules under test are imported. This lets the suite run anywhere — no GCP
credentials, no ffmpeg, no audio stack.

Run from services/voicebot/:  pytest tests/ -v
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock

# Stub the cloud + audio dependencies before any module under test imports them.
_STUBS = [
    "google",
    "google.auth",
    "google.auth.transport",
    "google.auth.transport.requests",
    "google.oauth2",
    "google.oauth2.id_token",
    "google.cloud",
    "google.cloud.storage",
    "google.cloud.speech",
    "google.cloud.texttospeech",
    "google.genai",
    "google.genai.types",
    "librosa",
    "librosa.effects",
    "numpy",
    "soundfile",
    "scipy",
    "scipy.signal",
]
for _name in _STUBS:
    if _name not in sys.modules:
        sys.modules[_name] = MagicMock(name=_name)

# Make the voicebot package importable when pytest is run from anywhere.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
