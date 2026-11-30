"""Trace-prefix encoding for Module C (remaining time, rework risk).

One row per build and prefix k (k operations finished, 0..n-1). Features are only what is
known at that moment. No user, no shift (fewer than 3 operators per group today), and no
CAN feature (on synthetic data any CAN link would be the generator's invention).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

PREFIX_FEATURES = ["n_done", "next_phase", "elapsed_min", "wait_total_min", "not_ok_so_far", "delay_ratio",
                   "remaining_target_min", "is_bvan"]
RISK_FEATURES = ["seq", "phase", "is_bvan", "delay_ratio", "not_ok_so_far", "route_ratio", "op_base_rate"]


def prefixes(events: pd.DataFrame, builds: pd.DataFrame) -> pd.DataFrame:
    """Prefix rows with target `remaining_min` (total minus elapsed)."""
    rows = []
    variant = builds.set_index("build_id")["variant"].to_dict()
    total = builds.set_index("build_id")["total_min"].to_dict()
    for b, ev in events.sort_values(["build_id", "seq"]).groupby("build_id"):
        ev = ev.reset_index(drop=True)
        n = len(ev)
        for k in range(n):
            done = ev.iloc[:k]
            elapsed = float(done["end_min"].iloc[-1] + done["rework_min"].iloc[-1]) if k else 0.0
            dur = (done["end_min"] - done["start_min"]).sum()
            tgt = done["target_min"].sum()
            rows.append({"build_id": b, "n_done": k, "next_phase": int(ev["phase"].iloc[k]), "elapsed_min": elapsed,
                         "wait_total_min": float(done["wait_min"].sum()),
                         "not_ok_so_far": int((done["result"] == "not_ok").sum()),
                         "delay_ratio": float(dur / tgt) if tgt > 0 else 1.0,
                         "remaining_target_min": float(ev["target_min"].iloc[k:].sum()),
                         "is_bvan": int(variant[b] == "B-Van"),
                         "remaining_min": float(total[b] - elapsed), "data_source": "synthetic"})
    return pd.DataFrame(rows)


def risk_rows(events: pd.DataFrame, builds: pd.DataFrame) -> pd.DataFrame:
    """One row per build and operation, with what is known before the operation starts.
    `op_base_rate` is filled by the model from its training data (the operation's own history)."""
    variant = builds.set_index("build_id")["variant"].to_dict()
    rows = []
    for b, ev in events.sort_values(["build_id", "seq"]).groupby("build_id"):
        ev = ev.reset_index(drop=True)
        route = ev[ev["operation"] == "P2-HARNESS-ROUTE"]
        for k in range(len(ev)):
            done = ev.iloc[:k]
            dur = (done["end_min"] - done["start_min"]).sum()
            tgt = done["target_min"].sum()
            rr = np.nan
            if len(route) and route.index[0] < k:
                r = route.iloc[0]
                rr = float((r["end_min"] - r["start_min"]) / r["target_min"])
            rows.append({"build_id": b, "operation": ev["operation"].iloc[k], "seq": k,
                         "phase": int(ev["phase"].iloc[k]),
                         "is_bvan": int(variant[b] == "B-Van"), "delay_ratio": float(dur / tgt) if tgt > 0 else 1.0,
                         "not_ok_so_far": int((done["result"] == "not_ok").sum()), "route_ratio": rr,
                         "not_ok": int(ev["result"].iloc[k] == "not_ok"), "data_source": "synthetic"})
    return pd.DataFrame(rows)
