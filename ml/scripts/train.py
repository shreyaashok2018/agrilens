"""Training script — Phase 1 (Random Forest) + Phase 2 (XGBoost).

Usage:
    python scripts/train.py --data data/raw/agrilens_dataset.csv

The script:
  1. Loads and validates the dataset.
  2. Computes opportunity_score (composite target).
  3. Fits and evaluates a Random Forest baseline.
  4. Fits and evaluates an XGBoost model.
  5. Compares both models and saves artifacts.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

# Ensure project root is on sys.path when running as a script
sys.path.insert(0, str(Path(__file__).parent.parent))

import pandas as pd
from sklearn.model_selection import train_test_split

from config import (
    ARTIFACTS_DIR,
    MODEL_FILENAME,
    MODELS_DIR,
    PLOTS_DIR,
    PREPROCESSOR_FILENAME,
    RANDOM_STATE,
    TEST_SIZE,
    TARGET_COL,
)
from src.data.loader import load_dataset
from src.data.preprocessor import fit_preprocessor, save_preprocessor
from src.evaluation.metrics import (
    compare_models,
    evaluate_model,
    plot_feature_importances,
)
from src.features.engineer import compute_opportunity_score
from src.models.random_forest import RandomForestModel
from src.models.xgboost_model import XGBoostModel

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("train")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AgriLens model training")
    parser.add_argument(
        "--data",
        type=str,
        required=True,
        help="Path to the AgriLens CSV dataset",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default=str(MODELS_DIR),
        help="Directory to save model artifacts",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # ── Load ───────────────────────────────────────────────────────────────
    logger.info("Loading dataset from %s", args.data)
    df = load_dataset(args.data)
    logger.info("Dataset shape: %s", df.shape)

    # ── Generate target ────────────────────────────────────────────────────
    logger.info("Computing opportunity_score")
    df = compute_opportunity_score(df)
    logger.info(
        "opportunity_score stats → min=%.2f | max=%.2f | mean=%.2f",
        df[TARGET_COL].min(),
        df[TARGET_COL].max(),
        df[TARGET_COL].mean(),
    )

    # ── Preprocess ─────────────────────────────────────────────────────────
    logger.info("Fitting preprocessor")
    preprocessor, X = fit_preprocessor(df)
    y = df[TARGET_COL]
    save_preprocessor(preprocessor, str(output_dir / PREPROCESSOR_FILENAME))

    # ── Split ──────────────────────────────────────────────────────────────
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=TEST_SIZE, random_state=RANDOM_STATE
    )
    logger.info("Train: %d | Test: %d", len(X_train), len(X_test))

    all_results: dict = {}

    # ── Phase 1: Random Forest ─────────────────────────────────────────────
    logger.info("Phase 1 — Training Random Forest")
    rf = RandomForestModel()
    rf.fit(X_train, y_train)

    rf_results = evaluate_model(rf, X_train, X_test, y_train, y_test)
    all_results["random_forest"] = rf_results

    rf_importances = rf.feature_importances(list(X.columns))
    logger.info("Random Forest — top 5 features:\n%s", rf_importances.head(5).to_string(index=False))

    plot_feature_importances(
        rf_importances,
        model_name="Random Forest",
        save_path=PLOTS_DIR / "rf_feature_importances.png",
    )

    rf.save(output_dir / "random_forest_model.joblib")

    # ── Phase 2: XGBoost ──────────────────────────────────────────────────
    logger.info("Phase 2 — Training XGBoost")
    xgb = XGBoostModel()
    xgb.fit(X_train, y_train)

    xgb_results = evaluate_model(xgb, X_train, X_test, y_train, y_test)
    all_results["xgboost"] = xgb_results

    xgb_importances = xgb.feature_importances(list(X.columns))
    logger.info("XGBoost — top 5 features:\n%s", xgb_importances.head(5).to_string(index=False))

    plot_feature_importances(
        xgb_importances,
        model_name="XGBoost",
        save_path=PLOTS_DIR / "xgb_feature_importances.png",
    )

    xgb.save(output_dir / MODEL_FILENAME)

    # ── Compare ────────────────────────────────────────────────────────────
    comparison = compare_models(
        all_results,
        save_path=ARTIFACTS_DIR / "model_comparison.csv",
    )
    logger.info("Model comparison:\n%s", comparison.to_string(index=False))

    # ── Save results manifest ──────────────────────────────────────────────
    manifest = {
        "dataset_rows": len(df),
        "train_rows": len(X_train),
        "test_rows": len(X_test),
        "models": all_results,
    }
    manifest_path = ARTIFACTS_DIR / "training_results.json"
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)

    logger.info("Training complete. Artifacts saved to %s", output_dir)


if __name__ == "__main__":
    main()
