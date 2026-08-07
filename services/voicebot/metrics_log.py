"""
AgriLens Voicebot — Technical metrics log (for the research paper).

Every /voice, /text, and /tts request appends ONE JSON line with its
stage-by-stage latencies, model, tool usage, and token counts:

    gs://{GCS_BUCKET}/metrics/{env}/YYYY-MM-DD.jsonl

`env` separates field data from our own testing:
  prod  — running on Cloud Run (detected via the K_SERVICE env var that
          Cloud Run always sets) → real farmer traffic
  demo  — running anywhere else (laptop, eval benchmarks)
Override with APP_ENV=prod|demo if you ever need to force it.

Privacy: no query/response text and no raw farmer_id — only lengths and a
short one-way hash (enough to count unique users, useless for identifying
them). Records are safe to publish alongside the paper.

Failure policy: metrics must never break a farmer's request — everything is
best-effort, runs in a background task, and falls back to a local
metrics_{env}.jsonl file when GCS is unreachable (e.g. offline eval runs).
"""

import hashlib
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from google.cloud import storage

log = logging.getLogger("voicebot.metrics")

GCS_BUCKET = os.environ.get("GCS_BUCKET", "agrilens-all")

# Cloud Run always sets K_SERVICE — that's our "this is production" signal.
APP_ENV = os.environ.get(
    "APP_ENV", "prod" if os.environ.get("K_SERVICE") else "demo"
)

# Team testers' usernames (comma-separated). Their traffic is recorded under
# metrics/demo/ even on the production server, so field-day farmer data never
# mixes with our own testing. Farmer accounts use Firebase email/password auth
# with a synthetic "{username}@agrilens.local" address; the ID token's email
# claim carries the username straight through.
DEMO_USERNAMES = {
    u.strip().lower() for u in os.environ.get("DEMO_USERNAMES", "").split(",") if u.strip()
}


def is_demo_username(username: str) -> bool:
    """True when this (token-verified) username belongs to the team."""
    return bool(username) and username.strip().lower() in DEMO_USERNAMES


def farmer_hash(farmer_id: str) -> str:
    """Short one-way hash — lets the paper count unique users without
    storing any identifier."""
    if not farmer_id:
        return ""
    return hashlib.sha256(farmer_id.encode()).hexdigest()[:12]


# Serialises appends within this server instance — with it, generation
# conflicts only happen across instances, which the retry loop absorbs.
_append_lock = threading.Lock()
_APPEND_RETRIES = 5


def record(kind: str, force_demo: bool = False, **fields) -> None:
    """Append one metrics line to the day's file. kind: 'voice'|'text'|'tts'.

    force_demo routes a team tester's record to metrics/demo/ even when the
    server itself runs as prod. Call via BackgroundTasks — never inline.
    """
    env = "demo" if force_demo else APP_ENV
    entry = {
        "ts":   datetime.now(timezone.utc).isoformat(),
        "env":  env,
        "kind": kind,
        **fields,
    }
    line = json.dumps(entry, ensure_ascii=False)

    try:
        with _append_lock:
            _append_gcs(env, line)
    except Exception as exc:
        # Recoverable from Cloud Logging even if the instance dies before the
        # local file is read (filter: textPayload:"METRICS_FALLBACK").
        log.error("METRICS_FALLBACK %s", line)
        log.warning("Metrics GCS append failed (%s) — wrote log + local fallback", exc)
        try:
            _append_local(env, line)
        except Exception as exc2:
            log.error("Metrics local fallback failed too: %s", exc2)


def record_batch(kind: str, entries: list[dict], force_demo: bool = False) -> None:
    """Write several records in ONE append (used by /app_events — a phone
    flushes up to 20 UI events at a time; one conditional append instead of
    twenty). Same fallback guarantees as record()."""
    env = "demo" if force_demo else APP_ENV
    now = datetime.now(timezone.utc).isoformat()
    lines = "\n".join(
        json.dumps({"ts": now, "env": env, "kind": kind, **e}, ensure_ascii=False)
        for e in entries
    )
    if not lines:
        return
    try:
        with _append_lock:
            _append_gcs(env, lines)
    except Exception as exc:
        log.error("METRICS_FALLBACK %s", lines)
        log.warning("Metrics batch append failed (%s) — wrote log + local fallback", exc)
        try:
            _append_local(env, lines)
        except Exception as exc2:
            log.error("Metrics local fallback failed too: %s", exc2)


def _append_gcs(env: str, line: str) -> None:
    """Safe append to ONE file per day.

    GCS has no native append, so this is read-modify-write — but made safe
    with a *generation precondition*: the upload is accepted only if the file
    is still exactly the version we read (if_generation_match). If another
    instance appended in between, GCS rejects the write and we re-read and
    retry — so concurrent appends queue up instead of overwriting each other,
    and no line is ever lost.
    """
    date_str  = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    blob_path = f"metrics/{env}/{date_str}.jsonl"

    client = storage.Client()
    blob   = client.bucket(GCS_BUCKET).blob(blob_path)

    last_exc: Exception | None = None
    for attempt in range(_APPEND_RETRIES):
        try:
            if blob.exists():
                blob.reload()                       # fetch current generation
                generation = blob.generation
                existing   = blob.download_as_text()
                blob.upload_from_string(
                    existing + line + "\n",
                    content_type="application/x-ndjson",
                    if_generation_match=generation,  # reject if file changed
                )
            else:
                blob.upload_from_string(
                    line + "\n",
                    content_type="application/x-ndjson",
                    if_generation_match=0,           # reject if it appeared meanwhile
                )
            return
        except Exception as exc:                     # precondition conflict or transient
            last_exc = exc
            time.sleep(0.1 * (attempt + 1))
    raise last_exc  # all retries exhausted — record() writes the fallbacks


def _append_local(env: str, line: str) -> None:
    path = Path(__file__).parent / f"metrics_{env}.jsonl"
    with path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
