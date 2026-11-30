"""ML-B1 cell outliers: an Isolation Forest over the per-cell snapshot points, aimed at slow
drifts that the slope feature shows before the robust z-score crosses 3.

The forest is fitted on untouched real points. Its alarm cut is set so that at most
`fp_rate` (1 %) of those points are flagged. Severity follows the same rule as the
baseline: "anomaly" once the same cell is flagged in 3 consecutive snapshots.
"""

from __future__ import annotations

from dataclasses import dataclass

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from .base import Finding
from .rules import _ctx

FEATURES = ["dev_mv", "robust_z", "change_mv", "drift_slope_mv_s"]


@dataclass
class CellOutlierModel:
    module: str = "ML-B1"
    version: str = "0.1.0"
    seed: int = 42
    fp_rate: float = 0.01
    consecutive: int = 3

    def __post_init__(self):
        self.forest_: IsolationForest | None = None
        self.cut_: float = 0.0

    def featurize(self, raw: pd.DataFrame) -> pd.DataFrame:
        from ..features.battery import cell_points
        return cell_points(raw)

    def _X(self, X: pd.DataFrame) -> np.ndarray:
        return X[FEATURES].astype(float).fillna(0.0).to_numpy()

    def fit(self, X: pd.DataFrame, y: pd.Series | None = None) -> None:
        self.forest_ = IsolationForest(n_estimators=300, random_state=self.seed, contamination="auto")
        Z = self._X(X)
        self.forest_.fit(Z)
        # cut such that at most floor(fp_rate x n) training points score above it
        s = np.sort(self.score(X))[::-1]
        self.cut_ = float(s[min(int(np.floor(self.fp_rate * len(s))), len(s) - 1)])

    def score(self, X: pd.DataFrame) -> np.ndarray:
        """Anomaly score: higher is more unusual."""
        return -self.forest_.score_samples(self._X(X))

    def flags(self, X: pd.DataFrame) -> np.ndarray:
        return self.score(X) > self.cut_

    def detect(self, X: pd.DataFrame, context: dict) -> list[Finding]:
        X = X.sort_values(["cell", "snapshot"]).reset_index(drop=True)
        flagged, scores = self.flags(X), self.score(X)
        out, run, last = [], 0, (None, None)
        for i, row in X.iterrows():
            follows = last == (row["cell"], row["snapshot"] - 1)
            run = (run + 1 if follows else 1) if flagged[i] else 0
            last = (row["cell"], row["snapshot"])
            if not flagged[i]:
                continue
            out.append(Finding(
                module=self.module, kind="ml_battery_cell_outlier",
                session_id=int(_ctx(context, row, "session_id", 0)),
                chassis_id=str(_ctx(context, row, "chassis_id", "")),
                window_start=row["time"], window_end=row["time"], score=float(scores[i]), label=str(int(row["cell"])),
                severity="anomaly" if run >= self.consecutive else "advisory", decided_by="model",
                model_version=self.version, data_source=_ctx(context, row, "data_source", "real"),
                transport=_ctx(context, row, "transport", "none"),
                extra={"consecutive": run, "cut": self.cut_, "dev_mv": float(row["dev_mv"]),
                       "robust_z": float(row["robust_z"]),
                       "drift_slope_mv_s": None if pd.isna(slope := row["drift_slope_mv_s"]) else float(slope)}))
        return out

    def explain(self, X: pd.DataFrame, findings: list[Finding]) -> list[Finding]:
        from ..explain.shap_utils import explain_cell_outliers
        return explain_cell_outliers(self, X, findings)

    def save(self, path: str) -> None:
        joblib.dump(self, path)

    @classmethod
    def load(cls, path: str) -> CellOutlierModel:
        return joblib.load(path)
