"""Prediction script — run crop rankings for a district/week from the CLI.

Usage:
    python scripts/predict.py \
        --district "Nashik" \
        --week 12 \
        --year 2025 \
        --rainfall 45.2 \
        --temp 28.5 \
        --humidity 72 \
        --market-price 2200 \
        --price-change 5.3 \
        --volatility 0.12

Outputs a JSON array of ranked crop recommendations to stdout.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from config import MODEL_FILENAME, MODELS_DIR, PREPROCESSOR_FILENAME
from src.inference.predictor import AgriLensPredictor, MarketData, WeatherData

logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
)
logger = logging.getLogger("predict")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AgriLens crop ranking inference")
    parser.add_argument("--district", required=True)
    parser.add_argument("--week", type=int, required=True)
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--rainfall", type=float, required=True)
    parser.add_argument("--temp", type=float, required=True)
    parser.add_argument("--humidity", type=float, required=True)
    parser.add_argument("--market-price", type=float, required=True)
    parser.add_argument("--price-change", type=float, required=True)
    parser.add_argument("--volatility", type=float, required=True)
    parser.add_argument("--soil-type", type=str, default="loam")
    parser.add_argument("--ph", type=float, default=6.5)
    parser.add_argument("--advisory-risk", type=float, default=3.0)
    parser.add_argument("--pest-risk", type=float, default=3.0)
    parser.add_argument("--yield-proxy", type=float, default=5.0)
    parser.add_argument(
        "--model-dir",
        type=str,
        default=str(MODELS_DIR),
        help="Directory containing saved model artifacts",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    model_dir = Path(args.model_dir)

    predictor = AgriLensPredictor.from_artifacts(
        model_path=str(model_dir / MODEL_FILENAME),
        preprocessor_path=str(model_dir / PREPROCESSOR_FILENAME),
    )

    weather = WeatherData(
        rainfall_mm=args.rainfall,
        temp_avg=args.temp,
        humidity=args.humidity,
    )
    market = MarketData(
        market_price=args.market_price,
        price_change_pct=args.price_change,
        volatility=args.volatility,
    )

    rankings = predictor.predict_crop_rankings(
        district=args.district,
        week=args.week,
        year=args.year,
        weather_data=weather,
        market_data=market,
        soil_type=args.soil_type,
        pH=args.ph,
        advisory_risk=args.advisory_risk,
        pest_risk=args.pest_risk,
        yield_proxy=args.yield_proxy,
    )

    print(json.dumps(rankings, indent=2))


if __name__ == "__main__":
    main()
