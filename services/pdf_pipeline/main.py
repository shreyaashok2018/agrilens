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


def latest_json_needs_reparse(bucket: storage.Bucket) -> bool:
    """
    Returns True if latest.json either doesn't exist, has a parse_error,
    or has empty advisories — meaning we should re-parse even if the PDF is unchanged.
    """
    blob = bucket.blob(LATEST_BLOB)
    if not blob.exists():
        log.info("No latest.json found — will parse")
        return True
    try:
        data = json.loads(blob.download_as_text())
        if data.get("parse_error"):
            log.warning("latest.json has parse_error: %s — will re-parse", data["parse_error"])
            return True
        crop_count      = len(data.get("crop_advisories", []))
        livestock_count = len(data.get("livestock_advisories", []))
        if crop_count == 0 and livestock_count == 0:
            log.warning("latest.json has empty advisories — will re-parse")
            return True
        log.info("latest.json is good (%d crop, %d livestock advisories) — no re-parse needed",
                 crop_count, livestock_count)
        return False
    except Exception as e:
        log.warning("Could not read latest.json (%s) — will re-parse", e)
        return True


def run_pipeline() -> dict:
    log.info("=== PDF Pipeline starting ===")

    # Step 1: Get latest PDF
    blob_name, text = get_latest_text()
    if not blob_name:
        log.error("No PDF available — run scraper first")
        return {"status": "no_pdf"}

    client   = storage.Client()
    bucket   = client.bucket(GCS_BUCKET)
    manifest = load_processed_manifest(bucket)
    processed_blobs = {e["source_pdf"] for e in manifest["processed"]}

    # Step 2: Decide whether to parse
    already_processed = blob_name in processed_blobs
    needs_reparse     = latest_json_needs_reparse(bucket)

    if already_processed and not needs_reparse:
        log.info("Already processed and latest.json is good — skipping")
        return {"status": "skipped_duplicate", "source_pdf": blob_name}

    if already_processed and needs_reparse:
        log.info("PDF is a duplicate but latest.json needs re-parse — proceeding")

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

    # Step 5: Update manifest (only if not already there)
    if not already_processed:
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

    log.info("Done — %d crop advisories, %d livestock advisories, parse_error=%s",
             crop_count, livestock_count, had_error)

    return {
        "status":          "success" if not had_error else "parsed_with_errors",
        "output":          out_blob,
        "crop_count":      crop_count,
        "livestock_count": livestock_count,
        "parse_error":     result.get("parse_error"),
        "re_parsed":       already_processed,
    }


if __name__ == "__main__":
    result = run_pipeline()
    print(json.dumps(result, indent=2))
    sys.exit(0 if result.get("status") in ("success", "skipped_duplicate") else 1)
