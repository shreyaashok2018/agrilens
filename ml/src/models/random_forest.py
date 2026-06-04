"""Random Forest baseline regressor."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor

from config import RF_PARAMS
from src.models.base import BaseModel


class RandomForestModel(BaseModel):

    name = "random_forest"

    def __init__(self, params: dict | None = None) -> None:
        self._params = params or RF_PARAMS
        self._model = RandomForestRegressor(**self._params)

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "RandomForestModel":
        self._model.fit(X, y)
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return self._model.predict(X)

    def feature_importances(self, feature_names: list[str]) -> pd.DataFrame:
        return (
            pd.DataFrame(
                {"feature": feature_names, "importance": self._model.feature_importances_}
            )
            .sort_values("importance", ascending=False)
            .reset_index(drop=True)
        )

    @property
    def sklearn_model(self) -> RandomForestRegressor:
        return self._model
