"""Abstract base for all AgriLens regressors."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd


class BaseModel(ABC):
    """Common interface for all models in the pipeline."""

    name: str = "base"

    @abstractmethod
    def fit(self, X: pd.DataFrame, y: pd.Series) -> "BaseModel":
        ...

    @abstractmethod
    def predict(self, X: pd.DataFrame) -> np.ndarray:
        ...

    @abstractmethod
    def feature_importances(self, feature_names: list[str]) -> pd.DataFrame:
        """Return a DataFrame with columns ['feature', 'importance'] sorted descending."""
        ...

    def save(self, path: str | Path) -> None:
        joblib.dump(self, path)

    @classmethod
    def load(cls, path: str | Path) -> "BaseModel":
        return joblib.load(path)
