"""Trivial reference predictors used when evaluating a rule itself."""

from __future__ import annotations

import numpy as np
import pandas as pd


class MajorityBaseline:
    """Predicts the most frequent training label."""

    def fit(self, X: pd.DataFrame, y: pd.Series) -> None:
        self.label_ = pd.Series(y).value_counts().idxmax()

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return np.full(len(X), self.label_, dtype=object)
