"""ML-C2 rework risk: for every operation not yet done, the probability of a NOT OK
confirmation, from trace-prefix features plus the operation's own history (its NOT OK rate
in the training builds). XGBoost classifier. Shown today on the synthetic fleet only,
marked "simulated"; an advisory, never a fault."""

from __future__ import annotations

import numpy as np
import pandas as pd
from xgboost import XGBClassifier

from ..features.traces import RISK_FEATURES


class ReworkRiskModel:
    module = "ML-C2"
    version = "0.1.0"

    def __init__(self, seed: int = 42):
        self.seed = seed
        self.base_: dict[str, float] = {}

    def _X(self, rows: pd.DataFrame) -> pd.DataFrame:
        X = rows.assign(op_base_rate=rows["operation"].map(self.base_).fillna(self.overall_))
        return X[RISK_FEATURES].astype(float)

    def fit(self, rows: pd.DataFrame) -> None:
        self.base_ = rows.groupby("operation")["not_ok"].mean().to_dict()
        self.overall_ = float(rows["not_ok"].mean())
        self.clf_ = XGBClassifier(n_estimators=300, max_depth=3, learning_rate=0.05, random_state=self.seed, n_jobs=1,
                                  eval_metric="logloss")
        self.clf_.fit(self._X(rows), rows["not_ok"])

    def predict_proba(self, rows: pd.DataFrame) -> np.ndarray:
        return self.clf_.predict_proba(self._X(rows))[:, 1]
