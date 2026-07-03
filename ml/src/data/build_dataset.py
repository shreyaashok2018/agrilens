"""
Generic dataset builder for the config-driven pipeline.

This is now the ONLY place that loads/merges yield, climate, and market data
(it used to import functions out of train_v1.py — that script is retired, see
VERSIONS.md). Shared logic lives in src/data/core.py.

data config options consumed here:
  "label":        "yield" (default) -> {crop}_yield_kgha
                   "area_share"      -> {crop}_share_pct
  "use_climate":   bool, default True
  "presow_only":   bool, default False — if True, drop the full-season
                   kharif_/rabi_/annual_ ablation columns and keep only the
                   trailing-12-month presow_ columns
  "use_market":    bool, default False — merge in pre-sowing price features
                   from vellore_weekly_market.csv (src/data/market_features.py)

Returns from build():
  df                 — one row per Year, with label cols + feature cols
  base_feature_cols  — climate/Year features shared by every crop's model
  crop_market_cols    — dict {crop_key: [market feature cols for THIS crop only]}
                        empty dict if use_market is False. Crop-specific because
                        a crop's price model should not see other crops' prices.
  meta               — dict of bookkeeping info (rows, years, flags, label) for the run log
"""

from __future__ import annotations

from pathlib import Path

from src.data import core
from src.data.market_features import (
    MARKET_CROP_TO_KEY,
    load_market_features,
    load_market_features_weekly_short,
)


def build(data_cfg: dict, data_dir: Path):
    label = data_cfg.get("label", "yield")
    if label not in ("yield", "area_share"):
        raise ValueError(f"data.label must be 'yield' or 'area_share', got {label!r}")

    yield_df = core.load_yield_data()
    if label == "yield":
        yield_df = core.add_yield_cols(yield_df)
    else:
        yield_df = core.add_area_share_cols(yield_df)

    use_climate = data_cfg.get("use_climate", True)
    climate_df  = core.load_climate() if use_climate else None
    has_climate = climate_df is not None

    df = yield_df
    if has_climate:
        clim_annual = core.aggregate_climate(climate_df)
        df = df.merge(clim_annual, left_on="Year", right_on="year", how="left").drop(columns=["year"])

    if has_climate:
        base_feature_cols = core.get_feature_cols(df, has_climate=True)
        if data_cfg.get("presow_only", False):
            base_feature_cols = [
                c for c in base_feature_cols
                if not any(c.startswith(s) for s in ["kharif_", "rabi_", "annual_"])
            ]
    else:
        base_feature_cols = ["Year"]

    crop_market_cols: dict[str, list[str]] = {}
    if data_cfg.get("use_market", False):
        market_mode = data_cfg.get("market_mode", "stats")
        if market_mode == "weekly_short":
            window = data_cfg.get("market_weekly_window", 13)
            market_df = load_market_features_weekly_short(data_dir, window_weeks=window)
        elif market_mode == "stats":
            market_df = load_market_features(data_dir)
        else:
            raise ValueError(f"data.market_mode must be 'stats' or 'weekly_short', got {market_mode!r}")
        if "Year" in market_df.columns and len(market_df.columns) > 1:
            df = df.merge(market_df, on="Year", how="left")
            for crop_key in set(MARKET_CROP_TO_KEY.values()):
                cols = [c for c in market_df.columns if c.endswith(f"_{crop_key}")]
                if cols:
                    crop_market_cols[crop_key] = cols

    meta = {
        "label":        label,
        "has_climate":  has_climate,
        "use_market":   bool(crop_market_cols),
        "n_rows_total": len(df),
        "year_min":     int(df["Year"].min()),
        "year_max":     int(df["Year"].max()),
    }
    return df, base_feature_cols, crop_market_cols, meta


def feature_cols_for_crop(crop: str, base_feature_cols: list[str], crop_market_cols: dict) -> list[str]:
    """Each crop's model sees the shared climate features + ONLY its own market price features."""
    return base_feature_cols + crop_market_cols.get(crop, [])
