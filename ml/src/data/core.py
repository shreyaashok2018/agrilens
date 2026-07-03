"""
Single source of truth for loading/aggregating the Vellore yield + climate data.

This used to live duplicated across train_v0.py and train_v1.py (and
build_dataset.py used to import the functions back out of train_v1.py).
Now that train_v0.py/train_v1.py are retired in favour of the config-driven
pipeline (see VERSIONS.md — "train_v0.py / train_v1.py retired"), this is the
ONLY place this logic is defined. Nothing else should reimplement it.

Two label types are supported, controlled by data config `"label"`:
  "yield"       -> {crop}_yield_kgha   (kg per hectare — v1's original label)
  "area_share"  -> {crop}_share_pct    (% of total cultivated area — v0's original label)
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

DATA_DIR = Path(__file__).resolve().parents[2] / "data"   # ml/data

CROPS = {
    "rice":          "RICE",
    "sorghum":       "SORGHUM",
    "pearl_millet":  "PEARL MILLET",
    "maize":         "MAIZE",
    "finger_millet": "FINGER MILLET",
    "groundnut":     "GROUNDNUT",
    "sugarcane":     "SUGARCANE",
    "cotton":        "COTTON",
}

# Pre-sowing windows: full trailing 12 months ending the month before sowing.
# presow_kharif = 12 months ending May  -> known before June/July kharif sowing
# presow_rabi   = 12 months ending Sep  -> known before Oct/Nov rabi sowing
# Both cross into the previous calendar year (see trailing_yearmonths()).
PRESOW_WINDOWS = {
    "presow_kharif": {"end_month": 5, "length": 12},
    "presow_rabi":   {"end_month": 9, "length": 12},
}

# Full-season windows, kept ONLY for ablation comparison (not actionable at
# sowing time, since they use climate from during/after the season).
SEASONS = {
    "kharif": [6, 7, 8, 9, 10, 11],
    "rabi":   [12, 1, 2, 3],
    "annual": list(range(1, 13)),
}


# ── Yield / area-share labels ────────────────────────────────────────────

def load_yield_data() -> pd.DataFrame:
    path = DATA_DIR / "Area, Yield - Vellore.csv"
    df   = pd.read_csv(path)
    df.columns = df.columns.str.strip().str.replace('"', '')
    for col in df.select_dtypes("object").columns:
        df[col] = df[col].astype(str).str.replace('"', '').str.strip()
    for col in df.columns:
        if col not in ("State Name", "Dist Name"):
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["Year"]).sort_values("Year").reset_index(drop=True)


def add_yield_cols(df: pd.DataFrame) -> pd.DataFrame:
    """Adds {crop}_yield_kgha columns (kg per hectare)."""
    for name, key in CROPS.items():
        raw_col = f"{key} YIELD (Kg per ha)"
        if raw_col in df.columns:
            df[f"{name}_yield_kgha"] = pd.to_numeric(df[raw_col], errors="coerce")
    return df


def add_area_share_cols(df: pd.DataFrame) -> pd.DataFrame:
    """Adds {crop}_share_pct columns (% of total cultivated area that year)."""
    area_cols = {name: f"{key} AREA (1000 ha)" for name, key in CROPS.items()}
    missing = [c for c in area_cols.values() if c not in df.columns]
    if missing:
        return df
    total = sum(df[c] for c in area_cols.values())
    for name, col in area_cols.items():
        df[f"{name}_share_pct"] = (df[col] / total * 100).round(4)
    df["total_area_1000ha"] = total
    return df


# ── Climate ───────────────────────────────────────────────────────────────

def load_climate() -> pd.DataFrame | None:
    path = DATA_DIR / "climate_historical_vellore.csv"
    if not path.exists():
        print(f"\n⚠  climate_historical_vellore.csv not found.")
        print("   Run: python fetch_climate_historical.py")
        print("   Training will proceed with Year-only features (reduced accuracy).\n")
        return None
    df = pd.read_csv(path)
    print(f"Loaded climate: {len(df)} rows ({int(df.year.min())}-{int(df.year.max())})")
    return df


def trailing_yearmonths(year: int, end_month: int, length: int) -> set[tuple[int, int]]:
    """(calendar_year, month) pairs covering `length` months back from `end_month`
    of `year` -- e.g. (2010, 5, 12) = June 2009 through May 2010."""
    pairs = set()
    y, m = year, end_month
    for _ in range(length):
        pairs.add((y, m))
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    return pairs


def aggregate_climate(climate_df: pd.DataFrame) -> pd.DataFrame:
    """One row per year: presow_kharif_*/presow_rabi_* (trailing 12mo, primary
    features) + kharif_*/rabi_*/annual_* (full-season, ablation only)."""
    rows = []
    for year, grp in climate_df.groupby("year"):
        row = {"year": year}

        for season, cfg in PRESOW_WINDOWS.items():
            wanted = trailing_yearmonths(year, cfg["end_month"], cfg["length"])
            sub = climate_df[
                climate_df[["year", "month"]].apply(tuple, axis=1).isin(wanted)
            ]
            if sub.empty:
                row[f"{season}_temp"] = row[f"{season}_precip"] = row[f"{season}_humidity"] = np.nan
            else:
                row[f"{season}_temp"]     = round(sub["temp_c"].mean(), 3)
                row[f"{season}_precip"]   = round(sub["precip_mm"].sum(), 2)
                row[f"{season}_humidity"] = round(sub["humidity_pct"].mean(), 3)

        for season, months in SEASONS.items():
            if season == "rabi":
                prev = climate_df[
                    (climate_df["year"] == year - 1) & (climate_df["month"] == 12)
                ]
                cur  = grp[grp["month"].isin([1, 2, 3])]
                sub  = pd.concat([prev, cur])
            else:
                sub = grp[grp["month"].isin(months)]
            if sub.empty:
                row[f"{season}_temp"] = row[f"{season}_precip"] = row[f"{season}_humidity"] = np.nan
            else:
                row[f"{season}_temp"]     = round(sub["temp_c"].mean(), 3)
                row[f"{season}_precip"]   = round(sub["precip_mm"].sum(), 2)
                row[f"{season}_humidity"] = round(sub["humidity_pct"].mean(), 3)
        rows.append(row)
    return pd.DataFrame(rows)


def get_feature_cols(df: pd.DataFrame, has_climate: bool) -> list[str]:
    base = ["Year"]
    if has_climate:
        presow = [c for c in df.columns if c.startswith("presow_")]
        full   = [c for c in df.columns
                  if any(c.startswith(s) for s in ["kharif_", "rabi_", "annual_"])]
        base  += presow + full
    return base
