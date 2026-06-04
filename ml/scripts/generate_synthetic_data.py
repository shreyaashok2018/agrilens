"""Generate a synthetic AgriLens dataset for development and testing.

Usage:
    python scripts/generate_synthetic_data.py \
        --rows 5000 \
        --output data/raw/agrilens_synthetic.csv

The synthetic data respects agronomic plausibility:
  - Different crops have different yield ranges and preferred soils.
  - Price and volatility are loosely correlated.
  - Advisory/pest risk are inversely correlated with yield_proxy.

This is NOT a simulation — it is a structured noise generator designed
to produce data with enough signal for model development.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import numpy as np
import pandas as pd

from config import KNOWN_CROPS

RNG = np.random.default_rng(42)

DISTRICTS = [
    "Nashik", "Pune", "Aurangabad", "Nagpur", "Amravati",
    "Solapur", "Kolhapur", "Satara", "Latur", "Nanded",
]

SOIL_TYPES = ["sandy", "loamy_sand", "sandy_loam", "loam", "clay_loam", "silty_clay", "clay"]

# Per-crop agronomic priors (mean, std) for key features
CROP_PRIORS = {
    "rice":      {"yield": (6.5, 1.0), "price": (2100, 250), "soil_pref": ["silty_clay", "clay_loam"]},
    "wheat":     {"yield": (7.0, 0.9), "price": (1900, 200), "soil_pref": ["loam", "clay_loam"]},
    "maize":     {"yield": (5.8, 1.2), "price": (1700, 180), "soil_pref": ["loam", "sandy_loam"]},
    "sugarcane": {"yield": (8.0, 1.1), "price": (3200, 300), "soil_pref": ["loam", "clay_loam"]},
    "cotton":    {"yield": (4.5, 1.3), "price": (5800, 500), "soil_pref": ["clay_loam", "clay"]},
    "soybean":   {"yield": (6.0, 1.0), "price": (3800, 350), "soil_pref": ["loam", "sandy_loam"]},
    "groundnut": {"yield": (5.0, 1.1), "price": (4200, 400), "soil_pref": ["sandy_loam", "loam"]},
    "sunflower": {"yield": (5.5, 1.0), "price": (3600, 320), "soil_pref": ["sandy_loam", "loam"]},
    "jowar":     {"yield": (5.2, 1.2), "price": (1450, 150), "soil_pref": ["sandy_loam", "sandy"]},
    "bajra":     {"yield": (4.9, 1.1), "price": (1300, 140), "soil_pref": ["sandy", "loamy_sand"]},
}


def generate_dataset(n_rows: int) -> pd.DataFrame:
    records = []

    for _ in range(n_rows):
        crop = RNG.choice(KNOWN_CROPS)
        priors = CROP_PRIORS[crop]
        district = RNG.choice(DISTRICTS)
        week = int(RNG.integers(1, 53))
        year = int(RNG.integers(2020, 2026))

        yield_proxy = float(np.clip(RNG.normal(*priors["yield"]), 1.0, 10.0))
        market_price = float(np.clip(RNG.normal(*priors["price"]), 500, 15000))
        price_change_pct = float(RNG.normal(0, 8))
        volatility = float(np.clip(abs(RNG.normal(0.1, 0.07)), 0.01, 0.5))

        # Higher yield → lower risk (plausible agronomic inverse relationship)
        base_risk = max(0, 10 - yield_proxy + RNG.normal(0, 1.5))
        advisory_risk = float(np.clip(base_risk + RNG.normal(0, 1), 0, 10))
        pest_risk = float(np.clip(base_risk + RNG.normal(0, 1.5), 0, 10))

        # Seasonal climate variation by week
        season_factor = np.sin(2 * np.pi * week / 52)
        rainfall_mm = float(np.clip(RNG.normal(40 + 30 * season_factor, 20), 0, 300))
        temp_avg = float(np.clip(RNG.normal(28 - 6 * season_factor, 3), 15, 42))
        humidity = float(np.clip(RNG.normal(65 + 15 * season_factor, 10), 20, 100))

        soil_type = RNG.choice(
            priors["soil_pref"] if RNG.random() > 0.3 else SOIL_TYPES
        )
        pH = float(np.clip(RNG.normal(6.5, 0.6), 4.5, 9.0))

        records.append(
            {
                "district": district,
                "week": week,
                "year": year,
                "crop": crop,
                "rainfall_mm": round(rainfall_mm, 2),
                "temp_avg": round(temp_avg, 2),
                "humidity": round(humidity, 2),
                "market_price": round(market_price, 2),
                "price_change_pct": round(price_change_pct, 2),
                "volatility": round(volatility, 4),
                "soil_type": soil_type,
                "pH": round(pH, 2),
                "advisory_risk": round(advisory_risk, 2),
                "pest_risk": round(pest_risk, 2),
                "yield_proxy": round(yield_proxy, 2),
            }
        )

    return pd.DataFrame(records)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate synthetic AgriLens data")
    parser.add_argument("--rows", type=int, default=5000)
    parser.add_argument("--output", type=str, default="data/raw/agrilens_synthetic.csv")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    print(f"Generating {args.rows} synthetic records...")
    df = generate_dataset(args.rows)
    df.to_csv(output_path, index=False)
    print(f"Saved to {output_path}")
    print(df.describe().to_string())


if __name__ == "__main__":
    main()
