"""Composite target generation: opportunity_score.

Formula justification
─────────────────────
opportunity_score ∈ [0, 100] is a weighted linear combination of four
sub-scores, each normalised to [0, 1] before weighting.

  yield_score (35%)
    yield_proxy is the closest proxy for actual agricultural output.
    It is given the highest weight because it directly captures
    agronomic potential for the crop in that district.

  market_score (30%)
    Combines three signals:
      • market_price (50%): absolute price level drives revenue.
      • price_change_pct (30%): positive momentum suggests increasing
        demand — forward-looking signal.
      • volatility (20%, negative): high volatility increases income
        risk even when average prices are attractive.

  climate_score (20%)
    Encodes how suitable current conditions are without crop-specific
    optima (which require a lookup table not yet available):
      • rainfall_mm scored with a bell-shaped transform peaked at the
        median of each district-crop distribution; the further from the
        peak, the lower the score.
      • temp_avg similarly bell-shaped.
      • humidity contributes positively but with less weight.

  risk_mitigation_score (15%)
    advisory_risk and pest_risk are explicitly negative factors.
    Encoded as 1 - risk so the score rewards low-risk conditions.
    Weighted last because risk modulates opportunity rather than
    defining it outright.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _minmax(series: pd.Series) -> pd.Series:
    """Normalise a series to [0, 1]. Constant columns become 0.5."""
    lo, hi = series.min(), series.max()
    if hi == lo:
        return pd.Series(0.5, index=series.index)
    return (series - lo) / (hi - lo)


def _bell_score(series: pd.Series) -> pd.Series:
    """Score values highest near the median, falling off at extremes.

    Uses a Gaussian-like transform centred at the median with σ set to
    half the IQR so extreme values score near 0.
    """
    centre = series.median()
    sigma = series.quantile(0.75) - series.quantile(0.25)
    if sigma == 0:
        sigma = series.std() + 1e-9
    return np.exp(-0.5 * ((series - centre) / sigma) ** 2)


def _market_score(df: pd.DataFrame) -> pd.Series:
    price_norm = _minmax(df["market_price"])
    # shift price_change_pct into [0,1]: clip extreme values first
    change_clipped = df["price_change_pct"].clip(-50, 50)
    change_norm = _minmax(change_clipped)
    vol_norm = _minmax(df["volatility"])

    return (
        0.50 * price_norm
        + 0.30 * change_norm
        - 0.20 * vol_norm
    ).clip(0, 1)


def _yield_score(df: pd.DataFrame) -> pd.Series:
    return _minmax(df["yield_proxy"])


def _climate_score(df: pd.DataFrame) -> pd.Series:
    rain_score = _bell_score(df["rainfall_mm"])
    temp_score = _bell_score(df["temp_avg"])
    hum_score = _minmax(df["humidity"])

    return (
        0.40 * rain_score
        + 0.40 * temp_score
        + 0.20 * hum_score
    ).clip(0, 1)


def _risk_mitigation_score(df: pd.DataFrame) -> pd.Series:
    # advisory_risk and pest_risk assumed numeric 0–10 or already normalised.
    adv_norm = _minmax(df["advisory_risk"])
    pest_norm = _minmax(df["pest_risk"])
    risk = 0.50 * adv_norm + 0.50 * pest_norm
    return (1 - risk).clip(0, 1)


def compute_opportunity_score(
    df: pd.DataFrame,
    weights: dict[str, float] | None = None,
) -> pd.DataFrame:
    """Add an `opportunity_score` column (0–100) to df and return it.

    Args:
        df: Raw dataset DataFrame. Must contain all feature columns.
        weights: Override default component weights (must sum to 1.0).

    Returns:
        df with new columns: opportunity_score, and sub-scores for
        interpretability during development.
    """
    if weights is None:
        from config import SCORE_WEIGHTS
        weights = SCORE_WEIGHTS

    assert abs(sum(weights.values()) - 1.0) < 1e-6, "Weights must sum to 1.0"

    df = df.copy()

    df["_yield_score"] = _yield_score(df)
    df["_market_score"] = _market_score(df)
    df["_climate_score"] = _climate_score(df)
    df["_risk_score"] = _risk_mitigation_score(df)

    df["opportunity_score"] = (
        weights["yield"] * df["_yield_score"]
        + weights["market"] * df["_market_score"]
        + weights["climate"] * df["_climate_score"]
        + weights["risk_mitigation"] * df["_risk_score"]
    ) * 100

    df["opportunity_score"] = df["opportunity_score"].clip(0, 100).round(4)

    return df
