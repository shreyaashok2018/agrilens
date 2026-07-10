"""
Market price feature aggregation — two complementary sources
=============================================================

SOURCE A: market_analyzed_1966-2002.csv  (NEW)
  Annual harvest price data from ICRISAT/govt records for North Arcot /
  Vellore district.  One row per year, one column per crop.
  Missing values encoded as -1.0 (sentinel → treated as NaN here).
  Provides: harvest price (Rs/quintal), YoY price change %, annual volatility.

  Pre-sowing interpretation: the harvest price for year Y is the best proxy
  a farmer has for what prices might look like in year Y+1.  We therefore
  LAG prices by one year — presow features for year Y use year Y-1 harvest
  prices.  Change % and volatility are taken from year Y directly (they
  reflect the year's trajectory, which is known by sowing time).

SOURCE B: vellore_weekly_market.csv  (existing)
  Weekly price data for 2003-present.  Aggregated into trailing-12-month
  pre-sowing windows exactly as before (no change to that logic).

MERGE STRATEGY:
  The two sources are concatenated — historical covers 1966-2002, weekly
  covers 2003+.  They don't overlap.  Before this addition, use_market=true
  meant keeping only 2003-2017 rows (15 of 28) — a 46% row loss.  With
  historical data the full 1990-2017 yield window is covered, so row count
  is preserved.

Both sources produce identical output column shapes:
  presow_kharif_price_{crop}      — mean / lagged annual price
  presow_kharif_price_last_{crop} — most recent price in window
  presow_kharif_trend_{crop}      — price direction (change % or end-start)
  presow_kharif_volatility_{crop} — price volatility in window
  presow_rabi_* (same four)       — rabi sowing window equivalent

For annual data kharif and rabi get the same values (only one price point
per year), which is a simplification but far better than dropping the rows.
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pandas as pd

_ML_ROOT = Path(__file__).resolve().parents[2]   # ml/
if str(_ML_ROOT) not in sys.path:
    sys.path.insert(0, str(_ML_ROOT))

from src.data.core import PRESOW_WINDOWS, trailing_yearmonths  # single source of truth, noqa: E402

# Map raw crop names in vellore_weekly_market.csv -> the crop keys used
# everywhere else in the ml/ pipeline (src/data/core.py CROPS dict).
MARKET_CROP_TO_KEY = {
    "rice":           "rice",
    "sorghum":        "sorghum",
    "pearl millet":   "pearl_millet",
    "maize":          "maize",
    "finger millet":  "finger_millet",
    "groundnut":      "groundnut",
    "sugarcane":      "sugarcane",
    "cotton":         "cotton",
    # present in the file but not in the yield/MSP CROPS dict — kept out on purpose
    # "sesame", "horse gram", "greengram", "banana", "blackgram"
}

# ── Historical CSV column mappings (market_analyzed_1966-2002.csv) ─────────────
# Using PADDY price for rice (paddy = unprocessed rice, what farmers actually sell).
# SUGARCANE GUR is the jaggery form — closest proxy for farm-gate sugarcane price.
_HIST_PRICE_COL = {
    "rice":          "PADDY HARVEST PRICE (Rs per Quintal)",
    "sorghum":       "SORGHUM HARVEST PRICE (Rs per Quintal)",
    "pearl_millet":  "PEARL MILLET HARVEST PRICE (Rs per Quintal)",
    "maize":         "MAIZE HARVEST PRICE (Rs per Quintal)",
    "finger_millet": "FINGER MILLET HARVEST PRICE (Rs per Quintal)",
    "groundnut":     "GROUNDNUT HARVEST PRICE (Rs per Quintal)",
    "sugarcane":     "SUGARCANE GUR HARVEST PRICE (Rs per Quintal)",
    "cotton":        "COTTON KAPAS HARVEST PRICE (Rs per Quintal)",
}
_HIST_CHANGE_COL = {
    "rice":          "PADDY PRICE CHANGE %",
    "sorghum":       "SORGHUM PRICE CHANGE %",
    "pearl_millet":  "PEARL MILLET PRICE CHANGE %",
    "maize":         "MAIZE PRICE CHANGE %",
    "finger_millet": "FINGER MILLET PRICE CHANGE %",
    "groundnut":     "GROUNDNUT PRICE CHANGE %",
    "sugarcane":     "SUGARCANE GUR PRICE CHANGE %",
    "cotton":        "COTTON KAPAS PRICE CHANGE %",
}
_HIST_VOL_COL = {
    "rice":          "PADDY VOLATILITY",
    "sorghum":       "SORGHUM VOLATILITY",
    "pearl_millet":  "PEARL MILLET VOLATILITY",
    "maize":         "MAIZE VOLATILITY",
    "finger_millet": "FINGER MILLET VOLATILITY",
    "groundnut":     "GROUNDNUT VOLATILITY",
    "sugarcane":     "SUGARCANE GUR VOLATILITY",
    "cotton":        "COTTON KAPAS VOLATILITY",
}
_HIST_SENTINEL = -1.0   # missing-value encoding used throughout the historical CSV


def _load_market_features_historical(data_dir: Path) -> pd.DataFrame:
    """
    Loads market_analyzed_1966-2002.csv and returns a DataFrame with the
    same column shape as load_market_features() — one row per Year with
    presow_kharif_* and presow_rabi_* feature columns for each crop.

    Pre-sowing logic:
      price / price_last  → previous year's harvest price (lag 1 year)
                            A farmer in Jun/Oct of year Y saw year Y-1 prices.
      trend               → YoY price change % for year Y (already in CSV)
      volatility          → annual volatility for year Y (already in CSV)

    Both kharif and rabi windows get identical values (annual data — no
    intra-year resolution to distinguish June vs October sowing windows).

    -1.0 sentinel → NaN throughout.
    """
    path = Path(data_dir) / "market_analyzed_1966-2002.csv"
    if not path.exists():
        return pd.DataFrame(columns=["Year"])

    raw = pd.read_csv(path)
    raw = raw.replace(_HIST_SENTINEL, float("nan"))
    raw = raw.sort_values("Year").reset_index(drop=True)

    crop_keys = list(_HIST_PRICE_COL.keys())
    rows = []

    for i, row in raw.iterrows():
        year = int(row["Year"])
        feat: dict = {"Year": year}

        # Lag price by one row (previous year) — NaN for the first year
        prev_price: dict[str, float | None] = {}
        if i > 0:
            prev_row = raw.iloc[i - 1]
            for crop in crop_keys:
                prev_price[crop] = prev_row.get(_HIST_PRICE_COL[crop])
        else:
            prev_price = {crop: float("nan") for crop in crop_keys}

        for crop in crop_keys:
            price     = prev_price[crop]
            trend     = row.get(_HIST_CHANGE_COL[crop])
            vol       = row.get(_HIST_VOL_COL[crop])

            for season in ("presow_kharif", "presow_rabi"):
                feat[f"{season}_price_{crop}"]       = round(price, 2)     if pd.notna(price) else None
                feat[f"{season}_price_last_{crop}"]  = round(price, 2)     if pd.notna(price) else None
                feat[f"{season}_trend_{crop}"]       = round(trend, 4)     if pd.notna(trend) else None
                feat[f"{season}_volatility_{crop}"]  = round(vol,   4)     if pd.notna(vol)   else None

        rows.append(feat)

    out = pd.DataFrame(rows).sort_values("Year").reset_index(drop=True)
    n_years  = out["Year"].nunique()
    n_filled = int(out.drop(columns=["Year"]).notna().sum().sum())
    n_total  = (len(out)) * (len(out.columns) - 1)
    print(
        f"Loaded historical market features: {n_years} years "
        f"({int(out.Year.min())}-{int(out.Year.max())}), "
        f"{n_filled}/{n_total} feature cells non-null "
        f"(annual harvest price, lagged 1 year as pre-sowing proxy)"
    )
    return out


def _iso_week_to_month(year: int, week: int) -> int | None:
    """Convert an (ISO year, ISO week) pair to the calendar month of that week's Monday."""
    try:
        return date.fromisocalendar(int(year), int(week), 1).month
    except ValueError:
        # some years don't have a week 53 — skip those rows
        return None


def load_market_features(data_dir: Path) -> pd.DataFrame:
    """
    Returns one row per Year with columns, for each crop in MARKET_CROP_TO_KEY:
      presow_kharif_price_<crop>      mean weekly price, 12 months ending May
      presow_kharif_price_last_<crop> most recent weekly price in that window
      presow_kharif_trend_<crop>      last weekly price minus first (simple direction)
      presow_kharif_volatility_<crop> mean weekly volatility, same window
      (and the same four for presow_rabi, 12 months ending Sep)

    Automatically merges two sources:
      1. market_analyzed_1966-2002.csv → annual data (lagged 1yr as pre-sowing proxy)
      2. vellore_weekly_market.csv     → weekly data 2003+ aggregated into presow windows

    The two sources are non-overlapping in year range, so pd.concat is safe.
    If either file is absent, the available source is used alone.
    """
    data_dir = Path(data_dir)
    weekly_path = data_dir / "vellore_weekly_market.csv"
    if not weekly_path.exists():
        print(f"⚠  {weekly_path.name} not found — trying historical only.")
        hist = _load_market_features_historical(data_dir)
        if hist.empty:
            print("⚠  No market data found at all — skipping market features.")
        return hist

    # ── Weekly source (2003+) ────────────────────────────────────────────────
    df = pd.read_csv(weekly_path)
    df["crop_key"] = df["crop"].str.strip().str.lower().map(MARKET_CROP_TO_KEY)
    df = df.dropna(subset=["crop_key"])

    df["month"] = df.apply(lambda r: _iso_week_to_month(r["year"], r["week"]), axis=1)
    df = df.dropna(subset=["month"])
    df["year"] = df["year"].astype(int)
    df["month"] = df["month"].astype(int)
    df["yearmonth"] = list(zip(df["year"], df["month"]))

    years = sorted(df["year"].unique())
    rows = []
    for year in years:
        row = {"Year": int(year)}
        for season, cfg in PRESOW_WINDOWS.items():
            wanted = trailing_yearmonths(year, cfg["end_month"], cfg["length"])
            window_df = df[df["yearmonth"].isin(wanted)]
            for crop_key in set(MARKET_CROP_TO_KEY.values()):
                sub = window_df[window_df["crop_key"] == crop_key].sort_values(
                    ["year", "week"]
                )
                mean_col  = f"{season}_price_{crop_key}"
                last_col  = f"{season}_price_last_{crop_key}"
                trend_col = f"{season}_trend_{crop_key}"
                vol_col   = f"{season}_volatility_{crop_key}"
                if sub.empty:
                    row[mean_col] = row[last_col] = row[trend_col] = row[vol_col] = None
                else:
                    row[mean_col]  = round(sub["market_price"].mean(), 2)
                    row[last_col]  = round(sub["market_price"].iloc[-1], 2)
                    row[trend_col] = round(
                        sub["market_price"].iloc[-1] - sub["market_price"].iloc[0], 2
                    )
                    row[vol_col]   = round(sub["volatility"].mean(), 4)
        rows.append(row)

    weekly_df = pd.DataFrame(rows).sort_values("Year").reset_index(drop=True)

    # ── Merge: historical (1966-2002) + weekly (2003+) ───────────────────────
    hist_df = _load_market_features_historical(data_dir)
    if not hist_df.empty:
        # Align columns — historical may be missing some if a crop had no data
        out = pd.concat([hist_df, weekly_df], ignore_index=True, sort=False)
    else:
        out = weekly_df

    out = out.sort_values("Year").reset_index(drop=True)
    n_years = out["Year"].nunique()
    yr_min, yr_max = int(out.Year.min()), int(out.Year.max())
    print(
        f"Loaded market features: {n_years} years ({yr_min}-{yr_max}), "
        f"{len(MARKET_CROP_TO_KEY)} crops — "
        f"historical 1966-2002 (annual, lagged) + weekly 2003+, "
        f"trailing-12-month pre-sowing windows (mean/last/trend/volatility)"
    )
    return out


def load_market_features_weekly_short(data_dir: Path, window_weeks: int = 13) -> pd.DataFrame:
    """
    EXPERIMENTAL, opt-in alternative to load_market_features() — does NOT touch
    the default trailing-12-month/4-stats pipeline above. Enable via
    config: {"data": {"use_market": true, "market_mode": "weekly_short",
    "market_weekly_window": 13}}.

    Instead of summarising ~52 weekly prices per presow window into 4 stats,
    this keeps the last `window_weeks` individual weekly prices as SEPARATE
    features: presow_kharif_w01_price_<crop> ... presow_kharif_w{N}_price_<crop>
    (and the same for presow_rabi), where w01 is the most recent week before
    the cutoff and w{N} is the oldest.

    Why this exists: shrinking the window from 12 months to ~3 months
    (13 weeks) is the natural way to add more raw weekly detail WITHOUT also
    multiplying the row-to-feature ratio problem by 4x (52 weeks instead of
    13). Even so, with N crops worth of features this gets large fast for the
    ~28 training rows available — see the "why not 52 features" explainer in
    VERSIONS.md / the chat history. Treat any results from this path as a
    pure ablation/curiosity check, not something to trust over the default.
    """
    path = Path(data_dir) / "vellore_weekly_market.csv"
    if not path.exists():
        print(f"⚠  {path.name} not found — skipping market features.")
        return pd.DataFrame(columns=["Year"])

    df = pd.read_csv(path)
    df["crop_key"] = df["crop"].str.strip().str.lower().map(MARKET_CROP_TO_KEY)
    df = df.dropna(subset=["crop_key"])
    df["year"] = df["year"].astype(int)
    df["week"] = df["week"].astype(int)

    # Cutoff = the ISO week of the 1st of the window's end_month, per PRESOW_WINDOWS.
    years = sorted(df["year"].unique())
    rows = []
    for year in years:
        row = {"Year": int(year)}
        for season, cfg in PRESOW_WINDOWS.items():
            cutoff_year, cutoff_month = year, cfg["end_month"]
            cutoff_iso_year, cutoff_iso_week, _ = date(cutoff_year, cutoff_month, 1).isocalendar()
            # absolute week index so we can take "the N weeks immediately before cutoff"
            df["abs_week"] = df["year"] * 53 + df["week"]
            cutoff_abs = cutoff_iso_year * 53 + cutoff_iso_week
            window_df = df[(df["abs_week"] < cutoff_abs) & (df["abs_week"] >= cutoff_abs - window_weeks)]
            for crop_key in set(MARKET_CROP_TO_KEY.values()):
                sub = window_df[window_df["crop_key"] == crop_key].sort_values("abs_week", ascending=False)
                prices = sub["market_price"].tolist()
                for w in range(window_weeks):
                    col = f"{season}_w{w+1:02d}_price_{crop_key}"
                    row[col] = round(prices[w], 2) if w < len(prices) else None
        rows.append(row)

    out = pd.DataFrame(rows).sort_values("Year").reset_index(drop=True)
    n_years = out["Year"].nunique()
    n_feat_cols = len(out.columns) - 1
    print(
        f"Loaded EXPERIMENTAL weekly-short market features: {n_years} years "
        f"({int(out.Year.min())}-{int(out.Year.max())}), {len(MARKET_CROP_TO_KEY)} crops, "
        f"{window_weeks}-week windows -> {n_feat_cols} raw weekly-price columns total "
        f"(individual weeks, not summary stats)"
    )
    return out


if __name__ == "__main__":
    # Quick manual check: python src/data/market_features.py (run from ml/)
    feats = load_market_features(Path(__file__).resolve().parents[2] / "data")
    print(feats.head(10).to_string())
    print(f"\nColumns ({len(feats.columns)}): {list(feats.columns)}")
    print(f"\nNon-null counts:\n{feats.notna().sum()}")

    print("\n--- experimental weekly-short variant ---")
    feats2 = load_market_features_weekly_short(Path(__file__).resolve().parents[2] / "data", window_weeks=13)
    print(f"Columns ({len(feats2.columns)})")
