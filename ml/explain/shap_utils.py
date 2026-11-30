"""TreeSHAP explanations for the tree models, written into Finding.shap_top as
(feature, value, shap) for the top-k features by absolute SHAP value.

- XGBoost (ML-A1 classifier): SHAP of the predicted class.
- Isolation Forest (ML-A1 novelty, ML-B1): SHAP on the forest's path lengths. The sign is
  flipped so a positive value pushes the point toward "unusual".

SHAP explains the model, not the vehicle.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..models.base import Finding


def top_k(names: list[str], values: np.ndarray, shap_row: np.ndarray, k: int = 3) -> list[tuple[str, float, float]]:
    order = np.argsort(-np.abs(shap_row))[:k]
    return [(names[i], round(float(values[i]), 4), round(float(shap_row[i]), 4)) for i in order]


def _tree_explainer(model):
    import shap

    return shap.TreeExplainer(model)


def xgb_shap(clf, X: pd.DataFrame, class_index: np.ndarray) -> np.ndarray:
    """SHAP rows (n, features) for the given class of each row."""
    v = np.asarray(_tree_explainer(clf).shap_values(X))
    if v.ndim == 3:                       # (n, features, classes)
        return v[np.arange(len(X)), :, class_index]
    return v                              # binary: one output


def forest_shap(forest, X: np.ndarray | pd.DataFrame) -> np.ndarray:
    """SHAP rows on path length, sign flipped: positive = pushes toward an outlier."""
    return -np.asarray(_tree_explainer(forest).shap_values(X))


def explain_link_state(model, X: pd.DataFrame, findings: list[Finding], k: int = 3) -> list[Finding]:
    """Fill shap_top for ML-A1 model findings (classifier classes and novelty)."""
    X = X.reset_index(drop=True)
    by_start = {ws: i for i, ws in enumerate(X["window_start"])}
    Z = model._X(X)
    for f in findings:
        if f.decided_by != "model" or f.window_start not in by_start:
            continue
        i = by_start[f.window_start]
        if f.kind == "ml_can_link_novelty" and model.novelty_ is not None:
            row = forest_shap(model.novelty_, Z.iloc[[i]].fillna(-1))[0]
        elif model.clf_ is not None and f.label in model.classes_:
            row = xgb_shap(model.clf_, Z.iloc[[i]], np.array([model.classes_.index(f.label)]))[0]
        else:
            continue
        f.shap_top = top_k(model.features, Z.iloc[i].to_numpy(dtype=float), row, k)
    return findings


def explain_cell_outliers(model, X: pd.DataFrame, findings: list[Finding], k: int = 3) -> list[Finding]:
    """Fill shap_top for ML-B1 forest findings."""
    from ..models.cell_outliers import FEATURES

    X = X.reset_index(drop=True)
    key = {(t, str(int(c))): i for i, (t, c) in enumerate(zip(X["time"], X["cell"], strict=True))}
    Z = model._X(X)
    for f in findings:
        i = key.get((f.window_start, f.label))
        if f.decided_by != "model" or i is None:
            continue
        row = forest_shap(model.forest_, Z[[i]])[0]
        f.shap_top = top_k(FEATURES, Z[i], row, k)
    return findings
