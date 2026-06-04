"""Central configuration for AgriLens ML pipeline."""

from pathlib import Path

ROOT_DIR = Path(__file__).parent

# ── Paths ──────────────────────────────────────────────────────────────────
DATA_DIR = ROOT_DIR / "data" / "raw"
ARTIFACTS_DIR = ROOT_DIR / "artifacts"
MODELS_DIR = ARTIFACTS_DIR / "models"
PLOTS_DIR = ARTIFACTS_DIR / "plots"

MODELS_DIR.mkdir(parents=True, exist_ok=True)
PLOTS_DIR.mkdir(parents=True, exist_ok=True)

# ── Dataset schema ─────────────────────────────────────────────────────────
FEATURE_COLS = [
    "rainfall_mm",
    "temp_avg",
    "humidity",
    "market_price",
    "price_change_pct",
    "volatility",
    "pH",
    "advisory_risk",
    "pest_risk",
    "yield_proxy",
    "soil_type",
    "crop",
    "week",
    "year",
]

CATEGORICAL_COLS = ["soil_type", "crop"]
TARGET_COL = "opportunity_score"
ID_COLS = ["district", "crop", "week", "year"]

# ── Opportunity score weights (must sum to 1.0) ────────────────────────────
# Justify: yield_proxy is the strongest agronomic signal; market conditions
# drive farmer income; climate affects crop viability; risk factors are
# weighted last because they modulate, not determine, opportunity.
SCORE_WEIGHTS = {
    "yield": 0.35,
    "market": 0.30,
    "climate": 0.20,
    "risk_mitigation": 0.15,
}

# ── Risk thresholds ────────────────────────────────────────────────────────
RISK_THRESHOLDS = {
    "low": 80,      # score >= 80
    "medium": 50,   # score >= 50
    # below 50 → high risk
}

# ── Model hyperparameters ──────────────────────────────────────────────────
RF_PARAMS = {
    "n_estimators": 300,
    "max_depth": 10,
    "min_samples_leaf": 4,
    "max_features": "sqrt",
    "random_state": 42,
    "n_jobs": -1,
}

XGB_PARAMS = {
    "n_estimators": 500,
    "max_depth": 6,
    "learning_rate": 0.05,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "reg_alpha": 0.1,
    "reg_lambda": 1.0,
    "random_state": 42,
    "n_jobs": -1,
    "tree_method": "hist",
}

CV_FOLDS = 5
TEST_SIZE = 0.2
RANDOM_STATE = 42

# ── Inference ──────────────────────────────────────────────────────────────
# All crops the model can rank; extend as dataset grows
KNOWN_CROPS = [
    "rice",
    "wheat",
    "maize",
    "sugarcane",
    "cotton",
    "soybean",
    "groundnut",
    "sunflower",
    "jowar",
    "bajra",
]

MODEL_FILENAME = "xgboost_model.joblib"
PREPROCESSOR_FILENAME = "preprocessor.joblib"
