"""Crop ranking inference with SHAP-based explainability.

This module is the primary integration point for the FastAPI backend.
Every public function is typed and returns plain Python objects (dicts/lists)
so they serialise directly to JSON.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import shap

from config import (
    KNOWN_CROPS,
    RISK_THRESHOLDS,
    SCORE_WEIGHTS,
)
from src.data.preprocessor import ColumnTransformer, transform
from src.models.base import BaseModel

logger = logging.getLogger(__name__)

# ── Data contracts ─────────────────────────────────────────────────────────

@dataclass
class WeatherData:
    rainfall_mm: float
    temp_avg: float
    humidity: float


@dataclass
class MarketData:
    market_price: float
    price_change_pct: float
    volatility: float


@dataclass
class CropRecommendation:
    crop: str
    opportunity_score: float
    risk: str
    reasons: List[str]
    feature_contributions: Dict[str, float] = field(default_factory=dict)


# ── Risk classification ────────────────────────────────────────────────────

def classify_risk(score: float) -> str:
    if score >= RISK_THRESHOLDS["low"]:
        return "low"
    if score >= RISK_THRESHOLDS["medium"]:
        return "medium"
    return "high"


# ── Reason generation ──────────────────────────────────────────────────────

_FEATURE_LABELS = {
    "yield_proxy": "yield potential",
    "market_price": "market price",
    "price_change_pct": "price trend",
    "volatility": "price volatility",
    "rainfall_mm": "rainfall levels",
    "temp_avg": "temperature",
    "humidity": "humidity",
    "pH": "soil pH",
    "advisory_risk": "advisory risk",
    "pest_risk": "pest pressure",
    "soil_type": "soil type",
    "week": "seasonal timing",
}

_NEGATIVE_FEATURES = {"volatility", "advisory_risk", "pest_risk"}


def _generate_reasons(
    shap_values: np.ndarray,
    feature_names: list[str],
    top_n: int = 3,
) -> tuple[list[str], dict[str, float]]:
    """Convert SHAP values into human-readable reasons.

    Returns:
        (reasons, feature_contributions_dict)
    """
    contributions = dict(zip(feature_names, shap_values))
    sorted_contribs = sorted(contributions.items(), key=lambda x: abs(x[1]), reverse=True)

    reasons: list[str] = []
    for feat, val in sorted_contribs[:top_n]:
        label = _FEATURE_LABELS.get(feat, feat)
        is_negative_feature = feat in _NEGATIVE_FEATURES

        if val > 0:
            if is_negative_feature:
                reasons.append(f"Low {label} improves opportunity")
            else:
                reasons.append(f"Favourable {label} boosts opportunity")
        else:
            if is_negative_feature:
                reasons.append(f"High {label} reduces opportunity")
            else:
                reasons.append(f"Unfavourable {label} limits opportunity")

    return reasons, {k: round(float(v), 4) for k, v in contributions.items()}


# ── Row builder ────────────────────────────────────────────────────────────

def _build_inference_rows(
    district: str,
    week: int,
    year: int,
    weather: WeatherData,
    market: MarketData,
    crops: list[str],
    soil_type: str = "loam",
    pH: float = 6.5,
    advisory_risk: float = 3.0,
    pest_risk: float = 3.0,
    yield_proxy: float = 5.0,
) -> pd.DataFrame:
    """Construct one row per crop with the provided context."""
    records = []
    for crop in crops:
        records.append(
            {
                "district": district,
                "week": week,
                "year": year,
                "crop": crop,
                "rainfall_mm": weather.rainfall_mm,
                "temp_avg": weather.temp_avg,
                "humidity": weather.humidity,
                "market_price": market.market_price,
                "price_change_pct": market.price_change_pct,
                "volatility": market.volatility,
                "soil_type": soil_type,
                "pH": pH,
                "advisory_risk": advisory_risk,
                "pest_risk": pest_risk,
                "yield_proxy": yield_proxy,
            }
        )
    return pd.DataFrame(records)


# ── Public API ─────────────────────────────────────────────────────────────

class AgriLensPredictor:
    """Stateful predictor — load once, call predict_crop_rankings many times.

    Usage (FastAPI startup):
        predictor = AgriLensPredictor.from_artifacts(model_path, preprocessor_path)

    Usage (inference):
        results = predictor.predict_crop_rankings(district, week, year, weather, market)
    """

    def __init__(self, model: BaseModel, preprocessor: ColumnTransformer) -> None:
        self._model = model
        self._preprocessor = preprocessor
        self._explainer: shap.TreeExplainer | None = None
        self._feature_names: list[str] = []

    def _get_explainer(self, X: pd.DataFrame) -> shap.TreeExplainer:
        if self._explainer is None:
            self._explainer = shap.TreeExplainer(self._model.sklearn_model)
            self._feature_names = list(X.columns)
        return self._explainer

    @classmethod
    def from_artifacts(cls, model_path: str, preprocessor_path: str) -> "AgriLensPredictor":
        from src.models.base import BaseModel
        from src.data.preprocessor import load_preprocessor

        model = BaseModel.load(model_path)
        preprocessor = load_preprocessor(preprocessor_path)
        logger.info("AgriLensPredictor loaded from %s", model_path)
        return cls(model=model, preprocessor=preprocessor)

    def predict_crop_rankings(
        self,
        district: str,
        week: int,
        year: int,
        weather_data: WeatherData,
        market_data: MarketData,
        crops: list[str] | None = None,
        soil_type: str = "loam",
        pH: float = 6.5,
        advisory_risk: float = 3.0,
        pest_risk: float = 3.0,
        yield_proxy: float = 5.0,
    ) -> list[dict[str, Any]]:
        """Rank all crops for a given district, week, and context.

        Args:
            district: Target district name.
            week: ISO week number (1–52).
            year: Calendar year.
            weather_data: Current or forecast weather.
            market_data: Current market conditions.
            crops: List of crops to rank. Defaults to KNOWN_CROPS.
            soil_type: Dominant soil type for the district.
            pH: Soil pH.
            advisory_risk: Numeric advisory risk index (0–10).
            pest_risk: Numeric pest risk index (0–10).
            yield_proxy: Baseline yield proxy for the district (0–10).

        Returns:
            List of dicts ordered by opportunity_score descending, each with:
              crop, opportunity_score, risk, reasons, feature_contributions.
        """
        crops = crops or KNOWN_CROPS

        raw_df = _build_inference_rows(
            district=district,
            week=week,
            year=year,
            weather=weather_data,
            market=market_data,
            crops=crops,
            soil_type=soil_type,
            pH=pH,
            advisory_risk=advisory_risk,
            pest_risk=pest_risk,
            yield_proxy=yield_proxy,
        )

        X = transform(self._preprocessor, raw_df)
        scores = self._model.predict(X)

        explainer = self._get_explainer(X)
        shap_values = explainer.shap_values(X)  # shape: (n_crops, n_features)

        recommendations: list[dict[str, Any]] = []
        for i, crop in enumerate(crops):
            score = float(np.clip(scores[i], 0, 100))
            reasons, contributions = _generate_reasons(
                shap_values[i], self._feature_names
            )
            recommendations.append(
                {
                    "crop": crop,
                    "opportunity_score": round(score, 2),
                    "risk": classify_risk(score),
                    "reasons": reasons,
                    "feature_contributions": contributions,
                }
            )

        recommendations.sort(key=lambda r: r["opportunity_score"], reverse=True)
        return recommendations
