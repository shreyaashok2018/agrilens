"""Tests for deidentify — phone-number regex and Gemini fallback behaviour."""

from unittest.mock import MagicMock

import pytest

import deidentify
from deidentify import deidentify_text


@pytest.fixture
def gemini_down(monkeypatch):
    """Force the Gemini call to fail so only the regex fallback runs."""
    monkeypatch.setattr(
        deidentify.genai, "Client", MagicMock(side_effect=RuntimeError("no network"))
    )


# ── Regex fallback (Gemini unavailable) ───────────────────────────────────────

def test_plain_10_digit_number_redacted(gemini_down):
    text, fully = deidentify_text("call me at 9876543210 about the paddy")
    assert "9876543210" not in text
    assert "[PHONE]" in text
    assert fully is False  # regex-only ⇒ not fully de-identified


def test_plus91_number_redacted(gemini_down):
    text, _ = deidentify_text("என் எண் +91 9876543210")
    assert "9876543210" not in text


def test_zero_prefixed_number_redacted(gemini_down):
    text, _ = deidentify_text("ring 09876543210 tomorrow")
    assert "9876543210" not in text


def test_farming_content_preserved(gemini_down):
    text, _ = deidentify_text("நெல் வயலில் தண்ணீர் 2 செமீ வைக்கவும்")
    assert "நெல்" in text and "2" in text


def test_farm_size_decimal_not_redacted(gemini_down):
    text, _ = deidentify_text("my farm is 2.5 acres of groundnut")
    assert "2.5 acres" in text


def test_empty_text_passthrough():
    text, fully = deidentify_text("   ")
    assert fully is True


# ── Gemini success path ───────────────────────────────────────────────────────

def test_gemini_result_used_when_available(monkeypatch):
    resp = MagicMock()
    resp.text = "[NAME] said the groundnut crop is ready"
    client = MagicMock()
    client.models.generate_content.return_value = resp
    monkeypatch.setattr(deidentify.genai, "Client", MagicMock(return_value=client))

    text, fully = deidentify_text("Murugan said the groundnut crop is ready")
    assert text == "[NAME] said the groundnut crop is ready"
    assert fully is True


def test_gemini_empty_response_falls_back(monkeypatch):
    resp = MagicMock()
    resp.text = ""
    client = MagicMock()
    client.models.generate_content.return_value = resp
    monkeypatch.setattr(deidentify.genai, "Client", MagicMock(return_value=client))

    text, fully = deidentify_text("Murugan grows paddy, 9876543210")
    assert fully is False
    assert "[PHONE]" in text
    # Name is NOT removed by the fallback — documented residual-PII risk
    assert "Murugan" in text
