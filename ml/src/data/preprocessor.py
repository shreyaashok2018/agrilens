"""Feature preprocessing: imputation, encoding, and scaling."""

from __future__ import annotations

import logging
from typing import Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import LabelEncoder, MinMaxScaler, OrdinalEncoder

logger = logging.getLogger(__name__)

NUMERIC_FEATURES = [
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
    "week",
    "year",
]

# soil_type is ordinal (higher index → generally higher fertility baseline)
# crop is nominal — encoded ordinal by alphabetical fit; the model learns
# crop-specific effects from the data, not from the encoding order.
CATEGORICAL_FEATURES = ["soil_type", "crop"]

SOIL_CATEGORIES = [
    ["sandy", "loamy_sand", "sandy_loam", "loam", "clay_loam", "silty_clay", "clay", "other"]
]


def build_preprocessor() -> ColumnTransformer:
    """Return an unfitted sklearn ColumnTransformer for the raw feature set."""
    numeric_pipeline = Pipeline(
        steps=[
            ("impute", SimpleImputer(strategy="median")),
            ("scale", MinMaxScaler()),
        ]
    )

    soil_pipeline = Pipeline(
        steps=[
            ("impute", SimpleImputer(strategy="most_frequent")),
            (
                "encode",
                OrdinalEncoder(
                    categories=SOIL_CATEGORIES,
                    handle_unknown="use_encoded_value",
                    unknown_value=-1,
                ),
            ),
        ]
    )

    # crop: unknown crops at inference get -1; tree models handle this gracefully
    crop_pipeline = Pipeline(
        steps=[
            ("impute", SimpleImputer(strategy="most_frequent")),
            (
                "encode",
                OrdinalEncoder(
                    handle_unknown="use_encoded_value",
                    unknown_value=-1,
                ),
            ),
        ]
    )

    return ColumnTransformer(
        transformers=[
            ("num", numeric_pipeline, NUMERIC_FEATURES),
            ("soil", soil_pipeline, ["soil_type"]),
            ("crop", crop_pipeline, ["crop"]),
        ],
        remainder="drop",
        verbose_feature_names_out=False,
    )


def get_feature_names() -> list[str]:
    """Return feature names in the order the ColumnTransformer outputs them."""
    return NUMERIC_FEATURES + ["soil_type", "crop"]


def fit_preprocessor(
    df: pd.DataFrame,
) -> Tuple[ColumnTransformer, pd.DataFrame]:
    """Fit preprocessor on df and return (fitted_preprocessor, transformed_df)."""
    preprocessor = build_preprocessor()
    X = preprocessor.fit_transform(df)
    feature_names = get_feature_names()
    X_df = pd.DataFrame(X, columns=feature_names, index=df.index)
    logger.info("Preprocessor fitted. Output shape: %s", X_df.shape)
    return preprocessor, X_df


def transform(preprocessor: ColumnTransformer, df: pd.DataFrame) -> pd.DataFrame:
    """Apply a fitted preprocessor to df."""
    X = preprocessor.transform(df)
    feature_names = get_feature_names()
    return pd.DataFrame(X, columns=feature_names, index=df.index)


def save_preprocessor(preprocessor: ColumnTransformer, path: str) -> None:
    joblib.dump(preprocessor, path)
    logger.info("Preprocessor saved to %s", path)


def load_preprocessor(path: str) -> ColumnTransformer:
    preprocessor = joblib.load(path)
    logger.info("Preprocessor loaded from %s", path)
    return preprocessor
