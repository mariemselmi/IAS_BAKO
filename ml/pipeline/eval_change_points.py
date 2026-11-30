"""ML-A2 evaluation: detection delay of a sustained partial loss, and false alarms per hour on
healthy captures, for the CUSUM and for the team's own gap rule (run through their backend).

Disturbed sessions are augmented (a sustained drop to the target capture level from a random
start). Healthy sessions are the real capture plus augmented 0 to 1 % loss sessions; false
alarm rates are reported for each separately, with the hours they cover.
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from ..config import ROOT
from ..data import augment
from ..data.label_real import frames_from_capture, load_labels
from ..features.can_windows import window_features
from ..models.change_points import ChangePointDetector
from .team_replay import team_gap_alarms


def _first_after(times: list[float], t0: float) -> float | None:
    after = [t for t in times if t >= t0]
    return min(after) - t0 if after else None


def evaluate_change_points(n_disturbed: int = 20, n_healthy: int = 20, capture: float = 0.92, within_s: float = 30.0,
                           seed: int = 42, n_boot: int = 1000, team_baseline: bool = True) -> dict:
    e = next(x for x in load_labels() if x["key"] == "iss-capture")
    base = frames_from_capture(ROOT / e["capture"])
    t0 = float(base["t"].iloc[0])
    span = float(base["t"].iloc[-1]) - t0
    rng = np.random.default_rng(seed)
    det = ChangePointDetector()
    rows, windows = [], {"real": 0, "augmented": 0}
    tmp = tempfile.mkdtemp(prefix="ml-a2-")

    # disturbed sessions
    for i in range(n_disturbed):
        at = float(rng.uniform(20, span - 60))
        f = augment.drop_frames(base, 1 - capture, seed=seed + i, at_s=at)
        w = window_features(f)
        windows["augmented"] += len(w)
        alarms = [a["alarm_t"] - t0 for a in det.online(w) if a["signal"] == "capture_rate"]
        d_model = _first_after(alarms, at)
        d_team = None
        if team_baseline:
            d_team = _first_after([g["t_s"] for g in team_gap_alarms(f, f"{tmp}/d{i}")], at)
        rows.append({"kind": "disturbed", "source": "augmented", "start_s": at, "model_delay_s": d_model,
                     "team_delay_s": d_team})

    # healthy sessions: the real capture, then augmented light loss
    healthy = [("real", base)]
    for i in range(n_healthy):
        healthy.append(("augmented", augment.drop_frames(base, float(rng.uniform(0, 0.01)), seed=seed + 100 + i)))
    fa = {src: {"alarms": 0, "hours": 0.0, "team_alarms": 0} for src in ("real", "augmented")}
    for j, (src, f) in enumerate(healthy):
        w = window_features(f)
        windows[src] += len(w)
        fa[src]["alarms"] += len(det.online(w))
        fa[src]["hours"] += (float(f["t"].iloc[-1]) - float(f["t"].iloc[0])) / 3600
        if team_baseline:
            fa[src]["team_alarms"] += len(team_gap_alarms(f, f"{tmp}/h{j}"))

    df = pd.DataFrame(rows)
    hit_m = df["model_delay_s"].apply(lambda d: d is not None and d <= within_s).to_numpy(dtype=float)
    hit_b = df["team_delay_s"].apply(lambda d: d is not None and d <= within_s).to_numpy(dtype=float)
    boot = np.random.default_rng(seed)
    idx = boot.integers(0, len(df), size=(n_boot, len(df)))
    m, b = hit_m[idx].mean(axis=1), hit_b[idx].mean(axis=1)

    def ci(v):
        return [round(float(np.percentile(v, 2.5)), 4), round(float(np.percentile(v, 97.5)), 4)]

    delays = df["model_delay_s"].dropna()
    for src in fa:
        h = fa[src]["hours"]
        fa[src]["per_hour"] = round(fa[src]["alarms"] / h, 2) if h else None
        fa[src]["team_per_hour"] = round(fa[src]["team_alarms"] / h, 2) if h else None
        fa[src]["hours"] = round(h, 4)
    result = {
        "module": "ML-A2", "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "metric": f"share of sustained drops to {capture:.0%} capture detected within {within_s:.0f} s",
        "model": {"name": "CUSUM on capture rate", "value": round(float(hit_m.mean()), 4), "ci95": ci(m)},
        "baseline": {"name": "team gap rule (backend, 3 missed periods / 10 s offline)",
                     "value": round(float(hit_b.mean()), 4), "ci95": ci(b)},
        "improvement": round(float(hit_m.mean() - hit_b.mean()), 4), "improvement_ci95": ci(m - b),
        "bootstrap": {"unit": "session", "n": n_boot},
        "beats_baseline": bool(ci(m - b)[0] > 0),
        "delay_s": {"median": round(float(delays.median()), 1) if len(delays) else None,
                    "max": round(float(delays.max()), 1) if len(delays) else None, "detected": int(len(delays)),
                    "of": int(len(df))},
        "false_alarms": fa,
        "confounded": {},
        # No real session with a logged disturbance exists yet (Q13): sensitivity only, not promotable.
        "blocked": "no real session with a logged disturbance (Q13 open): augmented sensitivity only",
        "test_sources": ["augmented (disturbed)", "real + augmented (healthy)"],
        "counts": {"all": {"sessions": {"real": 1, "augmented": n_disturbed + n_healthy},
                           "windows": windows, "transport": {"usb": sum(windows.values())},
                           "labels": {"disturbed": n_disturbed, "healthy": n_healthy + 1}}},
        "sessions": rows,
    }
    return result


def to_markdown(r: dict) -> str:
    c, fa, d = r["counts"]["all"], r["false_alarms"], r["delay_s"]
    return "\n".join([
        "# Evaluation: ML-A2 change points", "",
        f"Evaluated {r['evaluated_at']}. Sessions {c['sessions']}, windows {c['windows']}, transport {c['transport']}.",
        "", "| | Value | 95 % interval |", "| --- | --- | --- |",
        f"| {r['model']['name']} ({r['metric']}) | {r['model']['value']} | {r['model']['ci95']} |",
        f"| {r['baseline']['name']} | {r['baseline']['value']} | {r['baseline']['ci95']} |",
        f"| Improvement | {r['improvement']} | {r['improvement_ci95']} |", "",
        f"Detection delay: median {d['median']} s, max {d['max']} s ({d['detected']} of {d['of']} detected).",
        f"False alarms on the real healthy capture: {fa['real']['alarms']} in {fa['real']['hours']} h "
        f"(team rule: {fa['real']['team_alarms']}).",
        f"False alarms on augmented healthy sessions: {fa['augmented']['alarms']} in {fa['augmented']['hours']} h "
        f"({fa['augmented']['per_hour']} per hour; team rule {fa['augmented']['team_per_hour']} per hour).",
        f"Not promotable: {r['blocked']}.",
        "All disturbed sessions are augmented: this is a sensitivity result, not a BAKO field result.", ""])
