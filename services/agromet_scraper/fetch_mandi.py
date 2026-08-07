"""
AgriLens — Mandi price snapshot fetcher.

data.gov.in (Agmarknet) tarpits the default python-requests user agent, rate-limits
aggressively (429), and — since mid-July 2026 — soft-blocked every scheduled run of
this script on GitHub Actions (200 OK, zero records, no error; see
[[mandi-price-data-source]] memory). 2026-08-07 investigation, from the
`agrilens-fetcher` VM's static IP (35.208.55.113):
  - Both `filters[state]=Tamil Nadu` and no filter at all succeeded repeatedly
    (6/6 and 6/6) from THIS ip — the "state filter is the trigger" theory floated
    earlier didn't hold up on a cleaner re-test. The much more likely explanation:
    GitHub Actions' well-known runner IP ranges are specifically what's blocked
    (a common anti-scraping pattern against CI platforms), not this VM's IP or
    any particular query shape.
  - Moving this script to run on the VM (cron, not GitHub Actions) is therefore
    the actual fix. Dropping the server-side state filter and filtering for
    Tamil Nadu locally (below) is kept anyway as cheap defense-in-depth, on the
    off chance the block does return and is filter-sensitive after all.
  - Separately discovered: this API resource hard-caps offset+limit pagination
    at 10,000 total rows (`offset=10000` returns 0 regardless of the real
    ~17-18k daily total) — see MAX_ALL_INDIA_PAGES. That makes the nationwide
    fetch below inherently a partial slice, not exhaustive; Vellore's own rows
    (fetched separately, completely) are unaffected.

So this script:
  1. Fetches Vellore rows via `filters[district]=Vellore` (no state filter) —
     small, fast, essential; must never be lost.
  2. Fetches up to 10,000 nationwide rows with NO filter, then filters for
     Tamil Nadu locally in Python (partial-nationwide caveat above).

Runs on the `agrilens-fetcher` VM's cron (NOT GitHub Actions — see the IP
finding above), identifies as a browser, snapshots to GCS:

    gs://{GCS_BUCKET}/processed/mandi/tn_latest.json
    { "fetched_at": ..., "vellore": [...], "tn": [...], "tn_complete": bool }

The voicebot reads this snapshot and filters locally.

Env: DATA_GOV_API_KEY (required), GCS_BUCKET (default agrilens-all).
"""

import json
import os
import sys
import time
from datetime import datetime, timezone

import requests
from google.cloud import storage

RESOURCE = "9ef84268-d588-465a-a308-a864a43d0070"
GCS_BUCKET = os.environ.get("GCS_BUCKET", "agrilens-all")
SNAPSHOT_BLOB = "processed/mandi/tn_latest.json"
PAGE_SIZE = 100                # the API times out above ~150 rows per page
PAGE_PAUSE_S = 1.5             # politeness delay — the free key rate-limits hard
MAX_ALL_INDIA_PAGES = 100      # api.data.gov.in hard-caps offset+limit pagination at
                               # 10,000 rows total (confirmed 2026-08-07: offset=10000
                               # returns 0 records regardless of the real ~17-18k daily
                               # total) — paging further than this is pointless. This
                               # means the all-India→Tamil-Nadu-filter fetch below is
                               # necessarily a PARTIAL slice of that day's nationwide
                               # data, not exhaustive. Doesn't affect Vellore's own
                               # rows (fetched separately, completely, below) — only
                               # the secondary "no Vellore listing, here's other TN
                               # markets" fallback, which may miss some TN rows that
                               # happen to fall past position 10,000 in the API's
                               # internal ordering.

_HEADERS = {
    # data.gov.in tarpits the default python-requests UA — look like a browser
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0",
    "Accept": "application/json",
}


def _get_page(api_key: str, offset: int, extra_filters: dict) -> list[dict] | None:
    """One page; retries with a long pause on 429. None = gave up.

    No `filters[state]` is ever added here — see module docstring for why.
    Callers pass whatever narrower filter (or none) they need via extra_filters.
    """
    for attempt in range(5):
        try:
            r = requests.get(
                f"https://api.data.gov.in/resource/{RESOURCE}",
                params={"api-key": api_key, "format": "json",
                        "limit": PAGE_SIZE, "offset": offset, **extra_filters},
                headers=_HEADERS, timeout=45,
            )
            if r.status_code == 429:
                print(f"  429 at offset {offset} — cooling down 30s")
                time.sleep(30)
                continue
            r.raise_for_status()
            return r.json().get("records", [])
        except Exception as exc:
            print(f"  offset {offset} attempt {attempt + 1}: {exc}")
            time.sleep(3)
    return None


def _fetch_all(api_key: str, extra_filters: dict, max_pages: int) -> tuple[list[dict], bool]:
    """Paginates; returns (rows, complete)."""
    rows: list[dict] = []
    for page_no in range(max_pages):
        page = _get_page(api_key, page_no * PAGE_SIZE, extra_filters)
        if page is None:
            return rows, False
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            return rows, True
        time.sleep(PAGE_PAUSE_S)
    return rows, False


def main() -> None:
    api_key = os.environ.get("DATA_GOV_API_KEY", "")
    if not api_key:
        sys.exit("DATA_GOV_API_KEY not set")

    # Vellore first — small and essential; must never be lost to rate limits.
    vellore, v_ok = _fetch_all(api_key, {"filters[district]": "Vellore"}, max_pages=10)
    if not v_ok and not vellore:
        sys.exit("Could not fetch Vellore rows — keeping the previous snapshot")
    print(f"Vellore: {len(vellore)} rows")

    # Then the full nationwide feed (no server-side state filter — see module
    # docstring), filtered down to Tamil Nadu locally in Python.
    all_india, all_india_complete = _fetch_all(api_key, {}, max_pages=MAX_ALL_INDIA_PAGES)
    tn = [r for r in all_india if r.get("state", "").strip().lower() == "tamil nadu"]
    tn_complete = all_india_complete
    print(f"All-India: {len(all_india)} rows (complete={all_india_complete}) "
          f"→ Tamil Nadu: {len(tn)} rows")

    # data.gov.in soft-blocks some datacenter IPs by returning 200 with an
    # EMPTY record set (no error). Writing that would wipe a good snapshot, so
    # refuse to overwrite with nothing — keep yesterday's prices instead.
    if not vellore and not tn:
        sys.exit("Fetched 0 rows (likely IP soft-block) — keeping previous snapshot")

    snapshot = {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "vellore": vellore,
        "tn": tn,
        "tn_complete": tn_complete,
    }
    storage.Client().bucket(GCS_BUCKET).blob(SNAPSHOT_BLOB).upload_from_string(
        json.dumps(snapshot, ensure_ascii=False),
        content_type="application/json",
    )
    print(f"Stored snapshot → gs://{GCS_BUCKET}/{SNAPSHOT_BLOB}")


if __name__ == "__main__":
    main()
