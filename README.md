# AgriLens 🌱

**Voice-first agricultural advisory for small farmers in Vellore district, Tamil Nadu.**

Farmers ask questions in spoken Tamil (or English); AgriLens answers with
advice grounded in the day's government agromet bulletin, live weather,
official mandi prices, and verified TNAU/ICAR guidance — never in unsourced
LLM knowledge. A non-profit research project (IIT Madras / TDU ethics review
pending). Live at [agrilens-498715.web.app](https://agrilens-498715.web.app).

## How it works

```
Farmer (phone browser or Android app, Tamil/English voice)
   │
   ▼
Flutter app ── Firebase Auth (username/password) ── Firestore (profile, consent)
   │  POST /voice /text /tts /advisories   (Firebase ID token verified server-side)
   ▼
Voicebot (FastAPI, Cloud Run)
   ├── STT: Google Cloud Speech — primary language follows the farmer's setting
   ├── LLM: function calling only, no free recall — model selectable via
   │        VOICEBOT_MODEL (10 models / 5 providers, see model_registry.py):
   │     • get_crop_advisory / get_livestock_advisory → today's parsed govt bulletin
   │     • get_weather_forecast → Open-Meteo live (5-day + farming implications)
   │     • get_market_price → official Agmarknet mandi prices (data.gov.in)
   │     • get_general_advice → curated TNAU/ICAR data (verified fallback)
   ├── TTS: Google Chirp3-HD neural voice (default, ~1s) with Gemini/Edge alternates
   └── Research storage (GCS): PII-stripped transcripts only — no audio in any form

Bulletin pipeline (independent services, 6-hourly via GitHub Actions):
   IMD Agrimet PDF → agromet_scraper → pdf_pipeline (Gemini parse) → GCS latest.json
```

**Anti-hallucination design.** The LLM must call a tool before making factual
claims, and tools return explicit "not available" signals. When the daily
bulletin has no answer, the fallback is curated TNAU/ICAR data shipped with
the container ([generic_advice.json](services/voicebot/data/generic_advice.json)) —
not model memory. Sourcing status for every data item:
[DATA_REQUIREMENTS.md](DATA_REQUIREMENTS.md).

**Model evaluation.** The advisory LLM is swappable with one env var
(`VOICEBOT_MODEL`) across Gemini, Claude, GPT, Llama, Gemma, Mistral, and
Qwen variants, and [services/eval/](services/eval/) benchmarks all 10 on PDF
parsing and end-to-end advisory behaviour (tool choice, hallucination,
language compliance, latency, cost). Every request also appends anonymized
technical metrics (stage latencies, tokens, tool usage) to a JSONL log,
auto-separated into `metrics/prod/` (field traffic) vs `metrics/demo/` (our
testing). How to run and analyse:
[services/eval/INSTRUCTIONS.md](services/eval/INSTRUCTIONS.md).

**Privacy (DPDPA 2023).** No PII is collected at sign-up — accounts are a
username + password only, with a randomly-generated farmer ID unrelated to
either. Audio is never stored in any form (not even de-identified) — it
exists only transiently during speech-to-text. Transcripts are PII-stripped
(regex + LLM redaction, flagged when incomplete). Farmers consent at sign-up
and can erase everything (30-day deletion pipeline). Details in
[CONTEXT.md](CONTEXT.md).

## Repository layout

| Path | What it is |
|---|---|
| [mobile/](mobile/) | Flutter app — auth, onboarding, voice chat, live advisories, profile ([setup guide](mobile/SETUP.md)) |
| [services/voicebot/](services/voicebot/) | Main FastAPI backend: STT → LLM tools → TTS, farmer memory, de-identification |
| [services/eval/](services/eval/) | 10-model benchmarks + golden dataset ([instructions](services/eval/INSTRUCTIONS.md)) |
| [services/agromet_scraper/](services/agromet_scraper/) | Fetches the IMD district bulletin PDF (6-hourly, GitHub Actions) |
| [services/pdf_pipeline/](services/pdf_pipeline/) | Parses the bulletin PDF into structured JSON (Gemini) |
| [ml/](ml/) | Crop-risk model experiments (config-driven runs; not yet served) |
| [CONTEXT.md](CONTEXT.md) | Deep architecture, decisions, and bug-history doc |
| [DATA_REQUIREMENTS.md](DATA_REQUIREMENTS.md) | Verified-data sourcing checklist |

## Running locally

**Backend** — needs `gcloud auth application-default login` once; set
`REQUIRE_AUTH=0` to skip Firebase token checks in dev:

```bash
cd services/voicebot
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
REQUIRE_AUTH=0 .venv/bin/uvicorn main:app --reload --port 8080
```

To run against a different LLM (any name in
[model_registry.py](services/voicebot/model_registry.py)):

```bash
REQUIRE_AUTH=0 VOICEBOT_MODEL=llama-3.1-8b GROQ_API_KEY=... \
  .venv/bin/uvicorn main:app --port 8080
```

**App:**

```bash
cd mobile
flutter pub get
flutter run -d chrome          # web
flutter run --release -d android   # phone via USB
```

## Tests

```bash
cd services/voicebot && pip install pytest fastapi httpx python-multipart && pytest tests/
# 135 tests; cloud SDKs are stubbed — runs offline, no credentials needed

cd mobile && flutter test

# After every deploy: end-to-end smoke test against the live service
cd services/eval && python smoke_test.py
```

## Deploying

```bash
# Backend → Cloud Run  (--no-cpu-throttling is required: the research-data
# pipeline runs after the response and needs CPU)
cd services/voicebot
gcloud run deploy agrilens-voicebot --source . --region asia-south1 \
  --project agrilens-498715 --allow-unauthenticated --memory 1Gi --no-cpu-throttling \
  --set-env-vars "GCS_BUCKET=agrilens-all,GCP_PROJECT=agrilens-498715,FIREBASE_PROJECT=agrilens-498715,DATA_GOV_API_KEY=<your-data-gov-key>"

# App → Firebase Hosting
cd mobile && flutter build web --release --no-wasm-dry-run
cd .. && firebase deploy --only hosting,firestore:rules
```

All backend configuration is via env vars — the full table is in
[CONTEXT.md](CONTEXT.md#environment-variables-backend).

## Documentation policy

This README, [CONTEXT.md](CONTEXT.md), and
[DATA_REQUIREMENTS.md](DATA_REQUIREMENTS.md) are kept in sync with the code —
any change to architecture, endpoints, data sources, or configuration must
update them in the same commit. If you find them disagreeing with the code,
that's a bug; please open an issue.

## Team

Shreya Ashok — IIT Madras (shreya@agrilens.org)
Shruthi Kathirvel - IIT Madras
Dhruvadeepa Reddy - IIT Madras

Research conducted under TDU/IIT Madras ethics review; no real farmer data is collected until the
consent form is approved.
