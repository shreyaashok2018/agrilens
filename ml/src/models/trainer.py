"""
Generic, config-driven crop model trainer.

Same CV methodology as train_v0.py / train_v1.py (5-fold KFold, shuffled,
random_state=42), but the model type + hyperparameters come from a model
config dict instead of being hardcoded, so one function can train Ridge,
Random Forest, or anything added later.
"""

from __future__ import annotations

from pathlib import Path

import joblib
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import ElasticNet, Lasso, LinearRegression, Ridge
from sklearn.model_selection import KFold, cross_validate
from sklearn.neighbors import KNeighborsRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVR

# Models that need feature scaling (linear/distance/kernel-based) get wrapped
# in a StandardScaler pipeline automatically. Tree-ensemble models (RF, GBM)
# are scale-invariant, so they're left bare.
_NEEDS_SCALING = {"ridge", "lasso", "elasticnet", "linear", "svr", "knn"}

# Conservative fallback hyperparameters for the high-capacity model types
# (random_forest, gradient_boosting, svr). With ~28 rows (or ~15 once market
# features are merged), sklearn's own defaults are too unconstrained --
# RandomForestRegressor() with no max_depth grows trees until every leaf is
# pure (memorization), and SVR's rbf kernel has enough flexibility to thread
# through noise on this few points. These are only used for keys you DON'T
# already set in config.json -- explicitly setting a key in your config
# always overrides the value here, including if you want to deliberately
# loosen these to see overfitting happen on purpose.
_CONSERVATIVE_DEFAULTS = {
    "random_forest": {
        "n_estimators": 200, "max_depth": 4,
        "min_samples_leaf": 3, "max_features": "sqrt", "random_state": 42,
    },
    "gradient_boosting": {
        "n_estimators": 100, "max_depth": 3,
        "learning_rate": 0.05, "subsample": 0.8, "random_state": 42,
    },
    "svr": {
        # linear kernel by default -- rbf's extra flexibility is the main
        # overfitting risk at this sample size; set "kernel": "rbf" in
        # config.json explicitly if you want to test that flexibility anyway.
        "kernel": "linear", "C": 0.5, "epsilon": 0.1,
    },
}


def _params(model_cfg: dict) -> dict:
    """Every model_cfg key except 'type' is passed straight through as a
    constructor kwarg, layered on top of _CONSERVATIVE_DEFAULTS (config
    always wins over the default)."""
    defaults = _CONSERVATIVE_DEFAULTS.get(model_cfg["type"], {})
    overrides = {k: v for k, v in model_cfg.items() if k not in ("type", "model_config_name")}
    return {**defaults, **overrides}


def build_model(model_cfg: dict):
    mtype = model_cfg["type"]
    p = _params(model_cfg)

    if mtype == "linear":
        estimator = LinearRegression()
    elif mtype == "ridge":
        estimator = Ridge(alpha=p.get("alpha", 1.0))
    elif mtype == "lasso":
        estimator = Lasso(alpha=p.get("alpha", 1.0), max_iter=10000)
    elif mtype == "elasticnet":
        estimator = ElasticNet(
            alpha=p.get("alpha", 1.0),
            l1_ratio=p.get("l1_ratio", 0.5),
            max_iter=10000,
        )
    elif mtype == "svr":
        estimator = SVR(kernel=p["kernel"], C=p["C"], epsilon=p["epsilon"])
    elif mtype == "knn":
        estimator = KNeighborsRegressor(n_neighbors=p.get("n_neighbors", 5))
    elif mtype == "random_forest":
        return RandomForestRegressor(**p)  # no scaling needed, return directly
    elif mtype == "gradient_boosting":
        return GradientBoostingRegressor(**p)  # no scaling needed, return directly
    else:
        raise ValueError(f"Unknown model type in config: {mtype!r}")

    if mtype in _NEEDS_SCALING:
        return Pipeline([("scaler", StandardScaler()), (mtype, estimator)])
    return estimator


def train_crop(
    df: pd.DataFrame,
    crop: str,
    feature_cols: list[str],
    target_template: str,
    model_cfg: dict,
    models_dir: Path,
    run_id: str,
) -> dict:
    target_col = target_template.format(crop=crop)
    if target_col not in df.columns:
        return {}

    sub = df[feature_cols + [target_col]].dropna()
    if len(sub) < 10:
        return {
            "crop": crop, "n_rows": len(sub), "skipped": True,
            "skip_reason": f"only {len(sub)} complete rows (need >= 10)",
        }

    X, y = sub[feature_cols], sub[target_col]

    model = build_model(model_cfg)
    kf = KFold(n_splits=5, shuffle=True, random_state=42)
    cv = cross_validate(
        model, X, y, cv=kf,
        scoring=["neg_root_mean_squared_error", "neg_mean_absolute_error", "r2"],
    )
    rmse   = -cv["test_neg_root_mean_squared_error"].mean()
    mae    = -cv["test_neg_mean_absolute_error"].mean()
    r2     =  cv["test_r2"].mean()
    r2_std =  cv["test_r2"].std()

    model.fit(X, y)

    models_dir.mkdir(parents=True, exist_ok=True)
    model_filename = f"{crop}_{model_cfg['type']}_{run_id}.joblib"
    model_path = models_dir / model_filename
    joblib.dump({
        "model": model, "feature_names": feature_cols, "crop": crop,
        "target": target_col, "model_type": model_cfg["type"],
        "model_config": model_cfg, "run_id": run_id,
        "label_mean": round(float(y.mean()), 2),
    }, model_path)

    return {
        "crop":             crop,
        "target_col":       target_col,
        "n_rows":           len(X),
        "n_features":       len(feature_cols),
        "feature_cols":     feature_cols,
        # Unit-agnostic key names (kg/ha for yield, ppt for area_share — see
        # label_unit in the config / results_log.csv row for which it is).
        "cv_rmse":          round(rmse, 1),
        "cv_mae":           round(mae, 1),
        "cv_r2":            round(r2, 3),
        "cv_r2_std":        round(float(r2_std), 3),
        "label_mean":       round(float(y.mean()), 1),
        "label_std":        round(float(y.std()), 1),
        "model_file":       model_filename,
    }
