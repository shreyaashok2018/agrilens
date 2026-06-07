"""
Extracts text from the latest Vellore agromet PDF in GCS.
"""

import io
import json
import logging
import os

import fitz  # PyMuPDF
from google.cloud import storage

GCS_BUCKET     = os.environ.get("GCS_BUCKET", "agrilens-all")
MANIFEST_BLOB  = "agromet-pdfs/manifest.json"

log = logging.getLogger("pdf_extractor")


def get_latest_pdf_blob(bucket: storage.Bucket) -> str | None:
    """Returns GCS blob name of the most recently downloaded PDF."""
    manifest_blob = bucket.blob(MANIFEST_BLOB)
    if not manifest_blob.exists():
        log.error("Manifest not found — run scraper first")
        return None
    manifest = json.loads(manifest_blob.download_as_text())
    entries = manifest.get("downloaded", [])
    if not entries:
        log.error("No PDFs in manifest yet")
        return None
    # Most recent entry is last
    return entries[-1]["blob"]


def extract_text(bucket: storage.Bucket, blob_name: str) -> str:
    """Downloads PDF from GCS and extracts all text using PyMuPDF."""
    log.info("Downloading: gs://%s/%s", GCS_BUCKET, blob_name)
    pdf_bytes = bucket.blob(blob_name).download_as_bytes()

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    pages = []
    for page in doc:
        text = page.get_text("text").strip()
        if text:
            pages.append(text)
    doc.close()

    full_text = "\n\n".join(pages)
    log.info("Extracted %d characters from %d pages", len(full_text), len(pages))
    return full_text


def get_latest_text() -> tuple[str, str] | tuple[None, None]:
    """
    Returns (blob_name, extracted_text) for the latest PDF.
    Returns (None, None) if no PDF available.
    """
    client = storage.Client()
    bucket = client.bucket(GCS_BUCKET)
    blob_name = get_latest_pdf_blob(bucket)
    if not blob_name:
        return None, None
    text = extract_text(bucket, blob_name)
    return blob_name, text
