"""
AgriLens — FastAPI Backend

Endpoints:
  GET  /health
  GET  /advisories?district=Vellore   — reads GCS processed JSON from pdf_pipeline
  GET  /weather?district=Vellore      — stub, connect IMD API later
  GET  /market?district=Vellore       — stub, connect Agmarknet later
  POST /predict                        — crop risk ranking, ML stub
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from google.cloud import storage
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("agrilens_backend")

app = FastAPI(title="AgriLens API", version="1.0.0", docs_url="/docs")

GCS_BUCKET           = os.environ.get("GCS_BUCKET", "agrilens-all")
LATEST_ADVISORY_BLOB = "processed/vellore/latest.json"

# ── CORS — allow Firebase frontend + local dev ────────────────────────────
ALLOWED_ORIGINS = os.environ.get(
    "ALLOWED_ORIGINS",
    "http://localhost:5173,http://localhost:4173,http://localhost:3000,"
    "https://agrilens-498715.web.app,https://agrilens-498715.firebaseapp.com"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Request / Response schemas ────────────────────────────────────────────

class WeatherInput(BaseModel):
    rainfall_mm: float = Field(..., ge=0, le=500, description="Rainfall in mm")
    temp_avg: float = Field(..., ge=0, le=50, description="Average temperature °C")
    humidity: float = Field(..., ge=0, le=100, description="Humidity %")


class MarketInput(BaseModel):
    market_price: float = Field(..., ge=0, description="Current market price ₹/quintal")
    price_change_pct: float = Field(..., ge=-100, le=100, description="Price change % vs seasonal avg")
    volatility: float = Field(..., ge=0, le=1, description="Price volatility index (0–1)")


class PredictRequest(BaseModel):
    district: str = Field(..., description="Tamil Nadu district name")
    week: int = Field(..., ge=1, le=52, description="ISO week number")
    year: int = Field(..., ge=2020, le=2100)
    weather: WeatherInput
    market: MarketInput
    soil_type: Optional[str] = Field("loam", description="Dominant soil type")
    pH: Optional[float] = Field(6.5, ge=3.0, le=10.0)
    advisory_risk: Optional[float] = Field(3.0, ge=0, le=10)
    pest_risk: Optional[float] = Field(3.0, ge=0, le=10)
    yield_proxy: Optional[float] = Field(5.0, ge=0, le=10)


class CropResult(BaseModel):
    crop: str
    opportunity_score: float
    risk: str  # "low" | "medium" | "high"
    reasons: List[str]
    feature_contributions: Dict[str, float]


class PredictResponse(BaseModel):
    district: str
    week: int
    year: int
    generated_at: str
    recommendations: List[CropResult]


# ── ML Predictor (stub — replace with real predictor) ─────────────────────
# Your teammate should replace this section with:
#
#   import sys
#   sys.path.insert(0, "../ml")
#   from config import MODEL_FILENAME, MODELS_DIR, PREPROCESSOR_FILENAME
#   from src.inference.predictor import AgriLensPredictor, WeatherData, MarketData
#
#   predictor = AgriLensPredictor.from_artifacts(
#       model_path=str(MODELS_DIR / MODEL_FILENAME),
#       preprocessor_path=str(MODELS_DIR / PREPROCESSOR_FILENAME),
#   )
#
# And replace `_stub_predict` with a call to predictor.predict_crop_rankings(...)

STUB_CROPS = [
    ("rice",      82.1,  "low"),
    ("groundnut", 75.4,  "low"),
    ("soybean",   68.2,  "medium"),
    ("maize",     61.7,  "medium"),
    ("sugarcane", 54.0,  "medium"),
    ("cotton",    41.3,  "high"),
    ("wheat",     38.9,  "high"),
    ("jowar",     35.2,  "high"),
]

STUB_REASONS = {
    "low":    ["Favourable yield potential boosts opportunity",
               "Favourable market price boosts opportunity",
               "Low pest pressure improves opportunity"],
    "medium": ["Moderate yield potential noted",
               "Price trend slightly uncertain",
               "Adequate rainfall but humidity is borderline"],
    "high":   ["High price volatility reduces opportunity",
               "High pest pressure reduces opportunity",
               "Unfavourable temperature limits opportunity"],
}

def _stub_predict(req: PredictRequest) -> list[dict]:
    """Stub — returns plausible-looking fake rankings. Replace with real ML call."""
    results = []
    for crop, score, risk in STUB_CROPS:
        results.append({
            "crop": crop,
            "opportunity_score": round(score + (req.weather.rainfall_mm % 5) - 2, 2),
            "risk": risk,
            "reasons": STUB_REASONS[risk],
            "feature_contributions": {
                "yield_proxy": 0.18,
                "market_price": 0.12,
                "rainfall_mm": 0.10,
                "temp_avg": 0.08,
                "humidity": 0.06,
                "pest_risk": -0.05,
                "volatility": -0.04,
                "pH": 0.03,
            },
        })
    results.sort(key=lambda r: r["opportunity_score"], reverse=True)
    return results


# ── Routes ─────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok", "service": "agrilens-backend"}


@app.get("/advisories")
def get_advisories(district: str = Query("Vellore")):
    """
    Returns the latest parsed advisory JSON from GCS (written by pdf_pipeline).
    The blob path is fixed to Vellore for now; extend when more districts are added.
    """
    log.info("Advisory request — district=%s", district)
    try:
        client = storage.Client()
        blob   = client.bucket(GCS_BUCKET).blob(LATEST_ADVISORY_BLOB)
        if not blob.exists():
            raise HTTPException(status_code=404, detail="No advisory available yet. Run the pdf pipeline first.")
        return json.loads(blob.download_as_text())
    except HTTPException:
        raise
    except Exception as exc:
        log.error("Failed to fetch advisory: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/weather")
def get_weather(district: str = Query("Vellore")):
    """
    Weather summary for the dashboard.
    STUB — connect IMD API when ready. Replace this function body only.
    """
    return {
        "district":      district,
        "temp_c":        32,
        "condition":     "Light Rain",
        "humidity_pct":  74,
        "rainfall_mm":   8,
        "forecast_days": 3,
        "source":        "stub — IMD API pending",
    }


@app.get("/market")
def get_market(district: str = Query("Vellore")):
    """
    Market price highlights for the dashboard.
    STUB — connect Agmarknet API when ready. Replace this function body only.
    """
    return {
        "district": district,
        "highlights": [
            {"crop": "Paddy",     "price_qtl": 2450, "change_pct":  3.0},
            {"crop": "Groundnut", "price_qtl": 5200, "change_pct": -1.2},
            {"crop": "Banana",    "price_qtl":  980, "change_pct":  0.8},
        ],
        "source": "stub — Agmarknet API pending",
    }


@app.post("/predict", response_model=PredictResponse)
def predict(req: PredictRequest):
    log.info("Predict request — district=%s week=%d year=%d", req.district, req.week, req.year)
    try:
        # ── SWAP THIS LINE when real predictor is ready ──────────────────
        recommendations = _stub_predict(req)
        # ────────────────────────────────────────────────────────────────
    except Exception as e:
        log.exception("Prediction failed")
        raise HTTPException(status_code=500, detail=f"Prediction error: {e}")

    return PredictResponse(
        district=req.district,
        week=req.week,
        year=req.year,
        generated_at=datetime.utcnow().isoformat() + "Z",
        recommendations=[CropResult(**r) for r in recommendations],
    )
