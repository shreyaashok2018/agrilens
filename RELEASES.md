# AgriLens App — Releases & Versioning

Built APKs are **not** committed to git (too large). They are archived to Google
Drive; this file is the source of truth for version history and the process.

**Google Drive folder:** _<paste the shared Drive link here once uploaded>_

## Versioning process

We keep two kinds of build for every version:

| Build | Filename | Auth | Use |
|-------|----------|------|-----|
| **Release** | `agrilens-vX.Y.apk` | Real phone number + OTP | Field pilot, evaluators, farmers |
| **Demo / test** | `agrilens-vX.Y-demo-testauth.apk` | Test number `+919999900001` / `123456` (app verification disabled) | Demos and app-flow testing where SMS/real auth isn't wanted. Built with `--dart-define=TEST_AUTH=true`; shows an orange "TEST BUILD" banner. **Never give to farmers.** |

Workflow:
1. **Major (non-debug) changes** → build a new **candidate** APK, mark it
   `vX.Y-rcN` (release candidate), upload to Drive under `candidates/`, and test
   it. Debug/hotfix iterations don't get archived — only meaningful changes.
2. Once a candidate is **approved and bug-free**, drop the `-rcN`, make it the
   **latest** `vX.Y`, upload both the release and demo APKs to Drive, and add a
   changelog entry below.
3. Bump `version:` in `mobile/pubspec.yaml` (`X.Y.Z+build`) with each release.

## Version history

### v1.0.0 — 2026-07-15  *(current)*

First complete build. Verified end to end against the live backend (Cloud Run
revision 17): all 13 Flutter tests + 148 backend tests + 12-check smoke test pass.

**Included:**
- Voice-first Tamil/English advisory (Vaani) — Gemini 2.5 Flash, Gemini native TTS.
- Live Advisories tab: Open-Meteo weather, government agromet bulletin, and
  **live Vellore mandi prices** for the farmer's crops.
- Faster TTS: long replies split so speech starts on the first sentence.
- Replay 🔊 re-speaks in the current language toggle (translates if the toggle
  changed); bubble text updates once, no mid-speech flicker.
- Phone OTP login, autosave profile, offline-tolerant Firestore, consent v3,
  Firebase Analytics + research metrics.
- App launcher icon (AgriLens emblem).

**Known issue — real-number OTP on sideloaded builds:**
`flutter run` / `adb install` produce a debug-signed, sideloaded APK. Google's
Play Integrity check is unreliable for apps not delivered through Google's own
channels, so real-number OTP can fail with "missing a valid app identifier"
even though all Firebase config is correct (SHA-1/256 registered, Play Integrity
API enabled + in the Android key's allowlist, phone auth enabled). The release
build forces the reCAPTCHA flow to improve this. The reliable fix for the field
pilot is distributing via **Google Play internal testing** (installs from Play
pass Play Integrity cleanly). The demo/test APK sidesteps this entirely.

## Install instructions (sideload)

1. On the phone: Settings → allow "Install unknown apps" for your browser/Drive.
2. Download the APK from the Drive link and tap it to install.
3. Open AgriLens and sign in.
   - Release APK → your real number, wait for the SMS OTP.
   - Demo APK → `+919999900001`, OTP `123456`.
