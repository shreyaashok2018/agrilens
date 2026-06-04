"""Dataset loading with schema validation."""

from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = {
    "district",
    "week",
    "year",
    "crop",
    "rainfall_mm",
    "temp_avg",
    "humidity",
    "market_price",
    "price_change_pct",
    "volatility",
    "soil_type",
    "pH",
    "advisory_risk",
    "pest_risk",
    "yield_proxy",
}


def load_dataset(path: str | Path) -> pd.DataFrame:
    """Load and minimally validate the AgriLens CSV dataset.

    Args:
        path: Path to the CSV file.

    Returns:
        Raw DataFrame with all original columns.

    Raises:
        FileNotFoundError: If the path does not exist.
        ValueError: If required columns are missing.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Dataset not found: {path}")

    df = pd.read_csv(path, low_memory=False)
    logger.info("Loaded %d rows × %d columns from %s", len(df), df.shape[1], path)

    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Dataset is missing required columns: {missing}")

    return df
