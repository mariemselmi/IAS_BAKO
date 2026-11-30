"""ML-A2 change points on the 2 s window series.

- Online: a one-sided CUSUM on capture rate (a drop) and on repeat ratio (a rise).
    S_t = max(0, S_{t-1} + (target - x_t) - k)   for capture rate
  An alarm when S_t > h. The change time is the last time S was 0 before the alarm.
  k is the slack (losses smaller than k are healthy), h the alarm level, both in capture-rate units.
- Offline: ruptures PELT with an RBF cost segments a finished session.

Each change point is reported with the operation in progress at that time. This is
co-occurrence, not cause.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .base import Finding
from .rules import _ctx


@dataclass
class Cusum:
    target: float = 1.0
    k: float = 0.025
    h: float = 0.10
    direction: str = "down"   # "down": alarm when x falls below target - k; "up": rises above target + k
    rearm_steps: int = 3      # after an alarm, steps back within k of target before a new alarm

    def run(self, x: np.ndarray) -> list[tuple[int, int]]:
        """(change index, alarm index) pairs. One alarm per disturbance: after an alarm the detector
        is latched until the signal is back within k of the target for `rearm_steps` steps."""
        s, start, out = 0.0, 0, []
        latched, healthy_run = False, 0
        for i, v in enumerate(np.asarray(x, dtype=float)):
            if np.isnan(v):
                continue
            inc = (self.target - v) if self.direction == "down" else (v - self.target)
            if latched:
                healthy_run = healthy_run + 1 if inc <= self.k else 0
                if healthy_run >= self.rearm_steps:
                    latched, s, start = False, 0.0, i + 1
                continue
            s = max(0.0, s + inc - self.k)
            if s == 0.0:
                start = i + 1
            elif s > self.h:
                out.append((min(start, i), i))
                latched, healthy_run = True, 0
        return out


def operation_at(events: pd.DataFrame | None, t: float) -> str | None:
    """The operation started and not yet ended at time t (unix seconds), or None."""
    if events is None or not len(events):
        return None
    ev = events[events["t"] <= t]
    open_ops: dict[str, float] = {}
    for _, e in ev.iterrows():
        if e["type"] == "operation_start":
            open_ops[e["operation"]] = e["t"]
        elif e["type"] in ("operation_end", "confirmation") and e["operation"] in open_ops:
            open_ops.pop(e["operation"])
    return max(open_ops, key=open_ops.get) if open_ops else None


@dataclass
class ChangePointDetector:
    module: str = "ML-A2"
    version: str = "0.1.0"
    capture: Cusum = None
    repeats: Cusum = None
    pelt_penalty: float = 5.0

    def __post_init__(self):
        self.capture = self.capture or Cusum(target=1.0, k=0.025, h=0.10, direction="down")
        self.repeats = self.repeats or Cusum(target=0.0, k=0.05, h=0.20, direction="up")

    def featurize(self, raw: pd.DataFrame) -> pd.DataFrame:
        from ..features.can_windows import window_features
        return window_features(raw)

    def fit(self, X: pd.DataFrame, y: pd.Series | None = None) -> None:
        return None  # thresholds are set from config, not learned

    def online(self, X: pd.DataFrame) -> list[dict]:
        """Alarms over a window series (one session, sorted by time)."""
        X = X.reset_index(drop=True)
        out = []
        for signal, c in (("capture_rate", self.capture), ("repeat_ratio", self.repeats)):
            for ci, ai in c.run(X[signal].to_numpy()):
                before = X[signal].iloc[max(0, ci - 5):ci]
                out.append({"signal": signal, "change_idx": ci, "alarm_idx": ai,
                            "change_t": float(X["t_start"].iloc[ci]), "alarm_t": float(X["t_start"].iloc[ai]) + 10.0,
                            "change_time": X["window_start"].iloc[ci], "alarm_time": X["window_end"].iloc[ai],
                            "before": float(before.mean()) if len(before) else None,
                            "after": float(X[signal].iloc[ci:ai + 1].mean())})
        return sorted(out, key=lambda a: a["alarm_t"])

    def offline(self, X: pd.DataFrame) -> list[int]:
        """Change indices of a finished session (ruptures PELT, RBF cost)."""
        import ruptures as rpt

        sig = X[["capture_rate", "repeat_ratio"]].to_numpy(dtype=float)
        if len(sig) < 4:
            return []
        bkps = rpt.Pelt(model="rbf", min_size=2, jump=1).fit(sig).predict(pen=self.pelt_penalty)
        return [b for b in bkps if b < len(sig)]

    def detect(self, X: pd.DataFrame, context: dict) -> list[Finding]:
        X = X.reset_index(drop=True)
        events = context.get("events")
        out = []
        for a in self.online(X):
            row = X.iloc[a["alarm_idx"]]
            out.append(Finding(
                module=self.module, kind="ml_can_change_point",
                session_id=int(_ctx(context, row, "session_id", 0)),
                chassis_id=str(_ctx(context, row, "chassis_id", "")),
                window_start=a["change_time"], window_end=a["alarm_time"],
                score=float(a["after"] - (a["before"] if a["before"] is not None else 0.0)),
                label=a["signal"], severity="advisory", decided_by="model", model_version=self.version,
                data_source=_ctx(context, row, "data_source", "real"),
                transport=_ctx(context, row, "transport", "none"),
                extra={**a, "operation": operation_at(events, a["change_t"]),
                       "note": "operation in progress at the change time: co-occurrence, not cause"}))
        return out

    def explain(self, X: pd.DataFrame, findings: list[Finding]) -> list[Finding]:
        return findings

    def save(self, path: str) -> None:
        import joblib
        joblib.dump(self, path)

    @classmethod
    def load(cls, path: str) -> ChangePointDetector:
        import joblib
        return joblib.load(path)
