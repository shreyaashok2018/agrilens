"""
AgriLens — PDF Pipeline Orchestrator
Runs after the scraper: extracts text from latest PDF, parses with Gemini,
stores structured advisory JSON to GCS processed/ folder.

Run locally:  python3 main.py
GitHub Actions: called automatically after scraper job.
"""

import json
import logging
import os
import sys
from datetime import datetime, timezone

from google.cloud import storage

from extractor import get_latest_text
from parser import parse_bulletin

GCS_BUCKET          = os.environ.get("GCS_BUCKET", "agrilens-storage")
PROCESSED_PREFIX    = "processed/vellore"
PROCESSED_MANIFEST  = "processed/manifest.json"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
)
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


def run_pipeline() -> dict:
    log.info("=== PDF Pipeline starting ===")

    # Step 1: Extract text from latest PDF
    blob_name, text = get_latest_text()
    if not blob_name:
        log.error("No PDF available to process")
        return {"status": "no_pdf"}

    # Step 2: Check if already processed
    client   = storage.Client()
    bucket   = client.bucket(GCS_BUCKET)
    manifest = load_processed_manifest(bucket)
    processed_blobs = {e["source_pdf"] for e in manifest["processed"]}

    if blob_name in processed_blobs:
        log.info("Already processed: %s", blob_name)
        return {"status": "skipped_duplicate", "source_pdf": blob_name}

    # Step 3: Parse with Gemini
    log.info("Parsing bulletin with Gemini...")
    result = parse_bulletin(text)
    result["source_pdf"]    = f"gs://{GCS_BUCKET}/{blob_name}"
    result["processed_at"]  = datetime.now(timezone.utc).isoformat()

    # Step 4: Store JSON to GCS
    now       = datetime.now(timezone.utc)
    filename  = f"{now.strftime('%Y%m%d_%H%M%S')}_advisory.json"
    out_blob  = f"{PROCESSED_PREFIX}/{now.year}/{now.strftime('%m')}/{filename}"
    latest_blob = f"{PROCESSED_PREFIX}/latest.json"

    payload = json.dumps(result, indent=2, ensure_ascii=False)

    # Timestamped archive — historical record
    bucket.blob(out_blob).upload_from_string(payload, content_type="application/json")
    log.info("Stored archive: gs://%s/%s", GCS_BUCKET, out_blob)

    # Fixed latest path — what the backend and voicebot always read
    bucket.blob(latest_blob).upload_from_string(payload, content_type="application/json")
    log.info("Updated latest: gs://%s/%s", GCS_BUCKET, latest_blob)

    # Step 5: Update processed manifest
    manifest["processed"].append({
        "source_pdf":   blob_name,
        "output_blob":  out_blob,
        "processed_at": result["processed_at"],
        "advisory_count": len(result.get("advisories", [])),
    })
    save_processed_manifest(bucket, manifest)

    log.info("Done — %d advisories extracted", len(result.get("advisories", [])))
    return {"status": "success", "output": out_blob, "advisory_count": len(result.get("advisories", []))}


if __name__ == "__main__":
    result = run_pipeline()
    print(json.dumps(result, indent=2))
    sys.exit(0 if result.get("status") in ("success", "skipped_duplicate") else 1)
