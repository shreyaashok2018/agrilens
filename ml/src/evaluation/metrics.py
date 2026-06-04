"""Model evaluation: metrics, comparison, and feature importance plots."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import KFold, cross_val_score

from config import CV_FOLDS, RANDOM_STATE

logger = logging.getLogger(__name__)


def compute_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, float]:
    return {
        "rmse": float(np.sqrt(mean_squared_error(y_true, y_pred))),
        "mae": float(mean_absolute_error(y_true, y_pred)),
        "r2": float(r2_score(y_true, y_pred)),
    }


def evaluate_model(
    model,
    X_train: pd.DataFrame,
    X_test: pd.DataFrame,
    y_train: pd.Series,
    y_test: pd.Series,
) -> Dict[str, Dict[str, float]]:
    """Return train and test metrics plus cross-val RMSE for a fitted model."""
    train_metrics = compute_metrics(y_train.values, model.predict(X_train))
    test_metrics = compute_metrics(y_test.values, model.predict(X_test))

    kf = KFold(n_splits=CV_FOLDS, shuffle=True, random_state=RANDOM_STATE)
    cv_scores = cross_val_score(
        model.sklearn_model,
        X_train,
        y_train,
        cv=kf,
        scoring="neg_root_mean_squared_error",
        n_jobs=-1,
    )
    cv_rmse = float(-cv_scores.mean())

    result = {
        "train": train_metrics,
        "test": test_metrics,
        "cv_rmse": cv_rmse,
    }

    logger.info(
        "[%s] Test → RMSE=%.4f | MAE=%.4f | R²=%.4f | CV-RMSE=%.4f",
        model.name,
        test_metrics["rmse"],
        test_metrics["mae"],
        test_metrics["r2"],
        cv_rmse,
    )

    return result


def compare_models(
    results: Dict[str, Dict],
    save_path: Path | None = None,
) -> pd.DataFrame:
    """Build a side-by-side comparison DataFrame for all evaluated models."""
    rows = []
    for model_name, res in results.items():
        rows.append(
            {
                "model": model_name,
                "test_rmse": res["test"]["rmse"],
                "test_mae": res["test"]["mae"],
                "test_r2": res["test"]["r2"],
                "cv_rmse": res["cv_rmse"],
            }
        )
    df = pd.DataFrame(rows).sort_values("test_rmse")

    if save_path:
        df.to_csv(save_path, index=False)
        logger.info("Model comparison saved to %s", save_path)

    return df


def plot_feature_importances(
    importances: pd.DataFrame,
    model_name: str,
    top_n: int = 15,
    save_path: Path | None = None,
) -> None:
    fig, ax = plt.subplots(figsize=(8, 6))
    top = importances.head(top_n)
    ax.barh(top["feature"][::-1], top["importance"][::-1], color="#2e7d32")
    ax.set_xlabel("Importance")
    ax.set_title(f"Top {top_n} Feature Importances — {model_name}")
    plt.tight_layout()

    if save_path:
        fig.savefig(save_path, dpi=150)
        logger.info("Feature importance plot saved to %s", save_path)

    plt.close(fig)
