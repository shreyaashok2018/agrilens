# AgriLens — Project Context File
> **How to use**: When tokens run out in a chat, paste the full contents of this file as the first message in a new chat. Claude will pick up exactly where you left off.
>
> **IMPORTANT INSTRUCTION FOR CLAUDE**: This file is `agrilens/CONTEXT.md` in the repo. After every session where something significant changes — new files, deployments, bug fixes, architecture decisions, config changes — update this file immediately. Keep the "Last updated" date current. Add new gotchas, update Next Steps, and reflect any changes to deployed URLs, schemas, or file structure. The goal is that this file always represents the current true state of the project so a new chat can resume without any re-explanation.
>
> Last updated: June 2026

---

## What Is AgriLens
Agricultural advisory platform for Tamil Nadu farmers (pilot: Vellore district).
Farmers speak Tamil into a mobile/web app, get personalised crop + livestock advisories,
weather summaries, and ML-based crop risk predictions. Backend scrapes real govt bulletins,
parses them with Gemini, and serves them via voice or text.

---

## GCP Setup
- **Personal Google account** (not workspace)
- **Project ID**: `agrilens-498715`
- **Project name**: Agrilens
- **GCS Bucket**: `agrilens-all` (single bucket, all data)
- **Region**: `asia-south1`
- **Service account**: `agrilens-scraper@agrilens-498715.iam.gserviceaccount.com`
  - Has Storage Admin on `agrilens-all`
  - JSON key stored as GitHub Secret `GCP_SA_KEY`
- **Gemini API key**: stored as GitHub Secret `GEMINI_API_KEY` and in `services/voicebot/.env`
- **Auth for local dev**: `gcloud auth application-default login` (already done)

---

## Repo Structure
```
agrilens/
├── frontend/              React/Vite web app → Firebase Hosting
│   ├── src/
│   │   ├── App.jsx        5-tab shell (Home, Crops, Ask, Advisories, Profile)
│   │   ├── api.js         All API calls (VITE_API_URL, VITE_VOICEBOT_URL)
│   │   ├── screens/       Dashboard, Advisories, CropRec, Ask, Profile
│   │   ├── data/          cropData.js, districts.js, riskConfig.js
│   │   └── styles.css     Full AgriLens design system (green theme)
│   ├── .env.local         VITE_API_URL + VITE_VOICEBOT_URL (not in git)
│   └── .env.example       Template
│
├── backend/               FastAPI main API → Cloud Run
│   ├── main.py            /health /advisories /weather /market /predict
│   ├── requirements.txt   fastapi uvicorn pydantic google-cloud-storage
│   └── Dockerfile
│
├── services/
│   ├── agromet_scraper/   Downloads PDF from IMD → GCS
│   │   ├── main.py        RUNS IN GITHUB ACTIONS — IMD URL scraper
│   │   ├── scraper.py     (legacy/alternative — NOT used in actions)
│   │   └── fastapi_runner.py  Cloud Run wrapper (if needed)
│   │
│   ├── pdf_pipeline/      Parses PDF → structured advisory JSON
│   │   ├── main.py        Orchestrator — checks if re-parse needed
│   │   ├── extractor.py   PyMuPDF text extraction from GCS PDF
│   │   └── parser.py      Gemini 2.5 Flash → structured JSON
│   │
│   └── voicebot/          STT → LLM → TTS voice assistant
│       ├── main.py        FastAPI: /voice /text /profile /health
│       ├── llm.py         Gemini function-calling, grounded responses
│       ├── stt.py         Google Speech-to-Text, auto-detects WEBM/OGG/WAV
│       ├── tts.py         Google TTS, ta-IN WaveNet female voice, MP3
│       ├── data_sources.py  Fetches advisory from GCS (5-min cache)
│       ├── farmer_memory.py Per-farmer GCS context (profile + snippets, permanent for pilot)
│       ├── session.py     In-memory multi-turn session (30-min TTL)
│       ├── advisory_handler.py  (OLD — superseded by llm.py + data_sources.py)
│       ├── test_cli.py    Interactive terminal test (no audio needed)
│       └── .env           GEMINI_API_KEY, GCS_BUCKET, GCP_PROJECT (not in git)
│
├── ml/                    ML models (Random Forest + XGBoost — TRAINED, in artifacts/)
│   ├── artifacts/models/  random_forest_model.joblib xgboost_model.joblib preprocessor.joblib
│   └── src/inference/predictor.py  Ready to wire into backend /predict
│
├── datasets/              climate_data.json crop_list.json market_data.json soil_data.json
├── .github/workflows/agromet_scraper.yml  Scrape + parse every 6h
└── CONTEXT.md             This file
```

---

## GCS Bucket Layout (`agrilens-all`)
```
agrilens-all/
├── agromet-pdfs/
│   ├── manifest.json                    SHA256 dedup tracking
│   └── vellore/{year}/{month}/          Downloaded PDFs (e.g. Vellore_20260607_184011_English.pdf)
│
├── processed/
│   ├── manifest.json                    Parse tracking
│   └── vellore/
│       ├── latest.json                  WHAT BACKEND + VOICEBOT READ
│       └── {year}/{month}/              Timestamped archive JSONs
│
└── farmers/{farmer_id}/
    └── context.json                     Per-farmer profile + conversation memory
```

---

## Advisory JSON Schema (`processed/vellore/latest.json`)
```json
{
  "district": "Vellore",
  "bulletin_no": null,
  "bulletin_date": "YYYY-MM-DD",
  "forecast_period": "DD.MM.YYYY-DD.MM.YYYY",
  "crop_advisories": [
    { "crop": "Rice", "crop_ta": "நெல்", "stage": "vegetative",
      "priority": "high|medium|low", "category": "pest|disease|irrigation|...",
      "action": "English action", "action_ta": "Tamil action",
      "reason": "English reason", "reason_ta": "Tamil reason" }
  ],
  "livestock_advisories": [
    { "animal": "cattle", "animal_ta": "மாடு", "priority": "...",
      "category": "...", "action": "...", "action_ta": "...",
      "reason": "...", "reason_ta": "..." }
  ],
  "source_pdf": "gs://agrilens-all/agromet-pdfs/vellore/...",
  "processed_at": "ISO timestamp",
  "parse_error": null  // non-null if Gemini parse failed
}
```

---

## Deployed Services
| Service | URL | Status |
|---------|-----|--------|
| Backend API | https://agrilens-backend-1080156568368.asia-south1.run.app | ✅ deployed |
| Voicebot | https://agrilens-voicebot-1080156568368.asia-south1.run.app | ✅ deployed |
| Frontend | Not on Firebase yet — run locally | 🔄 in progress |
| Scraper | GitHub Actions, every 6h | ✅ running |

---

## GitHub Actions (`agromet_scraper.yml`)
- **Runs**: every 6h + manual trigger
- **Auth**: JSON key via `GCP_SA_KEY` secret (not WIF — old project used WIF)
- **Secrets needed**: `GCP_SA_KEY`, `GEMINI_API_KEY`
- **Scrape job**: runs `services/agromet_scraper/main.py`
  - Hits `https://imdagrimet.gov.in/Services/DistrictBulletin.php?state=Tamil%20Nadu&district=Vellore&language=English`
  - SHA256 dedup — skips if same PDF
  - Uploads to `agrilens-all/agromet-pdfs/vellore/`
- **Parse job**: `if: always()` — always runs after scrape
  - Re-parses if `latest.json` has `parse_error` or empty advisories
  - Skips if latest.json is good and same PDF

---

## Voicebot Details
- **STT**: Google Cloud Speech-to-Text, `ta-IN` + `en-IN` fallback, auto-detects WEBM/OGG/WAV
- **LLM**: Gemini 2.5 Flash with function calling (anti-hallucination — must call tool before answering)
- **TTS**: Google TTS WaveNet `ta-IN-Wavenet-A` (female), MP3, 0.9x speed
- **Tools available to LLM**: `get_crop_advisory`, `get_livestock_advisory`, `get_weather_forecast`, `get_crop_prediction` (stub)
- **Crop synonym map**: handles rice/paddy/நெல்/நில் etc. in `data_sources.py`
- **Farmer memory**: permanent for pilot (no TTL), stored in `farmers/{id}/context.json`
- **Sessions**: in-memory, 30-min TTL, last 6 turns kept
- **Fallback**: if data not in advisory → uses TNAU/ICAR general knowledge, clearly says "general guidance"
- **System prompt**: Vellore Tamil dialect, 2-4 sentences (voice-optimised)

---

## Frontend Details
- **Stack**: React 19 + Vite, no router (tab state), no external UI libs
- **Env vars**: `VITE_API_URL` (backend), `VITE_VOICEBOT_URL` (voicebot)
- **Local URLs**: backend=localhost:8080, voicebot=localhost:8081, frontend=localhost:5173
- **Ask screen**: hold 🎙 to record (WEBM), sends to `/voice`, plays back MP3 + shows text
- **CORS**: backend allows localhost:5173 — update `ALLOWED_ORIGINS` env var when Firebase URL known

---

## Backend `/predict` Endpoint
- **Currently STUB** — returns fake rankings
- **To wire up real ML**: uncomment lines in `backend/main.py` that import `AgriLensPredictor`
  from `ml/src/inference/predictor.py`. Models are trained and in `ml/artifacts/models/`.
  Just needs integration — the comment in `backend/main.py` shows exactly what to do.

---

## How to Run Locally
```bash
# 1. Backend (port 8080)
cd backend && pip3 install -r requirements.txt
uvicorn main:app --port 8080 --reload

# 2. Voicebot (port 8081)
cd services/voicebot && pip3 install -r requirements.txt
# make sure .env has GEMINI_API_KEY, GCS_BUCKET=agrilens-all, GCP_PROJECT=agrilens-498715
uvicorn main:app --port 8081 --reload

# 3. Frontend (port 5173)
cd frontend && npm install
# .env.local must have VITE_API_URL=http://localhost:8080 VITE_VOICEBOT_URL=http://localhost:8081
npm run dev

# 4. Voicebot text-only test (no audio, no server needed)
cd services/voicebot && python3 test_cli.py
# Commands: memory | profile paddy groundnut | clear | quit
```

---

## APIs That Need Enabling in GCP
```bash
gcloud services enable speech.googleapis.com          # STT
gcloud services enable texttospeech.googleapis.com    # TTS
gcloud services enable aiplatform.googleapis.com      # Vertex AI (fallback)
gcloud services enable run.googleapis.com             # Cloud Run
gcloud services enable cloudbuild.googleapis.com      # Build
gcloud services enable cloudscheduler.googleapis.com  # Scheduler (future)
```

---

## Deploy Commands
```bash
# Backend
cd backend
gcloud run deploy agrilens-backend --source . --region asia-south1 \
  --allow-unauthenticated \
  --set-env-vars GCS_BUCKET=agrilens-all,GCP_PROJECT=agrilens-498715,ALLOWED_ORIGINS=https://YOUR_FIREBASE_URL \
  --service-account agrilens-scraper@agrilens-498715.iam.gserviceaccount.com

# Voicebot
cd services/voicebot
gcloud run deploy agrilens-voicebot --source . --region asia-south1 \
  --allow-unauthenticated \
  --set-env-vars GCS_BUCKET=agrilens-all,GCP_PROJECT=agrilens-498715,GEMINI_API_KEY=YOUR_KEY \
  --service-account agrilens-scraper@agrilens-498715.iam.gserviceaccount.com
```

---

## Known Issues / Gotchas
1. `advisory_handler.py` in voicebot is OLD — superseded by `llm.py` + `data_sources.py`. Don't edit it.
2. `scraper.py` in agromet_scraper is NOT used by GitHub Actions — `main.py` is. Both exist.
3. `frontend/src/legacy/` has V1 of the app (full form UI) — keep for reference, don't delete.
4. Farmer memory has NO TTL in pilot phase — permanent storage for research analysis.
5. `/predict` endpoint is stubbed — wire in real ML from `ml/src/inference/predictor.py` when ready.
6. Weather (`/weather`) and market (`/market`) endpoints are stubs — connect IMD + Agmarknet later.
7. Firebase Hosting not set up yet — frontend only runs locally. Firebase init was in progress.
8. Old workspace GCP project (`active-guild-497608-d3`) — should stop old Cloud Scheduler to avoid billing.
9. Domain bought on old workspace account — transfer it before closing that account.
10. `extractor.py` manifest format: each entry is a dict `{"blob": "...", "sha256": "..."}` — `entries[-1]["blob"]` is CORRECT.

---

## Next Steps (Pending)
- [ ] Finish Firebase Hosting setup (`firebase init hosting` → connect GitHub → auto-deploy)
- [ ] Update CORS on backend after Firebase URL is known
- [ ] Wire real ML predictor into `/predict` endpoint
- [ ] Connect IMD weather API to `/weather` endpoint
- [ ] Connect Agmarknet to `/market` endpoint
- [ ] Set up Cloud Scheduler in new GCP project for scraper (currently only GitHub Actions)
- [ ] Add Firebase Auth for real farmer IDs
- [ ] Migrate farmer memory from GCS to Firestore when scaling
- [ ] Add Tirupathur district (verify PDF filename spelling on TNAU/IMD first)
- [ ] Transfer domain from old workspace account
