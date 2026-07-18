"""
AgriLens — Mandi price snapshot fetcher.

data.gov.in (Agmarknet) blocks Google Cloud IPs AND tarpits the default
python-requests user agent AND rate-limits aggressively (429). So this runs
on GitHub Actions (every 6h), identifies as a browser, fetches Vellore's rows
FIRST (the critical few dozen), then as much of Tamil Nadu as the quota
allows, and snapshots to GCS:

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
PAGE_SIZE = 100          # the API times out above ~150 rows per page
PAGE_PAUSE_S = 1.5       # politeness delay — the free key rate-limits hard
MAX_TN_PAGES = 80        # cap statewide crawl (~8000 rows) to stay in quota

_HEADERS = {
    # data.gov.in tarpits the default python-requests UA — look like a browser
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0",
    "Accept": "application/json",
}


def _get_page(api_key: str, offset: int, extra_filters: dict) -> list[dict] | None:
    """One page; retries with a long pause on 429. None = gave up."""
    for attempt in range(5):
        try:
            r = requests.get(
                f"https://api.data.gov.in/resource/{RESOURCE}",
                params={"api-key": api_key, "format": "json",
                        "limit": PAGE_SIZE, "offset": offset,
                        "filters[state]": "Tamil Nadu", **extra_filters},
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

    # Then statewide, best-effort within quota.
    tn, tn_complete = _fetch_all(api_key, {}, max_pages=MAX_TN_PAGES)
    print(f"Tamil Nadu: {len(tn)} rows (complete={tn_complete})")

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
