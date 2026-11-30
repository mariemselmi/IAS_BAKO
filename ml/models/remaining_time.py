"""ML-C1 remaining time, heuristic for real sessions:

    remaining = (sum of target minutes of operations not finished) x (observed delay ratio)
    delay ratio = sum of actual minutes / sum of target minutes over finished operations

Actual minutes come from the session's operation_start and operation_end events. With no
finished operation yet, the ratio is 1 (the baseline: sum of remaining target times).
The user is never read. An advisory only: it never opens an anomaly or blocks completion.

    python -m ml.models.remaining_time --team-db var/bako.db
"""

from __future__ import annotations

import argparse
import json

import pandas as pd

from ..features.frames import REFERENCE
from .base import Finding
from .rules import remaining_target_time, route_operations


def operation_durations(events: list[dict]) -> dict[str, float]:
    """Minutes from the last operation_start to the first operation_end after it, per operation."""
    starts: dict[str, pd.Timestamp] = {}
    out: dict[str, float] = {}
    for e in events:
        op = e.get("operation")
        if not op:
            continue
        t = pd.Timestamp(e["timestamp"])
        if e["type"] == "operation_start":
            starts[op] = t
        elif e["type"] == "operation_end" and op in starts and op not in out:
            out[op] = (t - starts[op]).total_seconds() / 60.0
    return out


def heuristic(reference: dict, model: str, events: list[dict]) -> dict:
    events = [{k: v for k, v in e.items() if k != "user"} for e in events]  # never read the user
    base = remaining_target_time(reference, model, events)
    targets = {op["code"]: float(op["target_min"]) for op in route_operations(reference, model)}
    actual = {op: m for op, m in operation_durations(events).items() if op in targets}
    done_target = sum(targets[op] for op in actual)
    ratio = (sum(actual.values()) / done_target) if done_target > 0 else 1.0
    return {"remaining_target_min": base["remaining_min"], "delay_ratio": round(ratio, 4),
            "remaining_min": round(base["remaining_min"] * ratio, 1), "finished_timed": len(actual),
            "remaining_ops": base["remaining_ops"], "actual_min": round(sum(actual.values()), 2),
            "target_min_of_finished": done_target}


def remaining_time_finding(reference: dict, session: dict, events: list[dict], now: str) -> Finding:
    h = heuristic(reference, session["model"], events)
    return Finding(module="ML-C1", kind="ml_remaining_time", session_id=int(session["session_id"]),
                   chassis_id=session["chassis_id"], window_start=session["opened_at"], window_end=now,
                   score=float(h["remaining_min"]), label=None, severity="info", decided_by="rule",
                   model_version="heuristic-1", data_source="real", transport="none",
                   extra={**h, "unit": "min",
                          "method": f"remaining target time x delay ratio {h['delay_ratio']:.2f}"})


def main(argv: list[str] | None = None) -> None:
    from .. import config
    from ..io.teamdb import TeamDB

    ap = argparse.ArgumentParser(prog="python -m ml.models.remaining_time")
    ap.add_argument("--team-db")
    args = ap.parse_args(argv)
    cfg = config.load(team_db=args.team_db)
    ref = json.loads(REFERENCE.read_text(encoding="utf-8"))
    with TeamDB.open(cfg.resolve("team_db")) as db:
        for s in db.sessions():
            ev = db.events_after(0, limit=100_000, session_id=s["session_id"])
            print(s["session_id"], s["chassis_id"], s["status"], heuristic(ref, s["model"], ev))



# ---- learned model (ready for real builds; shown today on the synthetic fleet only) ---------------

class RemainingTimeModel:
    """XGBoost quantile regression (10 %, 50 %, 90 %) on trace-prefix features, with conformalized
    quantile regression (Romano et al. 2019) for a calibrated 80 % interval that never crosses."""

    module = "ML-C1"
    version = "0.1.0"

    def __init__(self, seed: int = 42, alpha: float = 0.2):
        self.seed, self.alpha = seed, alpha
        self.q_: float = 0.0

    def fit(self, X: pd.DataFrame, y: pd.Series, X_cal: pd.DataFrame, y_cal: pd.Series) -> None:
        import numpy as np
        from xgboost import XGBRegressor

        from ..features.traces import PREFIX_FEATURES

        self.features = list(PREFIX_FEATURES)
        self.reg_ = XGBRegressor(objective="reg:quantileerror",
                                 quantile_alpha=np.array([self.alpha / 2, 0.5, 1 - self.alpha / 2]),
                                 n_estimators=300, max_depth=4, learning_rate=0.05, random_state=self.seed, n_jobs=1)
        self.reg_.fit(X[self.features], y)
        lo, _, hi = self._raw(X_cal)
        scores = np.maximum(lo - y_cal.to_numpy(), y_cal.to_numpy() - hi)
        n = len(scores)
        level = min(1.0, np.ceil((n + 1) * (1 - self.alpha)) / n)
        self.q_ = float(np.quantile(scores, level, method="higher"))

    def _raw(self, X: pd.DataFrame):
        import numpy as np

        p = np.sort(self.reg_.predict(X[self.features]), axis=1)  # sorted: quantiles never cross
        return p[:, 0], p[:, 1], p[:, 2]

    def predict(self, X: pd.DataFrame) -> pd.DataFrame:
        lo, mid, hi = self._raw(X)
        return pd.DataFrame({"lower": lo - self.q_, "median": mid, "upper": hi + self.q_}, index=X.index)


if __name__ == "__main__":
    main()
