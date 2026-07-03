"""
Market price feature aggregation — vellore_weekly_market.csv
==============================================================
Raw file: district, week (ISO week 1-53), year, crop, market, market_price,
          price_change_pct, volatility. One row per (week, crop, market).

This module turns that weekly/multi-market file into ONE ROW PER YEAR per
crop, using the FULL TRAILING YEAR of weekly prices before each sowing
decision — not a short 2-3 month snapshot. Same idea as the climate presow
windows in train_v1.py: a farmer deciding what to plant in June is informed
by a whole year of price history leading up to that point, not just the
last few weeks.

  presow_kharif = every weekly price point from the 12 months ending May
                  (last June through this May) → before June/July sowing
  presow_rabi   = every weekly price point from the 12 months ending Sep
                  (last Oct through this Sep)   → before Oct/Nov sowing

Both windows reach back into the previous calendar year. We still need ONE
number per year per crop to merge into the yield/climate dataset (each
training row = one year), so each window's ~52 weekly price points are
summarised into a few statistics — mean, latest value, and a simple trend
(end minus start) — rather than collapsed into a single average like before.
That keeps far more of the signal than one flat number while still fitting
the "one row per year" shape the model needs.

This file makes no assumption about which years are present in the CSV —
whatever years/crops/markets are in vellore_weekly_market.csv get used, so
swapping in a longer-history file (e.g. back to 1971) needs no code changes.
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

    This keeps several summary stats per window instead of one flat average,
    so a model can see level, recent value, AND direction of the pre-sowing
    price trend — closer to "the full year of data," while still giving each
    year-row a fixed-size feature vector (required for Ridge/RF to train on it).
    """
    path = Path(data_dir) / "vellore_weekly_market.csv"
    if not path.exists():
        print(f"⚠  {path.name} not found — skipping market features.")
        return pd.DataFrame(columns=["Year"])

    df = pd.read_csv(path)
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

    out = pd.DataFrame(rows).sort_values("Year").reset_index(drop=True)
    n_years = out["Year"].nunique()
    print(
        f"Loaded market features: {n_years} years "
        f"({int(out.Year.min())}-{int(out.Year.max())}), {len(MARKET_CROP_TO_KEY)} crops, "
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
