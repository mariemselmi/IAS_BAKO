"""ML-A1 link-state classifier.

- Gateway offline and no acknowledgement stay rules (LinkRuleClassifier): a model would only
  relearn their definition.
- XGBoost decides between OK, termination and intermittent on the other windows.
- An Isolation Forest fitted on healthy (OK) windows flags link behaviour that matches none of
  the known classes ("novelty"), as an advisory.

Window findings: termination or intermittent with probability >= threshold become severity
"anomaly" only once they have held for `sustain_s` (30 s); before that they are advisories.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from xgboost import XGBClassifier

from ..features.can_windows import window_features
from .base import Finding
from .rules import MODEL_CLASSES, RULE_CLASSES, LinkRuleClassifier, _ctx, link_extra

FEATURES = ["capture_rate", "rate_pack", "rate_extremes", "rate_temps", "rate_cells", "repeat_ratio",
            "longest_silence_s", "types_present", "phase"]


@dataclass
class LinkStateModel:
    module: str = "ML-A1"
    version: str = "0.1.0"
    seed: int = 42
    threshold: float = 0.8
    sustain_s: float = 30.0
    features: list[str] = field(default_factory=lambda: list(FEATURES))
    rule: LinkRuleClassifier = field(default_factory=LinkRuleClassifier)

    def __post_init__(self):
        self.clf_: XGBClassifier | None = None
        self.novelty_: IsolationForest | None = None
        self.classes_: list[str] = []
        self.novelty_cut_: float = 0.0
        self.envelope_: dict = {}

    # ---- Detector interface -------------------------------------------------------------------
    def featurize(self, raw: pd.DataFrame) -> pd.DataFrame:
        return window_features(raw)

    def _X(self, X: pd.DataFrame) -> pd.DataFrame:
        out = X.reindex(columns=self.features).astype(float)
        return out

    def fit(self, X: pd.DataFrame, y: pd.Series | None = None) -> None:
        y = pd.Series(y).reset_index(drop=True)
        X = X.reset_index(drop=True)
        learn = y.isin(MODEL_CLASSES).to_numpy()
        self.classes_ = [c for c in MODEL_CLASSES if (y[learn] == c).any()]
        codes = y[learn].map({c: i for i, c in enumerate(self.classes_)}).to_numpy()
        self.clf_ = XGBClassifier(n_estimators=200, max_depth=3, learning_rate=0.1, subsample=0.9,
                                  random_state=self.seed, n_jobs=1, eval_metric="mlogloss")
        if len(self.classes_) == 1:  # XGBoost needs two classes; a constant model is the honest answer
            self.clf_ = None
        else:
            self.clf_.fit(self._X(X[learn]), codes)
        healthy = (y == "ok").to_numpy()
        if healthy.sum() >= 10:
            self.novelty_ = IsolationForest(n_estimators=200, random_state=self.seed, contamination="auto")
            self.novelty_.fit(self._X(X[healthy]).fillna(-1))
            # cut at the 1st percentile of healthy scores, so about 1 % of healthy windows are flagged
            self.novelty_cut_ = float(np.percentile(self.novelty_.score_samples(self._X(X[healthy]).fillna(-1)), 1))
            # envelope: healthy windows vary very little, so the forest alone can miss a value never
            # seen in training; anything outside the healthy range (plus a margin) is novel too
            H = self._X(X[healthy])
            lo, hi = H.min(), H.max()
            margin = 0.25 * (hi - lo) + 0.05
            self.envelope_ = {"lo": (lo - margin).to_dict(), "hi": (hi + margin).to_dict()}

    def predict_proba(self, X: pd.DataFrame) -> pd.DataFrame:
        """Probabilities of the model classes (rule classes not included)."""
        if self.clf_ is None:
            p = np.zeros((len(X), len(MODEL_CLASSES)))
            if self.classes_:
                p[:, MODEL_CLASSES.index(self.classes_[0])] = 1.0
            return pd.DataFrame(p, columns=list(MODEL_CLASSES), index=X.index)
        raw = self.clf_.predict_proba(self._X(X))
        out = pd.DataFrame(0.0, columns=list(MODEL_CLASSES), index=X.index)
        for i, c in enumerate(self.classes_):
            out[c] = raw[:, i]
        return out

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        rule = self.rule.predict(X)
        proba = self.predict_proba(X)
        model = proba.idxmax(axis=1).to_numpy(dtype=object)
        return np.where(np.isin(rule, RULE_CLASSES), rule, model)

    def novelty(self, X: pd.DataFrame) -> np.ndarray:
        if self.novelty_ is None:
            return np.zeros(len(X), dtype=bool)
        Z = self._X(X)
        forest = self.novelty_.score_samples(Z.fillna(-1)) < self.novelty_cut_
        lo, hi = pd.Series(self.envelope_["lo"]), pd.Series(self.envelope_["hi"])
        outside = ((Z < lo) | (Z > hi)).fillna(False).any(axis=1).to_numpy()
        return forest | outside

    def detect(self, X: pd.DataFrame, context: dict) -> list[Finding]:
        X = X.reset_index(drop=True)
        pred = self.predict(X)
        proba = self.predict_proba(X)
        novel = self.novelty(X)
        out: list[Finding] = []
        run_cls, run_start = None, None
        for i, row in X.iterrows():
            cls = pred[i]
            common = dict(module=self.module, session_id=int(_ctx(context, row, "session_id", 0)),
                          chassis_id=str(_ctx(context, row, "chassis_id", "")), window_start=row["window_start"],
                          window_end=row["window_end"], model_version=self.version,
                          data_source=_ctx(context, row, "data_source", "real"),
                          transport=_ctx(context, row, "transport", "none"))
            if cls in RULE_CLASSES:
                extra = {"rule": self.rule.explain_rule(row, cls), **link_extra(row)}
                out.append(Finding(kind=f"ml_can_link_{cls}", score=1.0, label=cls, severity="info",
                                   decided_by="rule", extra=extra, **common))
                run_cls = None
                continue
            p = float(proba.loc[i, cls])
            if cls != "ok" and p >= self.threshold:
                if run_cls != cls:
                    run_cls, run_start = cls, row["t_start"] if "t_start" in row else None
                held = (row["t_start"] - run_start) + 10.0 if run_start is not None else 0.0
                sev = "anomaly" if held >= self.sustain_s else "advisory"
                extra = {"held_s": held, "probabilities": proba.loc[i].round(4).to_dict(), **link_extra(row)}
                out.append(Finding(kind=f"ml_can_link_{cls}", score=p, label=cls, severity=sev, decided_by="model",
                                   extra=extra, **common))
            else:
                run_cls = None
                if cls == "ok" and novel[i]:
                    score = float(self.novelty_.score_samples(self._X(X.iloc[[i]]).fillna(-1))[0])
                    out.append(Finding(kind="ml_can_link_novelty", score=score, label="novelty", severity="advisory",
                                       decided_by="model", extra={"cut": self.novelty_cut_, **link_extra(row)},
                                       **common))
        return out

    def explain(self, X: pd.DataFrame, findings: list[Finding]) -> list[Finding]:
        from ..explain.shap_utils import explain_link_state
        return explain_link_state(self, X, findings)

    def save(self, path: str) -> None:
        joblib.dump(self, path)

    @classmethod
    def load(cls, path: str) -> LinkStateModel:
        return joblib.load(path)
