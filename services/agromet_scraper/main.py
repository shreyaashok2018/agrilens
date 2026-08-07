"""
AgriLens — Agromet PDF Scraper
Source: IMD Agromet Portal (imdagrimet.gov.in)
Direct endpoint returns the current bulletin PDF for the district.

Run locally:    python main.py
GitHub Actions: triggered on schedule + manual dispatch
Cloud Function: POST /run  (see fastapi_runner.py)
"""

import os
import sys
import json
import hashlib
import logging
from datetime import datetime, timezone

import requests
import functions_framework
from google.cloud import storage

from tls_workaround import CA_BUNDLE_WITH_PINNED_ROOT

GCS_BUCKET     = os.environ.get("GCS_BUCKET", "agrilens-all")
GCS_PDF_PREFIX = "agromet-pdfs/vellore"
MANIFEST_BLOB  = "agromet-pdfs/manifest.json"

BULLETIN_URL = (
    "https://imdagrimet.gov.in/Services/DistrictBulletin.php"
    "?state=Tamil%20Nadu&district=Vellore&language=English"
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; AgriLens-Scraper/1.0; +https://agrilens.org)",
    "Referer":    "https://mausam.imd.gov.in/",
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
log = logging.getLogger("agromet_scraper")


def scrape() -> dict:
    # verify= pins an extra trusted root — see tls_workaround.py docstring.
    resp = requests.get(BULLETIN_URL, headers=HEADERS, timeout=45,
                        verify=CA_BUNDLE_WITH_PINNED_ROOT)
    resp.raise_for_status()
    if "pdf" not in resp.headers.get("Content-Type", "").lower():
        raise ValueError(f"Unexpected content type: {resp.headers.get('Content-Type')}")

    pdf_bytes = resp.content
    sha       = hashlib.sha256(pdf_bytes).hexdigest()

    client        = storage.Client()
    bucket        = client.bucket(GCS_BUCKET)
    manifest_blob = bucket.blob(MANIFEST_BLOB)
    manifest      = json.loads(manifest_blob.download_as_text()) if manifest_blob.exists() else {"downloaded": []}
    known         = {e["sha256"] for e in manifest["downloaded"]}

    if sha in known:
        log.info("PDF unchanged — skipping")
        return {"status": "skipped_duplicate", "sha256": sha}

    now       = datetime.now(timezone.utc)
    filename  = f"Vellore_{now.strftime('%Y%m%d_%H%M%S')}_English.pdf"
    blob_name = f"{GCS_PDF_PREFIX}/{now.year}/{now.strftime('%m')}/{filename}"

    bucket.blob(blob_name).upload_from_string(pdf_bytes, content_type="application/pdf")
    log.info("Uploaded: gs://%s/%s", GCS_BUCKET, blob_name)

    manifest["downloaded"].append({
        "blob":       blob_name,
        "sha256":     sha,
        "fetched_at": now.isoformat(),
        "source_url": BULLETIN_URL,
    })
    manifest_blob.upload_from_string(json.dumps(manifest, indent=2), content_type="application/json")

    return {"status": "uploaded", "blob": blob_name, "sha256": sha}


@functions_framework.http
def run(request):
    try:
        result = scrape()
        return json.dumps(result), 200, {"Content-Type": "application/json"}
    except Exception as exc:
        log.exception("Scraper failed")
        return json.dumps({"status": "error", "error": str(exc)}), 500, {"Content-Type": "application/json"}


if __name__ == "__main__":
    result = scrape()
    print(json.dumps(result, indent=2))

    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output:
        new_pdf = "true" if result.get("status") == "uploaded" else "false"
        with open(github_output, "a") as f:
            f.write(f"new_pdf={new_pdf}\n")

    sys.exit(0 if result.get("status") in ("uploaded", "skipped_duplicate") else 1)
