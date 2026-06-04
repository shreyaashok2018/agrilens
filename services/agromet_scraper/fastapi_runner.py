"""
Cloud Run HTTP wrapper around the scraper.
Cloud Scheduler sends POST /run every 6 hours.
"""

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from scraper import run_scraper
import logging

log = logging.getLogger("agromet_runner")
app = FastAPI(title="AgriLens Agromet Scraper", docs_url=None)


@app.post("/run")
def run():
    try:
        return JSONResponse(content=run_scraper())
    except Exception as exc:
        log.exception("Scraper failed")
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/health")
def health():
    return {"status": "ok"}
