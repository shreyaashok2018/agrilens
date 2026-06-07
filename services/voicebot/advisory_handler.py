"""
Advisory handler: fetches the latest advisory from GCS and uses Gemini
to generate a relevant, conversational Tamil spoken response to a farmer's query.
"""

import json
import logging
import os

from google import genai
from google.genai import types
from google.cloud import storage

log = logging.getLogger("voicebot.advisory")

GCS_BUCKET   = os.environ.get("GCS_BUCKET", "agrilens-all")
LATEST_BLOB  = "processed/vellore/latest.json"

SYSTEM_PROMPT = """
You are AgriLens, a friendly agricultural voice assistant for farmers in Vellore district, Tamil Nadu.
You speak in simple, everyday Tamil — the kind a farmer in Vellore would use, not formal written Tamil.

You have access to the latest Agromet advisory bulletin for the farmer's district.
Answer the farmer's question based ONLY on this advisory data.
Keep your response short — 2 to 4 sentences maximum — because it will be spoken aloud.
Do NOT read out technical dosage details unless specifically asked.
If the farmer asks about a crop or animal not in the advisory, say so politely in Tamil.
Never make up information.
"""

RESPONSE_PROMPT = """
The farmer asked (in Tamil or English): "{query}"

Latest Agromet advisory for Vellore district:
{advisory_json}

Respond in simple Tamil (2-4 sentences, spoken style, no bullet points).
Give the most relevant advice for what the farmer asked about.
"""


def fetch_latest_advisory() -> dict:
    """Reads processed/vellore/latest.json from GCS."""
    client = storage.Client()
    blob = client.bucket(GCS_BUCKET).blob(LATEST_BLOB)
    if not blob.exists():
        log.warning("No advisory found at %s", LATEST_BLOB)
        return {}
    return json.loads(blob.download_as_text())


def generate_response(query: str) -> str:
    """
    Takes the farmer's query (Tamil or English text from STT),
    fetches the latest advisory, and returns a Tamil spoken response.
    """
    advisory = fetch_latest_advisory()
    if not advisory:
        return "மன்னிக்கவும், தற்போது ஆலோசனை தகவல் கிடைக்கவில்லை. சிறிது நேரம் கழித்து முயற்சிக்கவும்."
        # "Sorry, advisory information is not available right now. Please try again later."

    # Trim advisory to only the fields Gemini needs — avoid token waste
    advisory_summary = {
        "bulletin_date": advisory.get("bulletin_date"),
        "forecast_period": advisory.get("forecast_period"),
        "crop_advisories": advisory.get("crop_advisories", []),
        "livestock_advisories": advisory.get("livestock_advisories", []),
    }

    gemini_client = genai.Client(
        vertexai=True,
        project=os.environ["GCP_PROJECT"],
        location="us-central1",
    )

    prompt = RESPONSE_PROMPT.format(
        query=query,
        advisory_json=json.dumps(advisory_summary, ensure_ascii=False, indent=2)[:6000],
    )

    try:
        response = gemini_client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.3,
                max_output_tokens=512,   # short spoken response
            ),
        )
        return response.text.strip()
    except Exception as e:
        log.error("Gemini response generation failed: %s", e)
        return "மன்னிக்கவும், தற்போது பதில் அளிக்க முடியவில்லை."
