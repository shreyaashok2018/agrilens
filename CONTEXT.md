# AgriLens — Full Project Context

This document describes every layer of the AgriLens codebase: what it is, why it exists, how it works,
where each file lives, what bugs have been fixed, and what still needs improvement. It is intended as a
prompt-ready context document for an AI model to reason about and improve the code.

---

## What AgriLens Is

AgriLens is a **voice-first agricultural advisory app** for small-scale farmers in Vellore district,
Tamil Nadu. It is a **non-profit research project** run by Shreya Ashok (shreya@agrilens.org /
ee25b126@smail.iitm.ac.in, IIT Madras). The app is live at https://agrilens-498715.web.app.

### Mission
Tamil Nadu farmers — especially those with low literacy or limited smartphone experience — should be
able to ask farming questions in their own language and get accurate, locally-relevant advisory
responses. Designed to be used in the field, by voice, with minimal friction.

### Research Goals
- Collect de-identified voice + transcript data from farmers during the pilot season
- Validate whether an LLM + domain-grounded tool-call architecture provides genuinely useful advisory
  responses
- Study farmer interaction patterns (crop questions, pest reports, irrigation timing)
- Ensure full DPDPA 2023 compliance: informed consent, right to erasure within 30 days

---

## System Architecture

```
Farmer (phone browser)
    │  HTTPS
    ▼
Firebase Hosting  ──  Flutter Web app (dart2js release build)
    │
Firebase Auth (Email/Password, username-based)  ──  UID
    │
Cloud Firestore  ──  farmers/{uid}  ──  profile, consent_given_at, updated_at
    │
Flutter app  ──  POST /voice /text /tts /profile /delete_account  ──►
                                                                    │
                                                        Cloud Run (asia-south1)
                                                        agrilens-voicebot
                                                        FastAPI / Python 3.12
                                                                    │
                                          ┌─────────────────────────┤
                                          │                         │
                                Google Cloud Speech          Gemini 2.5 Flash
                                   (STT, ta-IN)            (LLM, function-calling)
                                          │                         │
                                Google Cloud TTS           GCS bucket: agrilens-all
                                   (Tamil speech)
                                                                    │
                                    {env} = prod (real farmers) | demo (team/testing)
                                             farmers/{env}/{uid}/context.json
                                             farmers/{env}/{uid}/audio/YYYY-MM-DD/{session}_{HHMMSS}_{rand}.wav
                                             farmers/{env}/{uid}/transcripts/YYYY-MM-DD.jsonl
                                             deleted_farmers/{env}/{uid}/  (post-deletion archive)
                                             metrics/{env}/YYYY-MM-DD.jsonl  (per-request technical stats)
```

### Key design decisions
- **No raw audio stored.** Audio is de-identified (McAdams spectral warp + pitch shift) before GCS upload.
- **No raw transcripts stored.** Text is de-identified (regex PII strip + Gemini redaction) before NDJSON.
- **Firestore is source of truth for profile.** GCS `context.json` is the voicebot's working copy; synced on every profile save.
- **LLM uses function calling, not RAG.** Gemini MUST call tools before answering factual questions. Cannot hallucinate crop advisories — tools return explicit "not available" signals.
- **Bilingual throughout.** Tamil is primary. Language toggle (ta/en) always visible; flips all UI strings instantly.
- **Dual-sink UI telemetry.** app_events.dart sends each UI event to the research pipeline
  (/app_events → metrics/{env}/, PII-free, paper source-of-truth) AND to Firebase Analytics
  (`al_`-prefixed events, consent v3) for visual dashboards.
- **Offline-first profile.** Firestore offline persistence is enabled on all platforms (main.dart): profile
  reads serve from the on-device cache and offline edits queue + auto-sync when signal returns. Voice
  queries inherently need network (cloud STT/LLM); the voicebot's GCS profile copy is re-pushed on every
  app launch to heal syncs missed while offline.
- **Voice on web via WEBM_OPUS.** Flutter's `record` package `start()`/`stop()` drives the browser MediaRecorder; `stop()` returns a blob URL whose bytes are fetched. (`startStream()` is NOT supported by record's web implementation.) STT auto-detects format via magic bytes.

---

## GCP Project

- **Project**: agrilens-498715
- **Region**: asia-south1 (Cloud Run), us-central1 (Gemini Vertex fallback)
- **GCS Bucket**: agrilens-all
- **Firebase Project**: agrilens-498715
- **Cloud Run service**: agrilens-voicebot
- **Live URL**: https://agrilens-498715.web.app
- **Backend URL**: https://agrilens-voicebot-1080156568368.asia-south1.run.app

---

## Repository Structure

```
agrilens/
├── CONTEXT.md                           ← this file
├── README.md                            ← public-facing overview (keep updated!)
├── DATA_REQUIREMENTS.md                 ← verified-data sourcing checklist
├── firebase.json                        ← hosting config + cache headers
├── firestore.rules                      ← Firestore security rules
├── AgriLens_Consent_Form_v3_DRAFT.docx  ← DPDPA consent form (pending TDU ethics review)
├── AgriLens_Human_Evaluator_Guide_v2.docx ← human-evaluation protocol
├── services/
│   ├── voicebot/                        ← FastAPI backend (Cloud Run)
│   │   ├── main.py                      ← all endpoints (auth, voice, text, tts, advisories)
│   │   ├── model_registry.py            ← VOICEBOT_MODEL toggle: 10 LLMs, 5 providers
│   │   ├── llm.py                       ← function-calling loop (Gemini native + OpenAI-format)
│   │   ├── stt.py                       ← Google Cloud Speech, auto-detects format + language
│   │   ├── tts.py                       ← Google Chirp3-HD TTS (default, fast) / Gemini / Edge chain
│   │   ├── data_sources.py              ← bulletin, weather, mandi prices, TNAU fallback
│   │   ├── farmer_memory.py             ← GCS read/write, profile upsert, snippet store
│   │   ├── deidentify.py                ← text PII redaction
│   │   ├── session.py                   ← in-memory conversation history
│   │   ├── data/generic_advice.json     ← curated TNAU/ICAR fallback data
│   │   ├── requirements.txt / Dockerfile
│   │   ├── test_cli.py                  ← local CLI for testing
│   │   └── tests/                       ← pytest suite (GCP SDKs stubbed; runs offline)
│   ├── eval/                            ← 10-model benchmarks (see eval/INSTRUCTIONS.md)
│   ├── pdf_pipeline/                    ← agromet PDF → Gemini → processed/vellore/latest.json
│   └── agromet_scraper/                 ← scrapes govt agromet bulletins into GCS (6-hourly,
│                                           GitHub Actions); also fetch_mandi.py and
│                                           fetch_imd_weather.py — both run on the
│                                           agrilens-fetcher VM's cron, not GitHub Actions
│                                           (GitHub runner IPs get blocked/need a static IP)
├── ml/                                  ← crop-risk model experiments (config-driven runs)
└── mobile/                              ← Flutter app (mobile/test/ has model unit tests)
    ├── pubspec.yaml
    └── lib/
        ├── main.dart                    ← app entry, AuthGate, _ProfileLoader
        ├── firebase_options.dart
        ├── models/
        │   └── farmer_profile.dart      ← FarmerProfile + kCrops/kLivestock/kSoilTypes
        ├── services/
        │   ├── profile_service.dart     ← Firestore CRUD
        │   ├── api_service.dart         ← HTTP client for voicebot endpoints
        │   ├── audio_service.dart       ← mic recording + TTS playback
        │   ├── platform_file.dart       ← conditional export
        │   ├── platform_file_mobile.dart
        │   └── platform_file_web.dart
        └── screens/
            ├── auth_screen.dart         ← username/password + DPDPA consent + language toggle
            ├── onboarding_screen.dart   ← 4-step profile wizard
            ├── nav_shell.dart           ← AppBar + bottom nav + IndexedStack
            ├── home_screen.dart         ← Vaani voice chat
            ├── advisories_screen.dart   ← live weather + IMD warnings + mandi prices + govt bulletin
            └── profile_screen.dart      ← editable profile + delete account
```

---

## Flutter App — File by File

### `main.dart`
- `AgriLensApp`: MaterialApp, green theme (#2D6A4F), routes: `'/'`→`AuthGate`, `'/home'`→`NavShell`.
- `AuthGate`: StatelessWidget. `StreamBuilder<User?>` on `authStateChanges()`. Renders `AuthScreen` when
  logged out, or `_ProfileLoader(key: ValueKey(uid))` when logged in.
- `_ProfileLoader`: **StatefulWidget** (critical). Stores `Future<FarmerProfile?>` in `initState` — the
  `_future` field is never replaced on rebuild. `FutureBuilder` always gets the same future object, so
  it never resets to waiting. Renders `OnboardingScreen` if profile incomplete, else `NavShell`.
  Keyed by uid so it remounts on login change.
- Error handlers in `main()`: `FlutterError.onError` + `PlatformDispatcher.instance.onError` render
  a red `SelectableText` over the whole app — converts silent blank screens to visible errors on web.

### `models/farmer_profile.dart`
- `FarmerProfile`: mutable class. Fields: uid, name, taluk, farmSizeAcres, soilType,
  primaryCrops (List<String>), primaryLivestock (List<String>), language ('ta'|'en'),
  profileComplete, createdAt. No `village` field (removed entirely, 2026-08 — see bug #16).
- Custom crops/livestock stored as `'custom:Name'` strings in the lists.
- `fromFirestore(uid, data)` / `toFirestore()`: Firestore serialization. Firestore field names use
  snake_case: `farm_size_acres`, `soil_type`, `primary_crops`, `primary_livestock`, `profile_complete`,
  `updated_at`, `created_at`, `consent_given_at`. `toFirestore()` actively deletes any stale `village`
  value with `FieldValue.delete()` on every save, scrubbing pre-2026-08 data going forward.
- `toApiJson()`: Voicebot API fields: `farmer_id`, `taluk?`, `farm_size_acres?`,
  `soil_type?`, `crops_sown?`, `livestock?`, `language`. Null/empty fields omitted. **`name` is
  deliberately excluded** (2026-08) — it stays in Firestore only; the backend no longer
  personalizes replies with it, so there's nothing for it to leak into stored transcripts/snippets.
- `hasBasicInfo`: name non-empty AND (primaryCrops OR primaryLivestock non-empty).
- `kCrops`: 15 Vellore district crops. Keys: groundnut, rice, finger_millet, sorghum, pearl_millet,
  maize, sugarcane, cotton, tomato, brinjal, onion, turmeric, banana, mango, tamarind.
- `kLivestock`: cattle, buffalo, goat, sheep, country_chicken, duck, pig, ox.
- `kSoilTypes`: red, black, alluvial, sandy_loam, clay_loam.

### `services/profile_service.dart`
- `load(uid)` → Firestore get → `FarmerProfile?`
- `save(profile)` → Firestore `set(merge: true)` with `toFirestore()`
- `saveConsentTimestamp(uid)` → merges `consent_given_at: serverTimestamp()`
- `stream(uid)` → real-time Firestore stream (defined but unused in current app flow)

### `services/api_service.dart`
- `_voicebotUrl`: `https://agrilens-voicebot-1080156568368.asia-south1.run.app`
- Auth: Firebase ID token in `Authorization: Bearer <token>` header on all requests.
- `sendVoice(bytes, mimeType, {language})`: multipart POST `/voice`. Fields: farmer_id, session_id,
  language. File: `recording.webm|wav|m4a` with correct Content-Type.
- `sendText(text)`: JSON POST `/text`.
- `fetchTts(text)`: JSON POST `/tts` → raw MP3 Uint8List.
- `syncProfile(profile)`: JSON POST `/profile` with `toApiJson()`. Best-effort.
- `deleteAccount(uid)`: JSON POST `/delete_account`. Must complete before Firebase Auth deletion.
- `clearSession()`: nulls `_sessionId`.
- `VoiceResponse`: `{transcript, response, sessionId?, sttError}`.

### `services/audio_service.dart`
Recording:
- **Web**: `startRecording()` calls `AudioRecorder.start(RecordConfig(encoder: AudioEncoder.opus,
  numChannels: 1), path: '')` — MediaRecorder outputs WEBM_OPUS. `stopRecording()` gets a `blob:` URL
  from `_recorder.stop()` and fetches its bytes over HTTP. (`startStream()` throws
  "Stream not supported" on web — mobile-only API.)
- **Mobile**: `startRecording()` writes WAV (16kHz, mono) to temp file path. `stopRecording()` reads +
  deletes file, returns bytes.
- `mimeType` getter: `'audio/webm'` on web, `'audio/wav'` on mobile.
TTS playback:
- **Web**: native `<audio>` element via `platform_file_web.playAudioBytes(bytes,
  mime)` (Blob URL, completes on `ended`, revoked after). just_audio's web
  backend is NOT used for TTS — it replayed the opening of each clip (its
  `play()` resolves before the clip ends and its element handling restarts
  short MP3s). Verified with an event trace: one play → one ended, no seeks.
- **Mobile**: write temp MP3, `AudioSource.file(path)`, delete on completion.
- All recorder/player instances lazy-init.
- **Fast start** (home_screen `_splitForTts`/`_playMessage`): synthesis time grows
  with text length, so answers ≥120 chars are split at the first sentence boundary
  into two `/tts` requests fired in parallel; the short first clip plays while the
  rest synthesizes. Clips cached per bubble (`ChatMessage.ttsClips` + `ttsLang`);
  toggle-mismatch replays go as one request so translation sees the full text.

### `screens/auth_screen.dart`
- Username + password fields, always both visible. One submit button whose label/action switches
  between sign-in and create-account (`_creatingAccount` bool); a toggle link switches modes.
- No phone number, no OTP, no SMS/Play Integrity/reCAPTCHA involved at all — Firebase Email/Password
  provider under the hood, using a synthetic `{username}@agrilens.local` address the farmer never
  sees. `_authDomain` in this file MUST stay in sync with the backend's `USERNAME_AUTH_DOMAIN`
  (`main.py`). Firebase's own UID (random, provider-agnostic) is the farmer identifier — no extra
  hashing needed for the "random and unrelated to PII" requirement.
- `_usernameRe`/`_passwordError()` validate client-side; `_friendlyAuthError()` maps Firebase auth
  error codes to bilingual messages — deliberately generic for wrong-username/wrong-password
  ("Invalid username or password") to avoid username enumeration.
- `_consentGiven` bool: CheckboxListTile with tappable link to `_ConsentSheet` bottom sheet, shown
  only when creating an account. Submit disabled until checked.
- On successful sign-in/create, calls `ProfileService.saveConsentTimestamp(uid)`.
- `_ConsentSheet`: bilingual (English primary), 5 sections — About, What we collect (username +
  password only — no name/phone required), Audio (STT-only, never stored in any form — only the
  de-identified transcript is kept), Rights (30-day erasure, DPDPA 2023), Voluntary.
- Firebase re-uses its persisted session across app restarts — no re-login required unless the app
  itself is deleted/reinstalled (`FirebaseAuth.instance.authStateChanges()` in `main.dart` gates
  `AuthGate`, so a valid session skips straight past `AuthScreen`).

### `screens/onboarding_screen.dart`
- 4-step `PageView` (NeverScrollableScrollPhysics).
- Step 1: Name* (required), Taluk. (No Village field — removed 2026-08, see bug #16.)
- Step 2: Farm size (acres), Soil type (FilterChips).
- Step 3: Crops (FilterChips from kCrops + custom text field). At least one required.
- Step 4: Livestock (FilterChips + custom text field) + Language selector (Tamil/English buttons).
- Language toggle always in header. On finish: `ProfileService.save` → `ApiService.syncProfile`
  (5s timeout) → `Navigator.pushReplacementNamed('/home', {profile, firstRun: true})`.
- Custom items stored as `'custom:Name'` in primaryCrops/primaryLivestock.

### `screens/nav_shell.dart`
- Owns AppBar (green) + `IndexedStack` (3 tabs, all alive) + `NavigationBar`.
- `_profile` in state; set from `widget.profile` in `initState`. Only updated by `_onProfileUpdated`.
- `_toggleLanguage()`: flips `_profile.language`, fire-and-forgets Firestore + voicebot sync.
- `_onProfileUpdated(updated)`: `setState(() => _profile = updated)` from ProfileScreen save.
- Tab 0: HomeScreen (voice chat), Tab 1: AdvisoriesScreen, Tab 2: ProfileScreen.
- Language toggle pill in AppBar always visible.

### `screens/home_screen.dart`
- Chat interface with message bubbles.
- **Voice**: `GestureDetector` `onLongPressStart`/`onLongPressEnd` → hold-to-record. Works on web
  (WEBM_OPUS via MediaRecorder) and mobile (WAV via file).
- **Text**: TextField + send button → `/text` endpoint.
- `_handleResponse(resp)`: adds transcript + response bubbles, plays TTS (failure non-fatal).
- First-run greeting (`firstRun: true`): Tamil welcome injected into chat referencing name + crops.
- Incomplete profile banner (yellow) if `!profile.hasBasicInfo`.
- Error bar shows below chat on API failure.

### `screens/profile_screen.dart`
- Sections: Personal Info, Farm Details, Crops, Livestock, Account.
- State: `_profile` (local copy), text controllers (name, taluk, size), `_saving`, `_changed`,
  `_deleting`.
- `_syncFromWidget()`: `_profile = widget.profile` + populate controllers. Called in `initState`.
- `didUpdateWidget`: if `!identical(widget.profile, _profile)` → `setState(_syncFromWidget + _changed=false)`.
  Else if language changed → update language only.
- **Auto-save (no Save button)**: chip taps save immediately; text fields save 900ms after typing
  pauses (debounced). A small status pill shows Saving…/Saved/"Saved on phone — will sync when
  online". Save = Firestore write with 3s timeout; a timeout means offline → the write is already
  queued in the local cache and syncs automatically (offline persistence).
- **Delete account**: two confirmation dialogs → `ApiService.deleteAccount(uid)` → Firestore delete →
  Firebase Auth delete (handle `requires-recent-login`) → `clearSession()` + `signOut()`.

---

## Backend — File by File

### `main.py`
FastAPI app with CORS middleware (Firebase + localhost origins).

**`POST /voice`** — production voice pipeline:
1. Read audio multipart, check non-empty
2. `transcribe_audio(audio_bytes)` → text or ""
3. If empty: background-store de-id audio, return `{stt_error: true, response: bilingual error msg}`
4. `load_context(farmer_id)` → GCS profile + snippets
5. `format_for_prompt(ctx)` → injected context string
6. `generate_response(query, session, farmer_context)` → Tamil advisory text
7. Background `_background_audio_pipeline`: de-id audio → GCS WAV, de-id transcript → GCS NDJSON, extract facts → GCS context.json
8. Return `{transcript, response, session_id, stt_error: false}`

**`POST /text`** — dev/testing, text-only LLM pipeline. Background: fact extraction + transcript store.

**`POST /tts`** — text → speech via the engine chain in `tts.py` (Google Chirp3-HD
default, ~1s). If the text's script doesn't match the requested `language` (farmer flipped the
EN/TA toggle, then tapped 🔊 on an old bubble), `maybe_translate` translates it
first (gemini-2.5-flash) and the spoken text is returned base64-encoded in the
`X-Spoken-Text` response header (CORS-exposed) so the app can update the bubble
to match the audio. Translation failures speak the original text.

**`POST /profile`** — `ProfileUpdate` Pydantic model: farmer_id, taluk?,
farm_size_acres?, soil_type?, crops_sown?, livestock?, language?. No `name`/`village` fields
(2026-08, see bug #16) — if an old app build still sends them, Pydantic silently drops the
unrecognized fields, so they never reach `upsert_profile`. Calls `upsert_profile`.

**`POST /delete_account`**:
1. `_move_gcs_folder(farmer_id)`: copy `farmers/{uid}/` → `deleted_farmers/{uid}/`, delete originals
2. Background: `_send_deletion_alert()` → `log.warning("DELETION ALERT ...")` with uid, timestamp, blob count, GCS path

**`GET /health`** → `{status: ok}`

Env: `GCS_BUCKET`, `GCP_PROJECT`, `ALERT_EMAIL`, `GEMINI_API_KEY` (optional), `ALLOWED_ORIGINS`, `PORT`.

### `stt.py`
Auto-detects format from magic bytes: WEBM (`\x1a\x45\xdf\xa3`), OGG (`OggS`), WAV (`RIFF`).
`RecognitionConfig`: `language_code=ta-IN`, `alternative_language_codes=[en-IN]`, `model=latest_long`,
`enable_automatic_punctuation=True`. Runs TWO full recognitions in parallel (ta-IN-primary,
en-IN-primary) and keeps the higher-confidence transcript — costs 2x STT billing per turn
(same wall-clock latency, since they run concurrently) in exchange for not mangling
code-switched speech into one language's script. `transcribe_audio()` returns just the
transcript string (back-compat); `transcribe_audio_detailed()` returns an `SttResult`
(`text, winner_lang, ta_confidence, en_confidence`) — `main.py`'s `/voice` handler uses the
detailed form and logs `stt_winner_lang/stt_ta_confidence/stt_en_confidence` to metrics, so
real usage data (how often the non-app-language pass wins, i.e. how often farmers
code-switch) can inform whether migrating to Chirp 3's native single-request multilingual
recognition (V2 API, `language_codes=["auto"]` or `["ta-IN","en-IN"]`) is worth the migration
— not yet done; logged for evidence-based prioritization first.

### `tts.py`
Pluggable engines via `TTS_ENGINE`: `google` (**default** — Google Cloud TTS with
Chirp3-HD voices, `ta/en-IN-Chirp3-HD-Aoede`, MP3) → `gemini` (native Gemini TTS,
WAV) → `edge` (free MS neural, A/B). Default is Google Chirp3-HD because it's HD
quality (same "Aoede" voice as Gemini) but ~1s latency vs Gemini's 5-10s — critical
for a voice-first app. Chirp3-HD rejects the `pitch` param (only `speaking_rate`).
Also `maybe_translate(text, language)` — Tamil-script-ratio detection + Gemini
translation for toggle-mismatch replays (see `POST /tts` above).

### `llm.py`
Gemini 2.5 Flash with function calling (AUTO mode). Tools:
- `get_crop_advisory(crop_name)` — fetch today's advisory for a crop
- `get_livestock_advisory(animal_type)` — fetch advisory for livestock
- `get_weather_forecast()` — Vellore weather this week (Open-Meteo, live)
- `get_weather_warning()` — official IMD 5-day warning + rainfall-vs-normal +
  nowcast for Vellore (2026-08 — see "IMD official weather" under
  `data_sources.py` below). System prompt rule 10 tells the model to mention
  an active warning proactively, not just when asked.
- `get_crop_prediction(crop_name)` — yield/disease-risk prediction

Agentic loop (max 4 rounds): generate_content → check for function_calls → execute → append results → repeat until text response. Tool-call turns are ephemeral (not saved to session history). Only clean user text + final model text stored.

System prompt: speak in simple Vellore Tamil, keep to 2-4 sentences, never fabricate dosages/prices, call tools first, personalise from farmer context if available.

Fallback: `GEMINI_API_KEY` env var for local dev; Vertex AI workload identity on Cloud Run.

### `farmer_memory.py`
GCS-backed farmer context. Storage: `gs://agrilens-all/farmers/{env}/{farmer_id}/context.json`.
No audio is ever written in any form (raw or de-identified) — audio exists only transiently in
memory during STT and is discarded right after (2026-08, replaces the old McAdams-warped-audio
pipeline entirely; `audio_deidentify.py`/`store_audio()` are deleted, not just unused).

All timestamps in this file (`updated_at`, snippet `created_at`, `recent_turns[].ts`) are
**truncated to the hour** (`_hour_iso()`: minutes/seconds/microseconds zeroed) — a privacy
measure so no record pins a farmer's exact activity time. This widens the session-continuity
recovery window in `main.py` (see `session.py` below) to ~2h to absorb the up-to-1h precision
loss the truncation itself introduces.

Schema:
```json
{
  "farmer_id": "...",
  "updated_at": "ISO timestamp, hour-truncated",
  "profile": {
    "taluk": null, "district": "Vellore",
    "language": "ta", "farm_size_acres": null, "soil_type": null,
    "crops_sown": [], "livestock": []
  },
  "snippets": [
    {"text": "...", "crop": "paddy|null", "category": "irrigation|pest|disease|fertilizer|harvest|crop_stage|weather|general", "created_at": "ISO, hour-truncated"}
  ],
  "recent_turns": [
    {"role": "user|model", "text": "de-identified turn text", "ts": "ISO, hour-truncated"}
  ]
}
```

Key functions:
- `load_context(farmer_id)` → `{profile, snippets, recent_turns}`
- `upsert_profile(farmer_id, **updates)` → merge profile fields
- `store_transcript(farmer_id, query, response)` → de-identify both → append to
  `transcripts/{env}/{uid}/{date}.jsonl` (per-day file, the ONLY durable record of a
  conversation now that audio storage is gone); ALSO calls `_append_recent_turns` with the same
  de-identified text (see `session.py` below — this is what makes conversation continuity survive
  a cold start). **If de-identification is incomplete for either side of the turn** (Gemini
  unavailable/quota/empty — see `deidentify.py` below), **the whole turn is discarded**: nothing
  is written to the transcript log or to `recent_turns`. The consent form promises only
  de-identified text is ever kept, so a partially-redacted turn (regex-only, names/locations still
  present) must never be persisted "as a best effort."
- `add_snippet(farmer_id, text, crop, category)` → returns `bool`. Skips and returns `False` on an
  exact (whitespace/case-normalized) duplicate of an existing snippet — a mechanical backstop
  behind the LLM-level dedup in `extract_and_store_facts` below. Appends + returns `True`
  otherwise, capped at 200.
- `extract_and_store_facts(farmer_id, query, response)` → prompt includes the farmer's last 15
  existing snippets with an explicit "do NOT extract anything that restates or paraphrases these"
  instruction, then Gemini JSON-extracts only genuinely NEW facts. Unlike `store_transcript`
  above, `query`/`response` here are RAW (not yet de-identified) text, so the prompt also
  explicitly forbids extracting names/addresses/ID numbers as "facts" — and as a backstop, each
  extracted fact's text is independently run through `deidentify_text()` before `add_snippet`;
  a fact is discarded (not stored) if that de-identification is incomplete, same rule as
  `store_transcript`. (Found and fixed 2026-08-04 after a live test showed a farmer's name and
  village leaking into a snippet verbatim — see bug #15.)
- `format_for_prompt(context)` → string for Gemini system prompt injection (last 10 snippets)

### `deidentify.py`
Text PII redaction:
1. Regex strip phone numbers
2. Gemini call: replace PII with [NAME], [LOCATION], [ID] while preserving farming content
- Returns `(text, fully_deidentified_bool)`; `False` if Gemini unavailable (regex-only fallback).
  The caller (`store_transcript`) discards the whole turn rather than storing this partial result —
  see above and bug #14b below.

### `session.py`
In-memory `Session` (session_id + history list) + global `SessionStore`. Wiped on a Cloud
Run cold start (routine now that `min-instances=0` in dev) or an app restart (client mints a
fresh `session_id`). **Recovery layer (2026-07):** `main._seed_session_from_recent_turns`
seeds a Session with no history from `farmer_memory.py`'s persisted, de-identified
`recent_turns` (see above) when the in-memory store has nothing — unless the last persisted
turn is older than `SESSION_TTL_SECONDS` (1800s), matching session.py's own idle-expiry rule.
A live, non-empty in-memory session is never overwritten by this. Only de-identified text is
ever persisted — consistent with the consent form's "conversation text, after names/numbers
are removed" wording; raw text still never touches disk.

### `data_sources.py`
Loads advisory data from GCS JSON files. Implements the tool functions called by the LLM.

**IMD official weather (2026-08)** — `get_weather_warning()`, plus proactive injection into
`build_prefetch_context()` and `get_advisory_bundle()`. Reads
`gs://{GCS_BUCKET}/processed/imd/vellore_latest.json`, fetched every 3h by
`services/agromet_scraper/fetch_imd_weather.py` running on the `agrilens-fetcher` VM (see
[[agrilens-fetcher-vm]] memory / `services/agromet_scraper/tls_workaround.py`'s neighbor doc) — Cloud
Run has no static outbound IP and IMD's API is IP-registered, so (same pattern as mandi prices) the
voicebot never calls `api.imd.gov.in` directly.

Snapshot shape: `{fetched_at, district, warning, rainfall, nowcast, forecast_7day}`. `forecast_7day`
(Station_Code 43303, human-readable per-day text) is captured but not yet wired into a tool — planned
follow-up to `get_weather_forecast`, likely as the primary 7-day source with Open-Meteo as an
automatic fallback if the snapshot is stale (mirrors the bulletin's own fallback pattern), not a
straight replacement — see "Known Issues" below.

**Two color scales that look identical but run opposite directions — do not conflate them:**
- `districtwarning`'s `DayN_Color`: **1=Red (most severe) → 4=Green (no warning)**
- `districtnowcast`'s `color`: **1=Green (no weather) → 4=Red (most severe)**

`_IMD_WARNING_COLOR` / `_IMD_NOWCAST_COLOR` are kept as two separate dicts specifically so this can't
get mixed up in code. Also note IMD's own field-name typos are preserved verbatim rather than
"corrected" (`"Monthly Acutual"`, `"Cumulative Departue Per"`) — these are the real API response keys.

`districtnowcast`'s `cat1`...`cat19` fields are not booleans — each holds `"0"` (inactive) or its own
code number (active), e.g. `cat7: "7"` means moderate rain is happening. `cat16` is free text for
anything uncategorized.

Prefetch behavior: `build_prefetch_context` only adds a "WEATHER WARNINGS" block when there's
something worth saying (an active hazard day, a non-Normal rainfall category, or live nowcast
conditions) — silent otherwise, to avoid "no warning" noise on every single turn. `get_advisory_bundle`
(the Advisories tab) is the opposite: always includes `weather_warning` (`None` only when the
snapshot itself is unavailable/stale), since "no active warnings today" is itself useful to show there.

### `Dockerfile`
`python:3.12-slim`. Copies all `.py` files + `data/`. No `ffmpeg`/`libsndfile1` (that was only for
librosa/soundfile, removed with `audio_deidentify.py`). `CMD uvicorn main:app --host 0.0.0.0 --port 8080`.

---

## Data Flows

### New farmer sign-up
1. Auth screen → username + password → "Create account" → consent checkbox → Firebase Auth
   `createUserWithEmailAndPassword('{username}@agrilens.local', password)` → Firebase Auth UID
   (random, provider-agnostic — the sole farmer identifier; no PII, no extra hashing)
2. `saveConsentTimestamp(uid)` → Firestore `consent_given_at`
3. `_ProfileLoader` FutureBuilder → `ProfileService.load(uid)` → null → `OnboardingScreen`
4. 4 onboarding steps → `ProfileService.save(profile)` → Firestore
5. `ApiService.syncProfile(profile)` → `POST /profile` → `upsert_profile()` → GCS `context.json`
6. `pushReplacementNamed('/home', {profile, firstRun: true})` → `NavShell` → `HomeScreen` greeting

### Voice query
1. Hold mic button → `AudioService.startRecording()` (web: MediaRecorder stream; mobile: WAV file)
2. Release → `AudioService.stopRecording()` → `Uint8List`
3. `ApiService.sendVoice(bytes, mimeType, language)` → multipart `POST /voice`
4. Backend: STT auto-detect format → transcribe → LLM function-calling loop → Tamil response text
5. Background: transcript de-id → GCS NDJSON (per-day file, the only durable turn record — no
   audio in any form is ever written); fact extraction → GCS context.json (dedup'd, hour-truncated)
6. Flutter receives `{transcript, response, stt_error}`
7. `ApiService.fetchTts(response)` → `POST /tts` → MP3 bytes
8. `AudioService.playTtsAudio(mp3)` → spoken response in chat

### Profile edit + save
1. Farmer edits chips/text fields → `_changed = true`
2. Tap "Save changes" → `_save()`
3. `_profile` updated from text controllers (cascade assign)
4. `ProfileService.save(_profile)` → Firestore
5. `ApiService.syncProfile(_profile)` → `POST /profile` → `upsert_profile()` → GCS `context.json`
6. `onProfileUpdated(_profile)` → `NavShell._onProfileUpdated` → `setState(_profile = updated)`
7. NavShell rebuilds → ProfileScreen `didUpdateWidget` → same object reference → no re-sync

### Account deletion
1. Two-step confirmation
2. `ApiService.deleteAccount(uid)` → `POST /delete_account` → GCS folder move + `log.warning("DELETION ALERT ...")`
3. Firestore `farmers/{uid}` deleted
4. Firebase Auth user deleted (or signOut if `requires-recent-login`)
5. `clearSession()` + `signOut()` → AuthGate → AuthScreen
6. Next sign-in with the same username (if re-registered): new Firebase user → new random UID →
   fresh onboarding — the deleted farmer's old data stays under `deleted_farmers/`, never rejoined

---

## Bugs Fixed (in current codebase)

### 1. AuthGate FutureBuilder reset on every rebuild (FIXED)
**Root cause**: `AuthGate` was a `StatelessWidget`. `FutureBuilder(future: ProfileService.load(uid))`
was called inside `build()`. Every time Flutter rebuilt `AuthGate` (e.g., keyboard appearing changes
MediaQuery → `AgriLensApp` rebuilds → `AuthGate` rebuilds), a new `Future` object was created.
`FutureBuilder` saw a different future → reset to `ConnectionState.waiting` → rendered `_Splash` →
Flutter unmounted `NavShell`, disposing all State. Any unsaved chip selections, text, or in-progress
edits were lost. On mobile web this fired every time the farmer tapped a text input.

**Fix**: Extracted `_ProfileLoader` as a `StatefulWidget`. Future created once in `initState` and stored
in `_future`. Build passes the same future every time → FutureBuilder never resets. Keyed by uid.

### 2. ProfileScreen.didUpdateWidget only synced language (FIXED)
**Root cause**: `didUpdateWidget` only checked `widget.profile.language != _profile.language`. If
`AuthGate` had passed a new `FarmerProfile` object (different reference), `_profile` in state still
pointed to the old object.

**Fix**: `didUpdateWidget` now checks `!identical(widget.profile, _profile)` first. If true (different
object), calls `setState(() { _syncFromWidget(); _changed = false; })`.

### 3. Voice button not working on web (FIXED)
**Root cause**: `AudioService.startRecording()` had `if (kIsWeb) throw Exception(...)` at the top.

**Fix (superseded July 2026)**: The first fix used `AudioRecorder.startStream()`, but record's web
implementation doesn't support streaming and throws "Stream not supported" at runtime. Current fix:
web uses `start()`/`stop()` (MediaRecorder → blob URL → fetch bytes). `mimeType` getter returns
`'audio/webm'` on web. Backend STT auto-detects WEBM via magic bytes.

### 4. GCS context.json not updating with new profile fields (FIXED)
**Root cause**: `FarmerProfile.toApiJson()` was missing village, taluk, livestock. `ProfileUpdate`
Pydantic model in backend was missing them too.

**Fix**: Added all three to both `toApiJson()` and `ProfileUpdate`. Extended `_EMPTY_PROFILE` in
`farmer_memory.py` to include them.

### 5. Service worker caching stale builds (FIXED)
**Root cause**: `**/*.js → immutable` rule in `firebase.json` cached `flutter_service_worker.js` for
1 year. New deployments were invisible to returning users.

**Fix**: Added specific `no-cache` overrides for `flutter_service_worker.js`, `index.html`,
`version.json`. These rules come AFTER the `**/*.js` immutable rule (later wins for same header key).

### 6. White page in regular Chrome (PARTIALLY RESOLVED)
**Root cause**: Likely IndexedDB corruption from a previous broken build cached bad state.

**Mitigation**: AuthGate FutureBuilder fix eliminates one class of white-page crashes. Error handlers
now show red error text instead of blank screen. If IndexedDB corruption persists, user must manually
delete Firebase databases in DevTools → Application → IndexedDB → delete all.

### 7. Conversation memory never worked in production (FIXED — July 2026)
**Root cause**: two half-implementations that didn't meet. The backend returned `session_id` only in
the JSON body (despite the docstring promising an `X-Session-ID` header), while the Flutter
`ApiService` only read the header and ignored the body. `_sessionId` stayed null, so every request
sent an empty session id and the backend minted a fresh UUID per turn — follow-up questions had no
context.
**Fix**: backend now sets the `X-Session-ID` response header on `/voice` and `/text`; Flutter reads
the session id from the body with the header as fallback (`_rememberSession`).

### 8. Unknown crops returned the rice advisory (FIXED — July 2026)
**Root cause**: `_expand_crop_terms` partial-match used `if key in k or k in k:` — `k in k` is always
true, so any crop missing from the synonym map matched the first group (rice). Asking about turmeric
got the rice advisory presented as ground truth.
**Fix**: `k in key`. Regression tests in `tests/test_data_sources.py`.

### 8b. Newly added crops never got market prices (FIXED — July 2026)
**Root causes** (two, stacked): `get_advisory_bundle` priced only the first 5 profile crops, so a
newly ADDED crop (appended past the cap) was silently skipped while removals visibly disappeared —
looked like a sync bug; and `_expand_crop_terms` didn't normalize underscore profile keys
(`pearl_millet` vs the synonym table's `"pearl millet"`), so millet crops never matched any market
commodity. **Fix**: cap raised to 12; keys normalized `_`→space. Regression test in
`tests/test_data_sources.py`. Note: a crop with no mandi arrivals reported *today* (statewide)
legitimately shows no price row — that's data availability, not a bug.

### 9. No backend authentication (FIXED — July 2026)
**Root cause**: the app sent a Firebase ID token but the backend never verified it — anyone could
read/write/delete any farmer's GCS data, including `POST /delete_account`.
**Fix**: `verify_uid` FastAPI dependency verifies the token signature (google-auth,
`verify_firebase_token`, audience = Firebase project) and every endpoint requires
`farmer_id == token uid` (403 on mismatch, 401 on missing/bad token). `REQUIRE_AUTH=0` bypasses for
local dev only.

### 10. Consent form contradicted actual behaviour (FIXED — July 2026; superseded — see #14)
**Root cause**: consent sheet said "we never store voice recordings", but the backend stores
de-identified (voice-disguised) WAVs in GCS for research.
**Fix (July 2026)**: consent text disclosed that anonymized audio was retained and raw audio never
was. **Superseded 2026-08**: audio storage (even de-identified) was removed entirely — see #14.
Consent text now correctly says voice is used for STT only and never stored in any form.

### 11. Jan/Feb showed "Summer" season (FIXED — July 2026)
**Root cause**: `if (m >= 10 && m <= 1)` in `advisories_screen.dart` can never be true.
**Fix**: `if (m >= 10 || m <= 2)` — Rabi wraps the new year.

### 12. Silent failure patterns in the app (FIXED — July 2026)
Profile save, onboarding finish, and account deletion all swallowed errors and reported success.
Now: Firestore save failure shows an error and keeps the Save button; delete-account aborts if the
backend call fails (otherwise GCS data would silently survive with no DELETION ALERT logged).
Onboarding also now enforces its own validation (name on step 1, ≥1 crop on step 3) with visible
error text instead of a dead button.

### 13. Backend robustness (FIXED — July 2026)
- `/voice` ran blocking STT/LLM calls directly in an async handler, freezing the event loop for all
  concurrent users — now wrapped in `run_in_threadpool`.
- `stt.py` kept only `results[0]`, truncating long utterances — now joins all result segments.
- `llm.py` crashed with a 500 when Gemini returned empty content (SAFETY / MAX_TOKENS finish
  reasons) — now falls back to the Tamil error message.
- Recording is capped at 55 s client-side with a countdown (sync STT rejects ~60 s+ audio).

### 14. Phone/OTP + de-identified audio storage replaced with username/password + text-only memory (2026-08)
Three changes, made together as a privacy hardening pass ahead of the TDU ethics review:
- **Auth**: phone number + OTP (Firebase `verifyPhoneNumber`, Play Integrity/reCAPTCHA, SMS) →
  username + password (Firebase Email/Password via a synthetic `{username}@agrilens.local`
  address the farmer never sees). No PII collected at sign-up; the farmer identifier is Firebase's
  own random UID, unrelated to the username by construction — no separate hashing step needed.
  Re-login is not required unless the app is deleted/reinstalled (Firebase persists the session).
  Account deletion is unchanged: Firebase Auth + Firestore doc removed client-side, GCS folder moved
  `farmers/{env}/{uid}/` → `deleted_farmers/{env}/{uid}/` server-side, deletion alert logged for
  manual 30-day purge (DPDPA 2023).
- **No audio storage, de-identified or otherwise**: `audio_deidentify.py` (McAdams warp) and
  `store_audio()` are deleted, not just unused. Audio now exists only transiently in memory during
  STT and is discarded immediately after — the per-day de-identified transcript
  (`transcripts/{env}/{uid}/{date}.jsonl`) is the only durable record of a conversation.
- **Timestamp + snippet hygiene in `context.json`**: all stored timestamps are truncated to the
  hour (`_hour_iso()`) rather than full precision, to avoid pinning a farmer's exact activity time;
  the session-continuity recovery window widened from 30 min to ~2h to absorb the truncation's own
  imprecision. `add_snippet()` gained a mechanical exact-duplicate backstop, and
  `extract_and_store_facts()` now feeds the farmer's existing snippets back into the Gemini prompt
  with an explicit no-duplicates instruction, so a farmer restating the same fact across turns
  ("still no rain") no longer accumulates near-identical snippets.
- Verified end-to-end against the live Cloud Run deployment post-rewrite: account creation, re-login
  with the same credentials, a real voice/text turn (no audio blob ever appears in GCS), snippet
  dedup across two differently-worded restatements of the same fact, and full account deletion
  (GCS folder moved intact, original path empty) all behaved correctly.

### 14b. Failed transcript de-identification still stored partial text (FIXED — 2026-08)
**Root cause**: when Gemini de-identification failed (unavailable/quota/empty response),
`deidentify_text` fell back to phone-number-only regex redaction and `store_transcript` still
persisted that partial result, merely flagging `fully_deidentified: false`. Names, villages, and
other PII that only Gemini's redaction pass catches would have been written to GCS in plaintext —
contradicting the consent form's promise that only de-identified text is ever kept.
**Fix**: `store_transcript` now discards the entire turn (no transcript-log line, no
`recent_turns` update) whenever either the query or the response fails full de-identification,
logging a farmer-id-only warning (no content) so the team can monitor how often it happens. The
`fully_deidentified` field is gone from the schema — every stored record is now unconditionally
fully de-identified by construction. Regression tests in `tests/test_farmer_memory.py`.

### 15. Extracted snippets could leak a farmer's name/village verbatim (FIXED — 2026-08)
**Root cause**: `extract_and_store_facts` runs on the RAW (not de-identified) query/response —
unlike `store_transcript`, it never called `deidentify_text` at all, and its prompt only said
"extract concrete facts," with no instruction excluding personal details. A live end-to-end test
(farmer says "my name is Selvam, I live near Katpadi...") produced snippets `"Farmer's name is
Selvam"` and `"Farmer is near Katpadi"` stored verbatim in `context.json` — a real PII leak found
by manual testing, not a hypothetical. No production farmer data existed yet to audit (only one
GCP-side test account); the 5 existing team-tester (`demo/`) accounts were checked and contained
no leaked PII.
**Fix**: the extraction prompt now explicitly forbids extracting names/addresses/ID numbers as
"facts," and as a backstop each extracted fact's `text` is independently run through
`deidentify_text()` before `add_snippet` — a fact is discarded, not stored, if that
de-identification is incomplete (same rule `store_transcript` follows). Regression tests in
`tests/test_farmer_memory.py`. Verified live: re-running the same test turn post-fix produced only
farming-relevant snippets ("Farmer cultivates paddy/groundnut"), no name or location.

### 16. Name-personalization leaked into stored replies even when de-identification "worked" (FIXED — 2026-08)
**Root cause**: `format_for_prompt` injected `profile.name` and `profile.village` into the LLM's
system prompt so replies could be personalized ("Ddr, for your paddy crop..."). Live testing found
the name surviving in `recent_turns` even after de-identification ran and reported success — a
short, unusual name like "Ddr" isn't always recognized by Gemini's redaction pass as a person's
name, so generic LLM-based redaction alone isn't fully reliable for it. Found via real usage
(a live team-tester profile), not synthetic testing.
**Fix**: personalization-by-name was dropped entirely rather than patched — `format_for_prompt` no
longer includes the farmer's name or village at all, so there's nothing for a reply to leak.
Concretely: `name` is excluded from `FarmerProfile.toApiJson()` (mobile) and from `ProfileUpdate`
(backend) — it now lives in Firestore only and never reaches this backend, transiently or
otherwise. `village` was removed from the schema entirely (mobile onboarding/profile-edit UI,
Firestore, GCS) — taluk + the fixed district ("Vellore") are coarse enough to stay non-identifying
while still giving useful advisory context; `toFirestore()` actively deletes any stale `village`
value on every save. The "PROFILE INCOMPLETE — ask for the farmer's name" conversational nudge was
also removed, since the backend can no longer tell whether a name was given (and doesn't need to).
Verified live: a profile update sending `name`/`village` had both silently dropped
(`updated_fields` excluded them, `context.json` has no such keys), and a follow-up voice/text
turn produced a generic, non-personalized reply. Regression tests in `tests/test_farmer_memory.py`,
`tests/test_main_api.py`, and `mobile/test/farmer_profile_test.dart`.
**Also cleaned up while fixing this**: 3 leftover phone-auth test accounts (from before the
username/password migration) and 1 orphaned GCS-only folder, hard-deleted from Firebase Auth,
Firestore, and GCS (both prod/ and demo/) — these were internal test data, not real farmer
records, so the 30-day `deleted_farmers/` grace period didn't apply. `DEMO_USERNAMES` updated with
the real usernames the team is now testing with, so future test traffic routes to `demo/` instead
of `prod/`.

---

## Known Issues / Improvement Areas

### Architecture
- **In-memory sessions lost on pod restart** (mitigated 2026-07): Cloud Run scales to zero;
  session history is wiped. `main._seed_session_from_recent_turns` now recovers the last ~6
  turns from `farmer_memory.py`'s persisted `recent_turns` (de-identified, hour-truncated
  timestamps — see `session.py` docs above, `RECENT_TURNS_MAX_AGE_HOURS`). Not a full fix:
  concurrent sessions for the same farmer (e.g. web + phone open at once) could cross-contaminate
  on a cold-start recovery; low-probability at pilot scale, not handled.
- **GCS transcript append is read-modify-write**: `store_transcript` downloads + re-uploads the whole
  JSONL file per append. Fine for pilot; use GCS compose or BigQuery streaming at scale.
- **Advisory data is static JSON**: No automated refresh from agromet bulletins. Data goes stale.
- **No STT language hint**: `transcribe_audio` always uses ta-IN + en-IN regardless of farmer's language
  preference. Should pass the farmer's language to influence STT model selection.

### UX
- **Advisories tab is static seasonal content**: now honestly labelled "general guidance, not
  today's bulletin", but should eventually render `processed/vellore/latest.json` live (the
  backend `/advisories` endpoint already serves it).
- **No offline mode**: Requires network for all features.

### Data / Privacy
- **30-day erasure not automated**: `deleted_farmers/` in GCS must be manually checked monthly.
  `log.warning("DELETION ALERT ...")` in Cloud Run logs is the only trigger. Should add a Cloud
  Scheduler job to auto-purge after 30 days.
- **Text de-identification fallback**: If Gemini is unavailable, `deidentify_text` falls back to
  regex-only (strips phone numbers only; names/locations not removed). Needs a local NER fallback.
- **Consent form pending**: `AgriLens_Consent_Form_v2_DRAFT.docx` awaits TDU ethics approval. No
  real data collection until approved. **The DOCX must be updated to match the in-app consent
  sheet, which now discloses that voice-disguised (de-identified) audio is stored for research.**

### Engineering
- **Tests**: backend suite in `services/voicebot/tests/` (pytest, GCP SDKs stubbed — runs offline);
  Flutter model tests in `mobile/test/farmer_profile_test.dart`. No widget/integration tests yet.
- **No CI/CD**: Deployment is fully manual.
- **`ProfileService.stream()`** defined but never used in the app.
- **`just_audio` on web — use a Blob URL, not a data URI** (fixed): a whole-reply MP3 as a base64
  `data:` URI is large enough that the browser plays only the first part and loops it. Web playback
  now streams from a Blob object URL (`platform_file_web.blobUrl` → revoked after playback).

---

## Deploy Commands

### Backend (Cloud Run)
```bash
cd services/voicebot
gcloud run deploy agrilens-voicebot \
  --source . \
  --region asia-south1 \
  --project agrilens-498715 \
  --allow-unauthenticated \
  --memory 1Gi \
  --no-cpu-throttling \
  --set-env-vars "GCS_BUCKET=agrilens-all,GCP_PROJECT=agrilens-498715,ALERT_EMAIL=ee25b126@smail.iitm.ac.in"
```

### Frontend (Firebase Hosting)
```bash
cd mobile
flutter pub get
flutter build web --release --no-wasm-dry-run
cd ..
firebase deploy --only hosting,firestore:rules
```

### Android APK
```bash
cd mobile
flutter build apk --release
adb install -r build/app/outputs/flutter-apk/app-release.apk
```
No special test-auth flag or Play Integrity/reCAPTCHA setup needed (2026-08, since the switch to
username/password) — Email/Password sign-in works identically on a sideloaded debug APK and on a
Play-distributed release build, so `flutter build apk --release` installs and logs in the same way
everywhere. (The old `TEST_AUTH`/Play Integrity/reCAPTCHA machinery this section used to document
was phone-OTP-specific and was removed along with phone auth itself.)

Backend deploys default to `--min-instances 0` (scale-to-zero, free when idle,
~10-15s cold start after ~15 min quiet). A warm instance costs ~₹170/day
(1 vCPU + 1 GiB, CPU always allocated) — before field visits deploy with
`MIN_INSTANCES=1 ./deploy.sh` (plan: daytime-only warm via Cloud Scheduler
during the pilot). Mandi prices come from the GCS snapshot `processed/mandi/tn_latest.json`,
refreshed 6-hourly (2026-08-07: moved off GitHub Actions, whose runner IPs were being
soft-blocked — returns 200 + zero rows — since mid-July 2026; now runs on the
`agrilens-fetcher` VM's cron instead, see "AgriLens fetcher VM" below).
`fetch_mandi.py` also refuses to overwrite a good snapshot with an empty fetch, and
fetches with no server-side state filter (this API resource hard-caps offset-based
pagination at 10,000 rows — Tamil-Nadu-wide fallback data is a partial slice of that
day's nationwide feed, not exhaustive; Vellore's own rows are fetched separately and
completely). If the snapshot ever goes stale, `refresh_mandi_local.py` remains
available as a manual fallback from any non-blocked IP.

---

## Environment Variables (Backend)

| Variable | Default | Notes |
|---|---|---|
| `GCS_BUCKET` | `agrilens-all` | GCS bucket name |
| `GCP_PROJECT` | `agrilens-498715` | GCP project for Vertex AI |
| `ALERT_EMAIL` | `ee25b126@smail.iitm.ac.in` | Appears in DELETION ALERT log entries |
| `GEMINI_API_KEY` | (none) | If set: API key auth. Else: Vertex AI workload identity (used on Cloud Run) |
| `ALLOWED_ORIGINS` | Firebase URLs + localhost | CORS allow list |
| `FIREBASE_PROJECT` | `agrilens-498715` | Firebase project whose ID tokens are accepted (token audience) |
| `DATA_GOV_API_KEY` | (none) | data.gov.in key for Agmarknet mandi prices; without it, price questions redirect to the helpline |
| `VOICEBOT_MODEL` | `gemini-2.5-flash` | Eval toggle — any name in `model_registry.py` (10 models, 5 providers). Unknown names fall back to the default with an error log |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GROQ_API_KEY` / `OPENROUTER_API_KEY` | (none) | Provider key for the selected model — only the active provider's key is needed |
| `TTS_ENGINE` | `google` | `google` (Google Cloud TTS, Chirp3-HD-Aoede voices — HD quality + ~1s latency, the default), `gemini` (native Gemini TTS — expressive but 5-10s latency), or `edge` (free MS neural). Failures auto-fallback to Google |
| `GEMINI_TTS_VOICE` | `Aoede` | Gemini TTS prebuilt voice name |
| `APP_ENV` | auto | Data environment: `prod` on Cloud Run (auto-detected via `K_SERVICE`), `demo` elsewhere. Splits ALL GCS data: `farmers/{env}/…`, `deleted_farmers/{env}/…`, and `metrics/{env}/YYYY-MM-DD.jsonl` (single daily file; appends are made concurrency-safe with GCS generation preconditions, so no line is lost) |
| `DEMO_USERNAMES` | (none) | Comma-separated usernames of team testers (case-insensitive, extracted from the ID token's synthetic `email` claim); ALL their data (context, transcripts, metrics) lands under `demo/` even in production, keeping field data farmers-only |
| `REQUIRE_AUTH` | `1` | Set to `0` ONLY for local dev — disables Firebase token verification |
| `PORT` | `8080` | uvicorn port |

---

## Team

- **Shreya Ashok** — lead developer, IIT Madras (shreya@agrilens.org / ee25b126@smail.iitm.ac.in)
- Research conducted for TDU / IIT Madras ethics review
- Consent form pending TDU approval before real data collection begins
