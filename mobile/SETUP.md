# AgriLens Flutter App — Setup & Build Guide

## Prerequisites

- Flutter SDK ≥ 3.0 — https://docs.flutter.dev/get-started/install
- Android Studio (for the Android toolchain + emulator)
- Firebase CLI — `npm install -g firebase-tools`
- FlutterFire CLI — `dart pub global activate flutterfire_cli`

---

## ⚠️  Step 0 — APK crash fix (do this first)

The APK crashes on launch because `lib/firebase_options.dart` is a placeholder that throws
`UnsupportedError`. You **must** generate a real file before building:

```bash
cd mobile/
flutterfire configure --project=agrilens-498715
# Choose: Android + Web (both are needed now)
# This writes a real lib/firebase_options.dart with your API keys.
# Never commit this file to git — it's in .gitignore.
```

Also enable **Firestore** in the Firebase Console (needed for farmer profiles):
Firebase Console → Firestore Database → Create database → Start in production mode → asia-south1

---

## Step 1 — Firebase Authentication setup

```bash
firebase login

# Enable Phone Authentication:
# Firebase Console → Authentication → Sign-in method → Phone → Enable

# Enable Firestore:
# Firebase Console → Firestore Database → Create database
```

---

## Step 2 — Install Flutter dependencies

```bash
cd mobile/
flutter pub get
```

---

## Step 3 — Firestore security rules

Deploy these rules so only the authenticated farmer can read/write their own profile:

```
rules_version = '2';
service cloud.firestore {
  match /databases/{database}/documents {
    match /farmers/{userId} {
      allow read, write: if request.auth != null && request.auth.uid == userId;
    }
  }
}
```

```bash
# In the repo root, add firestore.rules then:
firebase deploy --only firestore:rules
```

---

## Step 4 — Build and run Android

```bash
# Run on connected device (debug)
cd mobile/
flutter run

# Build release APK for farmer distribution
flutter build apk --release
# → build/app/outputs/flutter-apk/app-release.apk
```

Distribute via direct APK install ("Install from unknown sources").

---

## Step 5 — Build and deploy web (Flutter Web replaces React frontend)

The React `frontend/` is legacy. Flutter Web is now the web app — same codebase,
auto-deployed to Firebase Hosting.

```bash
cd mobile/

# Build Flutter Web
flutter build web --release

# From repo root:
firebase deploy --only hosting
# Live at: https://agrilens-498715.web.app
```

`firebase.json` already points at `mobile/build/web`.

---

## Step 6 — Redeploy voicebot (required — /voice endpoint changed)

The `/voice` endpoint now returns JSON `{transcript, response, session_id}` instead of binary MP3.
Flutter fetches TTS separately via `/tts`. Redeploy:

```bash
cd services/voicebot/
gcloud run deploy agrilens-voicebot \
  --source . \
  --region asia-south1 \
  --project agrilens-498715
```

---

## Step 7 — Enable Firebase Auth token verification in voicebot (optional, recommended)

The Flutter app already sends `Authorization: Bearer <Firebase ID token>` with every request.
To verify it server-side and derive `farmer_id` from it (instead of trusting the client's
`farmer_id` form field):

```python
# In voicebot requirements.txt, add: firebase-admin
import firebase_admin
from firebase_admin import auth as firebase_auth

def get_farmer_id_from_token(authorization: str) -> str:
    token = authorization.removeprefix("Bearer ").strip()
    decoded = firebase_auth.verify_id_token(token)
    return decoded["uid"]
```

---

## App flow (new)

```
Launch
  └─ AuthGate
       ├─ Not logged in         → AuthScreen (phone OTP)
       ├─ Logged in, no profile → OnboardingScreen (3-step wizard)
       │    └─ On complete      → NavShell
       └─ Logged in, profile ✓ → NavShell
            ├─ Tab 0: HomeScreen (voice/text chat with Vaani)
            └─ Tab 1: ProfileScreen (edit crops, farm details, language)
```

Farmer data is stored in **Firestore** (`farmers/{uid}`) and synced to the voicebot
backend (`POST /profile`) so Vaani can personalise Tamil responses.

---

## Project structure

```
mobile/
├── lib/
│   ├── main.dart                ← AuthGate: auth → profile check → nav
│   ├── firebase_options.dart    ← auto-generated (never commit)
│   ├── models/
│   │   └── farmer_profile.dart  ← FarmerProfile model + crop/soil reference data
│   ├── screens/
│   │   ├── auth_screen.dart     ← phone OTP login (Tamil UI)
│   │   ├── onboarding_screen.dart ← 3-step first-time profile wizard
│   │   ├── home_screen.dart     ← voice/text chat with Vaani + first-run greeting
│   │   ├── profile_screen.dart  ← editable profile view
│   │   └── nav_shell.dart       ← bottom nav (Chat + Profile tabs)
│   └── services/
│       ├── api_service.dart     ← /voice, /text, /tts, /profile API calls
│       ├── audio_service.dart   ← mic recording + TTS playback
│       └── profile_service.dart ← Firestore CRUD for farmer profiles
├── assets/                      ← (empty, required by pubspec)
└── pubspec.yaml
```
