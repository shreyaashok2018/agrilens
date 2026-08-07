"""
AgriLens — PDF Pipeline Orchestrator
Runs after the scraper: extracts text from latest PDF, parses with Gemini,
stores structured advisory JSON to GCS processed/ folder.

Re-parse logic:
  - New PDF → always parse
  - Duplicate PDF + latest.json is good → skip
  - Duplicate PDF + latest.json has parse_error or empty advisories → re-parse
    (handles the case where scraper finds no new PDF but last parse failed)

Run locally:     python3 main.py
GitHub Actions:  called on every scraper run (not just new PDFs)
"""

import json
import logging
import os
import sys
from datetime import datetime, timezone

from google.cloud import storage

from extractor import get_latest_text
from parser import parse_bulletin

GCS_BUCKET         = os.environ.get("GCS_BUCKET", "agrilens-all")
PROCESSED_PREFIX   = "processed/vellore"
PROCESSED_MANIFEST = "processed/manifest.json"
LATEST_BLOB        = f"{PROCESSED_PREFIX}/latest.json"

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
log = logging.getLogger("pdf_pipeline")


def load_processed_manifest(bucket: storage.Bucket) -> dict:
    blob = bucket.blob(PROCESSED_MANIFEST)
    if blob.exists():
        return json.loads(blob.download_as_text())
    return {"processed": []}


def save_processed_manifest(bucket: storage.Bucket, manifest: dict) -> None:
    bucket.blob(PROCESSED_MANIFEST).upload_from_string(
        json.dumps(manifest, indent=2, ensure_ascii=False),
        content_type="application/json",
    )


def should_skip(bucket: storage.Bucket, blob_name: str) -> bool:
    """
    Returns True only if latest.json was produced from THIS exact PDF and is good.
    Any other situation → parse.

    This prevents calling Gemini when:
      - Same PDF, previous parse was successful
    And ensures parsing when:
      - New PDF (even if latest.json looks fine from an older run)
      - Same PDF but previous parse failed or returned empty
    """
    blob = bucket.blob(LATEST_BLOB)
    if not blob.exists():
        return False
    try:
        data        = json.loads(blob.download_as_text())
        source_pdf  = data.get("source_pdf", "")
        # Check this PDF is the source of latest.json
        if blob_name not in source_pdf:
            log.info("New PDF — latest.json is from a different bulletin → will parse")
            return False
        # Check quality
        if data.get("parse_error"):
            log.warning("latest.json has parse_error → will re-parse")
            return False
        crops      = len(data.get("crop_advisories", []))
        livestock  = len(data.get("livestock_advisories", []))
        if crops == 0 and livestock == 0:
            log.warning("latest.json has empty advisories → will re-parse")
            return False
        log.info("latest.json is current and good (%d crop, %d livestock) — skipping Gemini call",
                 crops, livestock)
        return True
    except Exception as e:
        log.warning("Could not read latest.json (%s) → will parse", e)
        return False


def run_pipeline() -> dict:
    log.info("=== PDF Pipeline starting ===")

    # Step 1: Get latest PDF
    blob_name, text = get_latest_text()
    if not blob_name:
        log.error("No PDF available — run scraper first")
        return {"status": "no_pdf"}

    client = storage.Client()
    bucket = client.bucket(GCS_BUCKET)

    # Step 2: Skip if latest.json already covers this exact PDF and is good
    if should_skip(bucket, blob_name):
        return {"status": "skipped", "source_pdf": blob_name}

    # Step 3: Parse with Gemini
    log.info("Parsing bulletin with Gemini...")
    result = parse_bulletin(text)
    result["source_pdf"]   = f"gs://{GCS_BUCKET}/{blob_name}"
    result["processed_at"] = datetime.now(timezone.utc).isoformat()

    # Step 4: Store JSON to GCS
    now         = datetime.now(timezone.utc)
    filename    = f"{now.strftime('%Y%m%d_%H%M%S')}_advisory.json"
    out_blob    = f"{PROCESSED_PREFIX}/{now.year}/{now.strftime('%m')}/{filename}"

    payload = json.dumps(result, indent=2, ensure_ascii=False)

    bucket.blob(out_blob).upload_from_string(payload, content_type="application/json")
    log.info("Stored archive: gs://%s/%s", GCS_BUCKET, out_blob)

    bucket.blob(LATEST_BLOB).upload_from_string(payload, content_type="application/json")
    log.info("Updated latest: gs://%s/%s", GCS_BUCKET, LATEST_BLOB)

    # Step 5: Record in manifest
    manifest = load_processed_manifest(bucket)
    manifest["processed"].append({
        "source_pdf":      blob_name,
        "output_blob":     out_blob,
        "processed_at":    result["processed_at"],
        "crop_count":      len(result.get("crop_advisories", [])),
        "livestock_count": len(result.get("livestock_advisories", [])),
        "parse_error":     result.get("parse_error"),
    })
    save_processed_manifest(bucket, manifest)

    crop_count      = len(result.get("crop_advisories", []))
    livestock_count = len(result.get("livestock_advisories", []))
    had_error       = bool(result.get("parse_error"))

    log.info("Done — %d crop, %d livestock advisories, parse_error=%s",
             crop_count, livestock_count, had_error)

    return {
        "status":          "success" if not had_error else "parsed_with_errors",
        "output":          out_blob,
        "crop_count":      crop_count,
        "livestock_count": livestock_count,
        "parse_error":     result.get("parse_error"),
    }


if __name__ == "__main__":
    result = run_pipeline()
    print(json.dumps(result, indent=2))
    # "skipped" (this file's own no-op status — see run_pipeline above) was
    # never actually returned as "skipped_duplicate"; that string didn't
    # match anything this function returns, so every no-op run (nothing new
    # to parse — the common case, since the bulletin only changes ~daily but
    # this runs every 6h) exited 1 and was reported as a CI failure even
    # though nothing was wrong. "parsed_with_errors" is a genuine partial
    # failure (Gemini ran but the result had a parse_error) and stays
    # excluded so CI still surfaces it.
    sys.exit(0 if result.get("status") in ("success", "skipped") else 1)
