"""
AgriLens — Agromet PDF Scraper
Source: IMD Mausam Portal (imdagrimet.gov.in)

Direct endpoint — no filename guessing needed:
  GET https://imdagrimet.gov.in/Services/DistrictBulletin.php
      ?state=Tamil%20Nadu&district=Vellore&language=English

This always returns the CURRENT bulletin for the district.
The scraper deduplicates via SHA-256 hash so re-running never uploads duplicates.

Run normally:  python3 scraper.py
Probe mode:    python3 scraper.py --probe   (checks URL, no upload)
Cloud Run:     triggered by Cloud Scheduler POST /run  (see fastapi_runner.py)
"""

import os
import sys
import json
import hashlib
import logging
from datetime import datetime, timezone

import requests
from google.cloud import storage

from tls_workaround import CA_BUNDLE_WITH_PINNED_ROOT

# ── Config ────────────────────────────────────────────────────────────────────

STATE    = "Tamil Nadu"
DISTRICT = "Vellore"
LANGUAGE = "English"

GCS_BUCKET     = os.environ.get("GCS_BUCKET", "agrilens-all")
GCS_PDF_PREFIX = "agromet-pdfs/vellore"
MANIFEST_BLOB  = "agromet-pdfs/manifest.json"

BULLETIN_URL = (
    "https://imdagrimet.gov.in/Services/DistrictBulletin.php"
    f"?state={requests.utils.quote(STATE)}"
    f"&district={requests.utils.quote(DISTRICT)}"
    f"&language={LANGUAGE}"
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; AgriLens-Scraper/1.0; +https://agrilens.org)"
    ),
    "Referer": "https://mausam.imd.gov.in/",
}

REQUEST_TIMEOUT = 45   # IMD can be slow

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
)
log = logging.getLogger("agromet_scraper")


# ── GCS helpers ───────────────────────────────────────────────────────────────

def get_gcs_client() -> storage.Client:
    return storage.Client()


def load_manifest(bucket: storage.Bucket) -> dict:
    """
    Returns manifest dict:
      { "downloaded": [ { "blob": "...", "sha256": "...", "fetched_at": "..." } ] }
    """
    blob = bucket.blob(MANIFEST_BLOB)
    if blob.exists():
        return json.loads(blob.download_as_text())
    return {"downloaded": []}


def save_manifest(bucket: storage.Bucket, manifest: dict) -> None:
    bucket.blob(MANIFEST_BLOB).upload_from_string(
        json.dumps(manifest, indent=2),
        content_type="application/json",
    )


def known_hashes(manifest: dict) -> set[str]:
    return {entry["sha256"] for entry in manifest["downloaded"]}


def upload_pdf(bucket: storage.Bucket, blob_name: str, pdf_bytes: bytes) -> None:
    bucket.blob(blob_name).upload_from_string(pdf_bytes, content_type="application/pdf")
    log.info("Uploaded → gs://%s/%s", GCS_BUCKET, blob_name)


# ── Download ──────────────────────────────────────────────────────────────────

def fetch_bulletin() -> bytes | None:
    """Fetches the current Vellore agromet bulletin PDF from IMD."""
    log.info("Fetching: %s", BULLETIN_URL)
    try:
        # verify= pins an extra trusted root — see tls_workaround.py docstring.
        resp = requests.get(BULLETIN_URL, headers=HEADERS, timeout=REQUEST_TIMEOUT,
                            verify=CA_BUNDLE_WITH_PINNED_ROOT)
        resp.raise_for_status()

        content_type = resp.headers.get("Content-Type", "")
        if "pdf" not in content_type.lower():
            log.warning("Unexpected Content-Type: %s — response may not be a PDF", content_type)
            log.warning("First 200 bytes: %s", resp.content[:200])
            return None

        log.info("Got PDF — size: %d bytes", len(resp.content))
        return resp.content

    except requests.exceptions.Timeout:
        log.error("Request timed out after %ds", REQUEST_TIMEOUT)
        return None
    except requests.exceptions.RequestException as exc:
        log.error("Request failed: %s", exc)
        return None


# ── Main ──────────────────────────────────────────────────────────────────────

def run_scraper(probe_only: bool = False) -> dict:
    """
    Fetches the current Vellore bulletin, deduplicates by SHA-256,
    and uploads to GCS if it's new.
    """
    results: dict = {
        "url": BULLETIN_URL,
        "status": None,
        "blob": None,
        "sha256": None,
        "error": None,
    }

    if probe_only:
        log.info("=== PROBE MODE — no upload ===")
        pdf_bytes = fetch_bulletin()
        if pdf_bytes:
            sha = hashlib.sha256(pdf_bytes).hexdigest()
            log.info("PDF fetched OK — SHA256: %s", sha)
            results["status"] = "probe_ok"
            results["sha256"] = sha
        else:
            results["status"] = "probe_failed"
        return results

    # Normal run
    pdf_bytes = fetch_bulletin()
    if pdf_bytes is None:
        results["status"] = "fetch_failed"
        results["error"] = "Could not download PDF from IMD"
        return results

    sha = hashlib.sha256(pdf_bytes).hexdigest()
    results["sha256"] = sha

    client   = get_gcs_client()
    bucket   = client.bucket(GCS_BUCKET)
    manifest = load_manifest(bucket)

    if sha in known_hashes(manifest):
        log.info("PDF unchanged (hash match) — skipping upload")
        results["status"] = "skipped_duplicate"
        return results

    # New bulletin — upload with timestamp in filename
    now      = datetime.now(timezone.utc)
    filename = f"Vellore_{now.strftime('%Y%m%d_%H%M%S')}_English.pdf"
    blob_name = f"{GCS_PDF_PREFIX}/{now.year}/{now.strftime('%m')}/{filename}"

    try:
        upload_pdf(bucket, blob_name, pdf_bytes)
        manifest["downloaded"].append({
            "blob":       blob_name,
            "sha256":     sha,
            "fetched_at": now.isoformat(),
            "source_url": BULLETIN_URL,
        })
        save_manifest(bucket, manifest)
        results["status"] = "uploaded"
        results["blob"]   = blob_name
        log.info("New bulletin stored: %s", blob_name)
    except Exception as exc:
        log.error("Upload failed: %s", exc)
        results["status"] = "upload_failed"
        results["error"]  = str(exc)

    return results


if __name__ == "__main__":
    probe = "--probe" in sys.argv
    print(json.dumps(run_scraper(probe_only=probe), indent=2))
