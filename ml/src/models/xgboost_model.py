"""XGBoost regressor — primary production model."""

from __future__ import annotations

import numpy as np
import pandas as pd
from xgboost import XGBRegressor

from config import XGB_PARAMS
from src.models.base import BaseModel


class XGBoostModel(BaseModel):

    name = "xgboost"

    def __init__(self, params: dict | None = None) -> None:
        self._params = params or XGB_PARAMS
        self._model = XGBRegressor(**self._params)

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "XGBoostModel":
        self._model.fit(
            X,
            y,
            eval_set=[(X, y)],
            verbose=False,
        )
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return self._model.predict(X)

    def feature_importances(self, feature_names: list[str]) -> pd.DataFrame:
        scores = self._model.feature_importances_
        return (
            pd.DataFrame({"feature": feature_names, "importance": scores})
            .sort_values("importance", ascending=False)
            .reset_index(drop=True)
        )

    @property
    def sklearn_model(self) -> XGBRegressor:
        return self._model
