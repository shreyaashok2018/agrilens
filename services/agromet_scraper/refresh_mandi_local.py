"""
Manual mandi-snapshot refresh — run from a residential IP (e.g. a laptop).

data.gov.in soft-blocks datacenter IPs (Cloud Run: connection drops; GitHub
Actions: HTTP 200 with an empty record set), so when the scheduled GitHub
job can't get data, run this locally to top up the snapshot:

    python3 services/agromet_scraper/refresh_mandi_local.py

Reads DATA_GOV_API_KEY from the environment or services/voicebot/.env.
Uploads via the GCS JSON API using your gcloud user token (no service-account
key or ADC setup needed):  gcloud auth print-access-token must work.

Refuses to upload an empty result — mirrors the guard in fetch_mandi.py.
"""

import json
import os
import pathlib
import subprocess
import sys
import time
from datetime import datetime, timezone

import requests

RESOURCE = "9ef84268-d588-465a-a308-a864a43d0070"
GCS_BUCKET = os.environ.get("GCS_BUCKET", "agrilens-all")
SNAPSHOT_BLOB = "processed/mandi/tn_latest.json"
PAGE_SIZE = 100
PAGE_PAUSE_S = 1.0
MAX_TN_PAGES = 80

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 Chrome/126.0",
    "Accept": "application/json",
}


def _api_key() -> str:
    key = os.environ.get("DATA_GOV_API_KEY", "")
    if key:
        return key
    env_file = pathlib.Path(__file__).resolve().parents[1] / "voicebot" / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.startswith("DATA_GOV_API_KEY="):
                return line.split("=", 1)[1].strip()
    sys.exit("DATA_GOV_API_KEY not set (env var or services/voicebot/.env)")


def _fetch_all(api_key: str, extra_filters: dict, max_pages: int) -> tuple[list[dict], bool]:
    rows: list[dict] = []
    for page_no in range(max_pages):
        params = {"api-key": api_key, "format": "json", "limit": PAGE_SIZE,
                  "offset": page_no * PAGE_SIZE,
                  "filters[state]": "Tamil Nadu", **extra_filters}
        page = None
        for attempt in range(4):
            try:
                r = requests.get(f"https://api.data.gov.in/resource/{RESOURCE}",
                                 params=params, headers=_HEADERS, timeout=45)
                if r.status_code == 429:
                    print(f"  429 at offset {page_no * PAGE_SIZE} — cooling 20s")
                    time.sleep(20)
                    continue
                r.raise_for_status()
                page = r.json().get("records", [])
                break
            except Exception as exc:
                print(f"  offset {page_no * PAGE_SIZE} attempt {attempt + 1}: {exc}")
                time.sleep(3)
        if page is None:
            return rows, False
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            return rows, True
        time.sleep(PAGE_PAUSE_S)
    return rows, False


def _gcloud_token() -> str:
    for account in ("shreya.ashok2018@gmail.com", None):
        cmd = ["gcloud", "auth", "print-access-token"]
        if account:
            cmd += [f"--account={account}"]
        try:
            return subprocess.run(cmd, capture_output=True, text=True,
                                  check=True).stdout.strip()
        except subprocess.CalledProcessError:
            continue
    sys.exit("No usable gcloud credentials — run: gcloud auth login")


def main() -> None:
    api_key = _api_key()

    print("Fetching Vellore rows…")
    vellore, v_ok = _fetch_all(api_key, {"filters[district]": "Vellore"}, 10)
    print(f"  Vellore: {len(vellore)} rows (complete={v_ok})")

    print("Fetching Tamil Nadu rows…")
    tn, tn_complete = _fetch_all(api_key, {}, MAX_TN_PAGES)
    print(f"  Tamil Nadu: {len(tn)} rows (complete={tn_complete})")

    if not vellore and not tn:
        sys.exit("Fetched 0 rows — refusing to overwrite the snapshot")

    snapshot = json.dumps({
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "vellore": vellore,
        "tn": tn,
        "tn_complete": tn_complete,
    }, ensure_ascii=False)

    token = _gcloud_token()
    r = requests.post(
        "https://storage.googleapis.com/upload/storage/v1/b/"
        f"{GCS_BUCKET}/o?uploadType=media&name={SNAPSHOT_BLOB.replace('/', '%2F')}",
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json"},
        data=snapshot.encode("utf-8"), timeout=120,
    )
    r.raise_for_status()
    meta = r.json()
    print(f"Uploaded → gs://{GCS_BUCKET}/{SNAPSHOT_BLOB} "
          f"({meta.get('size')} bytes, updated {meta.get('updated')})")


if __name__ == "__main__":
    main()
