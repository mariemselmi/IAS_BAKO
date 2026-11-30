"""Rule baselines. Every model must beat its rule here before it replaces it.

- LinkRuleClassifier (baseline for ML-A1): gateway offline and no acknowledgement are fixed
  rules (definitions); OK / termination / intermittent come from two thresholds, on capture
  rate and on the longest silence, fitted on the training sessions.
- RobustZCellRule (baseline for ML-B1): a cell whose robust z-score is above 3.
- remaining_target_time (baseline for ML-C1): the sum of the target times of the route
  operations not yet finished.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import f1_score

from ..features.can_windows import window_features
from .base import Finding

RULE_CLASSES = ("offline", "no_ack")                 # decided by rule, always
MODEL_CLASSES = ("ok", "termination", "intermittent")  # where a model may replace the rule
LINK_CLASSES = RULE_CLASSES + MODEL_CLASSES


def link_extra(row) -> dict:
    """The window values every link finding carries, so its sentence can quote them."""
    return {k: float(row[k]) for k in ("capture_rate", "longest_silence_s", "repeat_ratio", "rate_cells")}


def _ctx(context: dict, row: pd.Series | dict, key: str, default=None):
    v = context.get(key)
    if v is None:
        v = row.get(key, default) if hasattr(row, "get") else default
    return default if v is None or (isinstance(v, float) and np.isnan(v)) else v


@dataclass
class LinkRuleClassifier:
    """Window-level link state by rules. Thresholds are fitted on training windows (fit)."""

    module: str = "ML-A1"
    version: str = "rule-1"
    capture_min: float = 0.95        # below: degraded (the team's complete-record threshold)
    silence_burst_s: float = 2.0     # degraded and a silence this long: intermittent, else termination
    offline_silence_s: float = 10.0  # whole window silent: gateway offline (the team's 10 s rule)
    no_ack_repeat: float = 0.5       # one frame repeated ...
    no_ack_cells_max: float = 0.25   # ... and the cell frames (nearly) absent
    sustain_s: float = 30.0          # a degraded class must hold this long to become an anomaly
    fitted_on: dict = field(default_factory=dict)

    # ---- Detector interface -------------------------------------------------------------------
    def featurize(self, raw: pd.DataFrame) -> pd.DataFrame:
        return window_features(raw)

    def fit(self, X: pd.DataFrame, y: pd.Series | None = None) -> None:
        """Grid search of the two thresholds for the best macro F1 over the model classes."""
        if y is None:
            return
        y = pd.Series(y).reset_index(drop=True)
        X = X.reset_index(drop=True)
        mask = y.isin(MODEL_CLASSES).to_numpy()
        if not mask.any():
            return
        best = (-1.0, self.capture_min, self.silence_burst_s)
        for cap, sil in product(np.round(np.arange(0.80, 1.001, 0.01), 2), (1.0, 2.0, 3.0, 4.0, 5.0)):
            pred = self._predict(X[mask], cap, sil)
            score = f1_score(y[mask], pred, labels=list(MODEL_CLASSES), average="macro", zero_division=0)
            if score > best[0] + 1e-12:
                best = (score, float(cap), float(sil))
        _, self.capture_min, self.silence_burst_s = best
        self.fitted_on = {"windows": int(mask.sum()), "train_macro_f1": round(best[0], 4)}

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return self._predict(X, self.capture_min, self.silence_burst_s)

    def _predict(self, X: pd.DataFrame, cap: float, sil: float) -> np.ndarray:
        silence = X["longest_silence_s"].to_numpy()
        rep = X["repeat_ratio"].to_numpy()
        cells = X["rate_cells"].to_numpy()
        rate = X["capture_rate"].to_numpy()
        out = np.full(len(X), "ok", dtype=object)
        degraded = rate < cap
        out[degraded & (silence >= sil)] = "intermittent"
        out[degraded & (silence < sil)] = "termination"
        out[(rep >= self.no_ack_repeat) & (cells <= self.no_ack_cells_max)] = "no_ack"
        out[(rate == 0) | (silence >= self.offline_silence_s)] = "offline"
        return out

    def detect(self, X: pd.DataFrame, context: dict) -> list[Finding]:
        """One finding per window that is not OK. Termination and intermittent become severity
        "anomaly" only once the same class has held for `sustain_s` (as for the model); before
        that they are advisories. Offline and no-ack are already covered by the team's rules:
        severity "info", shown, never posted."""
        pred = self.predict(X)
        out = []
        run_cls, run_start = None, None
        for (_, row), cls in zip(X.iterrows(), pred, strict=True):
            if cls == "ok" or cls in RULE_CLASSES:
                run_cls = None
            if cls == "ok":
                continue
            held = 0.0
            if cls in RULE_CLASSES:
                severity = "info"
            else:
                if run_cls != cls:
                    run_cls, run_start = cls, row.get("t_start")
                held = float(row["t_start"] - run_start) + 10.0 if run_start is not None else 0.0
                severity = "anomaly" if held >= self.sustain_s else "advisory"
            out.append(Finding(
                module=self.module, kind=f"ml_can_link_{cls}",
                session_id=int(_ctx(context, row, "session_id", 0)),
                chassis_id=str(_ctx(context, row, "chassis_id", "")),
                window_start=row["window_start"], window_end=row["window_end"],
                score=1.0, label=cls, severity=severity,
                decided_by="rule", model_version=self.version,
                data_source=_ctx(context, row, "data_source", "real"),
                transport=_ctx(context, row, "transport", "none"),
                extra={"rule": self.explain_rule(row, cls), "held_s": held, **link_extra(row)}))
        return out

    def explain(self, X: pd.DataFrame, findings: list[Finding]) -> list[Finding]:
        return findings  # the rule text in extra["rule"] is the explanation

    def explain_rule(self, row, cls: str) -> str:
        if cls == "offline":
            return f"no frame for {row['longest_silence_s']:.0f} s (>= {self.offline_silence_s:.0f} s)"
        if cls == "no_ack":
            return (f"repeat ratio {row['repeat_ratio']:.2f} >= {self.no_ack_repeat} and cell frames at "
                    f"{row['rate_cells']:.0%}")
        if cls == "intermittent":
            return (f"capture {row['capture_rate']:.1%} < {self.capture_min:.0%} with a "
                    f"{row['longest_silence_s']:.0f} s silence (>= {self.silence_burst_s:.0f} s)")
        return (f"capture {row['capture_rate']:.1%} < {self.capture_min:.0%} without a silence of "
                f"{self.silence_burst_s:.0f} s or more")

    def save(self, path: str) -> None:
        Path(path).write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str) -> LinkRuleClassifier:
        return cls(**json.loads(Path(path).read_text(encoding="utf-8")))


@dataclass
class RobustZCellRule:
    """A cell is an outlier when |robust z| > threshold. Severity 'anomaly' only once the same
    cell is flagged in `consecutive` snapshots in a row; single flags are advisories."""

    module: str = "ML-B1"
    version: str = "rule-1"
    threshold: float = 3.0
    consecutive: int = 3

    def featurize(self, raw: pd.DataFrame) -> pd.DataFrame:
        from ..features.battery import cell_points
        return cell_points(raw)

    def fit(self, X: pd.DataFrame, y: pd.Series | None = None) -> None:
        return None  # nothing to fit

    def flags(self, X: pd.DataFrame) -> np.ndarray:
        return (X["robust_z"].abs() > self.threshold).to_numpy()

    def detect(self, X: pd.DataFrame, context: dict) -> list[Finding]:
        X = X.sort_values(["cell", "snapshot"]).reset_index(drop=True)
        flagged = self.flags(X)
        out = []
        run, last = 0, (None, None)  # run = flagged snapshots in a row for this cell, ending here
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
                window_start=row["time"], window_end=row["time"],
                score=float(row["robust_z"]), label=str(int(row["cell"])),
                severity="anomaly" if run >= self.consecutive else "advisory",
                decided_by="rule", model_version=self.version,
                data_source=_ctx(context, row, "data_source", "real"),
                transport=_ctx(context, row, "transport", "none"),
                extra={"dev_mv": float(row["dev_mv"]), "robust_z": float(row["robust_z"]), "consecutive": run,
                       "threshold": self.threshold}))
        return out

    def explain(self, X: pd.DataFrame, findings: list[Finding]) -> list[Finding]:
        return findings  # the z-score itself is the explanation

    def save(self, path: str) -> None:
        Path(path).write_text(json.dumps(asdict(self)), encoding="utf-8")

    @classmethod
    def load(cls, path: str) -> RobustZCellRule:
        return cls(**json.loads(Path(path).read_text(encoding="utf-8")))


# ---- ML-C1 baseline --------------------------------------------------------------------------

def route_operations(reference: dict, model: str) -> list[dict]:
    return [{**op, "phase": ph["phase"]} for ph in reference["models"][model]["phases"] for op in ph["operations"]]


def finished_operations(events: list[dict]) -> set[str]:
    return {e["operation"] for e in events if e.get("type") in ("operation_end", "confirmation") and e.get("operation")}


def remaining_target_time(reference: dict, model: str, events: list[dict]) -> dict:
    """Sum of target minutes of route operations with no operation_end or confirmation yet."""
    done = finished_operations(events)
    remaining = [op for op in route_operations(reference, model) if op["code"] not in done]
    return {"remaining_min": float(sum(op["target_min"] for op in remaining)),
            "remaining_ops": [op["code"] for op in remaining], "done_ops": sorted(done)}


def remaining_time_finding(reference: dict, session: dict, events: list[dict], now: str,
                           data_source: str = "real") -> Finding:
    r = remaining_target_time(reference, session["model"], events)
    return Finding(module="ML-C1", kind="ml_remaining_time", session_id=int(session["session_id"]),
                   chassis_id=session["chassis_id"], window_start=session["opened_at"], window_end=now,
                   score=r["remaining_min"], label=None, severity="info", decided_by="rule",
                   model_version="rule-1", data_source=data_source, transport="none",
                   extra={"unit": "min", "remaining_ops": r["remaining_ops"], "method": "sum of target times"})
