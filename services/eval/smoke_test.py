"""
AgriLens — post-deploy smoke test.

Exercises the DEPLOYED voicebot end-to-end after every change, so "did the
deploy break something?" takes one command instead of manual phone testing:

    cd services/eval
    python smoke_test.py                                   # against production
    python smoke_test.py --url http://localhost:8080       # against local dev
    python smoke_test.py --audio my_tamil_clip.wav         # + real STT check

Checks (each with a latency budget):
  1.  /health responds
  2.  /text answers in Tamil, reports its model, carries timings/usage
  3.  /text follow-up reuses the same session (conversation memory)
  4.  /text in English mode answers
  5.  /tts produces audio in both languages
  6.  /voice handles undecodable audio gracefully (stt_error, no crash)
  7.  /voice transcribes a REAL clip when --audio is given
  8.  /advisories returns weather + bulletin + contacts

Auth: signs in as a Firebase ANONYMOUS user (enable once in Firebase console:
Authentication → Sign-in method → Anonymous). Anonymous tokens have no phone
number, so the backend automatically routes all smoke-test data to the demo
environment — production farmer data is never touched.

Exit code 0 = all pass; 1 = something failed (CI-friendly).
"""

from __future__ import annotations

import argparse
import io
import json
import pathlib
import struct
import sys
import time
import uuid

import requests

PROD_URL = "https://agrilens-voicebot-1080156568368.asia-south1.run.app"
# Firebase WEB API key — a public client identifier (shipped in the app
# bundle), not a secret. Used only to mint an anonymous test login.
FIREBASE_WEB_API_KEY = "AIzaSyC8hLyEz4vYVkyN4MK_ihsXVwZUVl8pDDU"

# Per-check latency budgets (hard failures — catch big regressions, not jitter)
BUDGET_MS = {
    "health": 3_000,
    "text":   20_000,
    "tts":    15_000,
    "voice":  25_000,
    "advisories": 15_000,
}

_results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    _results.append((name, ok, detail))
    print(f"  {'✅' if ok else '❌'}  {name}" + (f"  — {detail}" if detail else ""))


def timed(fn, *args, **kwargs):
    t0 = time.perf_counter()
    result = fn(*args, **kwargs)
    return result, int((time.perf_counter() - t0) * 1000)


_AUTH_CACHE = pathlib.Path(__file__).parent / ".smoke_auth.json"


def anonymous_token() -> str:
    """One REUSED anonymous identity across runs (refresh token cached in a
    gitignored file). Minting a fresh user per run littered GCS with a new
    farmers/demo/{uid}/ folder every time the smoke test ran."""
    if _AUTH_CACHE.exists():
        try:
            refresh = json.loads(_AUTH_CACHE.read_text())["refreshToken"]
            r = requests.post(
                "https://securetoken.googleapis.com/v1/token",
                params={"key": FIREBASE_WEB_API_KEY},
                data={"grant_type": "refresh_token", "refresh_token": refresh},
                timeout=15,
            )
            if r.status_code == 200:
                return r.json()["id_token"]
        except Exception:
            pass  # cache corrupt/expired — fall through to a fresh sign-up

    r = requests.post(
        "https://identitytoolkit.googleapis.com/v1/accounts:signUp",
        params={"key": FIREBASE_WEB_API_KEY},
        json={"returnSecureToken": True},
        timeout=15,
    )
    if r.status_code != 200:
        sys.exit(
            f"Could not create anonymous test login ({r.status_code}): {r.text}\n"
            "Enable it once: Firebase console → Authentication → Sign-in method → Anonymous."
        )
    body = r.json()
    _AUTH_CACHE.write_text(json.dumps({"refreshToken": body["refreshToken"]}))
    return body["idToken"]


def silent_wav(seconds: float = 0.15, rate: int = 16000) -> bytes:
    """A valid but silent WAV — exercises the full /voice path up to the
    graceful STT-failure response without needing an audio fixture.
    Kept under 200ms ON PURPOSE: the voice-disguiser skips clips shorter
    than that, so smoke runs never leave junk audio files in GCS."""
    n = int(seconds * rate)
    buf = io.BytesIO()
    data = b"\x00\x00" * n
    buf.write(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE")
    buf.write(b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16))
    buf.write(b"data" + struct.pack("<I", len(data)) + data)
    return buf.getvalue()


def warm_up(base: str) -> int:
    """Cloud Run scales to zero when idle; the first request waits for the
    container to boot (10–30s). Poll /health patiently so a cold start is
    reported as a number, not a crash."""
    t0 = time.perf_counter()
    deadline = t0 + 90
    while time.perf_counter() < deadline:
        try:
            if requests.get(f"{base}/health", timeout=15).status_code == 200:
                return int((time.perf_counter() - t0) * 1000)
        except requests.RequestException:
            pass
        time.sleep(2)
    return -1


def step(name):
    """Decorator-ish guard: a failing/raising check prints ❌ and the suite
    CONTINUES — one broken endpoint must not hide the state of the others."""
    def run(fn):
        try:
            fn()
        except Exception as exc:
            check(name, False, f"exception: {str(exc)[:80]}")
    return run


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=PROD_URL)
    ap.add_argument("--audio", help="optional real WAV/WEBM clip for a true STT check")
    args = ap.parse_args()
    base = args.url.rstrip("/")

    print(f"Smoke-testing {base}\n")

    # 0 — warm-up (absorbs Cloud Run cold start)
    boot_ms = warm_up(base)
    if boot_ms < 0:
        check("service reachable", False, "no 200 from /health within 90s")
        print("\nService unreachable — aborting remaining checks.")
        sys.exit(1)
    check("service reachable", True,
          f"{boot_ms}ms{' (cold start)' if boot_ms > 3000 else ''}")

    token = anonymous_token()
    auth = {"Authorization": f"Bearer {token}"}

    # 1 — health (now warm)
    r, ms = timed(requests.get, f"{base}/health", timeout=10)
    check("health", r.status_code == 200 and ms < BUDGET_MS["health"], f"{ms}ms")

    session = str(uuid.uuid4())

    @step("text: answers")
    def _text():
        r, ms = timed(requests.post, f"{base}/text", headers=auth, timeout=60,
                      json={"query": "நெல் பயிருக்கு இன்று என்ன அறிவுரை?",
                            "session_id": session, "language": "ta"})
        body = r.json() if r.status_code == 200 else {}
        check("text: answers", r.status_code == 200 and len(body.get("response", "")) > 10,
              f"{ms}ms, model={body.get('model')}")
        check("text: within budget", ms < BUDGET_MS["text"], f"{ms}ms")
        check("text: reports model + timings + usage",
              bool(body.get("model")) and "llm_ms" in body.get("timings_ms", {})
              and "input_tokens" in body.get("usage", {}))
        check("text: no markdown symbols in spoken answer",
              not any(sym in body.get("response", "") for sym in ("**", "##", "`")))

    @step("text: session continuity")
    def _followup():
        r2, ms2 = timed(requests.post, f"{base}/text", headers=auth, timeout=60,
                        json={"query": "அதை எப்போது செய்ய வேண்டும்?",
                              "session_id": session, "language": "ta"})
        b2 = r2.json() if r2.status_code == 200 else {}
        check("text: session continuity", b2.get("session_id") == session, f"{ms2}ms")

    @step("text: english answers")
    def _english():
        r3, ms3 = timed(requests.post, f"{base}/text", headers=auth, timeout=60,
                        json={"query": "What is today's advice for tomato?",
                              "language": "en"})
        b3 = r3.json() if r3.status_code == 200 else {}
        check("text: english answers", r3.status_code == 200
              and len(b3.get("response", "")) > 10, f"{ms3}ms")

    for lang, sample in (("ta", "வணக்கம், இன்று மழை வரலாம்."),
                         ("en", "Hello, it may rain today.")):
        @step(f"tts[{lang}]: audio produced")
        def _tts(lang=lang, sample=sample):
            r, ms = timed(requests.post, f"{base}/tts", headers=auth, timeout=45,
                          json={"text": sample, "language": lang})
            check(f"tts[{lang}]: audio produced",
                  r.status_code == 200 and len(r.content) > 1000
                  and r.headers.get("content-type", "").startswith("audio/")
                  and ms < BUDGET_MS["tts"],
                  f"{ms}ms, {len(r.content)//1024}KB, {r.headers.get('content-type')}")

    @step("voice: silent clip handled gracefully")
    def _voice_silent():
        r, ms = timed(requests.post, f"{base}/voice", headers=auth, timeout=60,
                      files={"audio": ("silence.wav", silent_wav(), "audio/wav")},
                      data={"language": "ta"})
        b = r.json() if r.status_code == 200 else {}
        check("voice: silent clip handled gracefully",
              r.status_code == 200 and b.get("stt_error") is True
              and len(b.get("response", "")) > 10 and ms < BUDGET_MS["voice"],
              f"{ms}ms")

    if args.audio:
        @step("voice: real clip transcribed")
        def _voice_real():
            clip = open(args.audio, "rb").read()
            r, ms = timed(requests.post, f"{base}/voice", headers=auth, timeout=90,
                          files={"audio": ("clip.wav", clip, "audio/wav")},
                          data={"language": "ta"})
            b = r.json() if r.status_code == 200 else {}
            check("voice: real clip transcribed",
                  r.status_code == 200 and not b.get("stt_error")
                  and len(b.get("transcript", "")) > 0,
                  f"{ms}ms → {b.get('transcript', '')[:60]!r}")

    @step("advisories: bundle shape")
    def _advisories():
        r, ms = timed(requests.get, f"{base}/advisories", headers=auth, timeout=45)
        b = r.json() if r.status_code == 200 else {}
        check("advisories: bundle shape",
              r.status_code == 200
              and {"weather", "bulletin", "contacts"} <= set(b)
              and ms < BUDGET_MS["advisories"],
              f"{ms}ms, bulletin={b.get('bulletin', {}).get('bulletin_date')}")

    failed = [name for name, ok, _ in _results if not ok]
    print(f"\n{'ALL ' + str(len(_results)) + ' CHECKS PASSED ✅' if not failed else str(len(failed)) + ' FAILED ❌: ' + ', '.join(failed)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
