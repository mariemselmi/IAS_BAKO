"""ML-B1 sensitivity: smallest injected cell drift detected, and the delay, at <= 1 % false
positives on untouched real snapshots, for the Isolation Forest and the robust z-score.

- Both detectors are set to the same operating point on the untouched real points: the
  z-score keeps its threshold of 3 unless that flags more than 1 % of real points, then it
  is raised to the 99th percentile of |z|; the forest's cut is its 99th percentile score.
  Calibration and false-positive measurement use the same real capture (in-sample, stated).
- Drifts of 5 to 50 mV, both signs, on several cells, ramped over `ramp_s` from `at_s`
  (augmented). A drift counts as detected at the first snapshot after its start where
  the drifted cell is flagged.
- Sensitivity on one capture at rest, not field performance.

    python -m ml.pipeline.eval_cell_outliers
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from ..config import ML_DIR, ROOT
from ..data import augment
from ..data.label_real import frames_from_capture, load_labels
from ..features.battery import cell_points
from ..models.cell_outliers import CellOutlierModel

MAGNITUDES = (5, 10, 15, 20, 30, 40, 50)
CELLS = (1, 4, 7, 10, 13, 16, 19)


def evaluate_cell_outliers(magnitudes=MAGNITUDES, cells=CELLS, at_s: float = 20.0, ramp_s: float = 60.0,
                           fp_rate: float = 0.01, seed: int = 42, min_rate: float = 0.9) -> dict:
    e = next(x for x in load_labels() if x["key"] == "iss-capture")
    frames = frames_from_capture(ROOT / e["capture"])
    t0 = float(frames["t"].iloc[0])
    real = cell_points(frames, transport=e["transport"])

    model = CellOutlierModel(seed=seed, fp_rate=fp_rate)
    model.fit(real)
    absz = real["robust_z"].abs().to_numpy()
    z_thr = 3.0 if (absz > 3.0).mean() <= fp_rate else float(np.quantile(absz, 1 - fp_rate))
    fp = {"model": float(model.flags(real).mean()), "z": float((absz > z_thr).mean()),
          "z_at_3": float((absz > 3.0).mean())}

    rows = []
    for mag in magnitudes:
        for sign in (1, -1):
            for cell in cells:
                pts = cell_points(augment.cell_drift(frames, cell, sign * mag, at_s=at_s, ramp_s=ramp_s))
                after = pts[(pts["cell"] == cell) & (pts["t"] - t0 >= at_s)].sort_values("snapshot")
                hit_m = after[model.flags(after)]
                hit_z = after[after["robust_z"].abs().to_numpy() > z_thr]
                rows.append({"mv": mag, "sign": sign, "cell": cell,
                             "model_delay_s": float(hit_m["t"].iloc[0] - t0 - at_s) if len(hit_m) else None,
                             "z_delay_s": float(hit_z["t"].iloc[0] - t0 - at_s) if len(hit_z) else None})
    df = pd.DataFrame(rows)
    per = []
    for mag, g in df.groupby("mv"):
        per.append({"mv": int(mag), "cases": int(len(g)),
                    "model_rate": round(float(g["model_delay_s"].notna().mean()), 3),
                    "z_rate": round(float(g["z_delay_s"].notna().mean()), 3),
                    "model_median_delay_s": _median(g["model_delay_s"]), "z_median_delay_s": _median(g["z_delay_s"])})

    def smallest(col):
        ok = [p["mv"] for p in per if p[col] >= min_rate]
        return min(ok) if ok else None

    return {
        "module": "ML-B1", "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "metric": f"smallest drift detected in >= {min_rate:.0%} of cases, at <= {fp_rate:.0%} false positives "
                  "on untouched real points",
        "operating_point": {"z_threshold": round(z_thr, 3), "model_cut": round(model.cut_, 4),
                            "false_positive_rate": {k: round(v, 4) for k, v in fp.items()}},
        "smallest_detected_mv": {"model": smallest("model_rate"), "z": smallest("z_rate")},
        "per_magnitude": per,
        "drift": {"at_s": at_s, "ramp_s": ramp_s, "cells": list(cells), "signs": [1, -1]},
        "counts": {"real_snapshots": int(real["snapshot"].nunique()), "real_points": int(len(real)),
                   "augmented_cases": int(len(df)), "sessions": {"real": 1, "augmented": int(len(df))},
                   "transport": {e["transport"]: int(len(real))}},
        "note": "Sensitivity on one capture at rest (ISS bus, charging), drifts injected: not field performance. "
                "Calibration and false-positive rate use the same real capture (in-sample).",
        "cases": rows,
    }


def _median(s: pd.Series):
    s = s.dropna()
    return round(float(s.median()), 1) if len(s) else None


def to_markdown(r: dict) -> str:
    op, c = r["operating_point"], r["counts"]
    lines = ["# Evaluation: ML-B1 cell outliers (sensitivity)", "",
             f"Evaluated {r['evaluated_at']}. Real: {c['real_snapshots']} snapshots, {c['real_points']} cell points "
             f"(1 session). Augmented drift cases: {c['augmented_cases']}.", "",
             f"Operating point: z threshold {op['z_threshold']}, forest cut {op['model_cut']}. False positives on "
             f"untouched real points: forest {op['false_positive_rate']['model']:.2%}, "
             f"z {op['false_positive_rate']['z']:.2%}"
             f" (z > 3 alone: {op['false_positive_rate']['z_at_3']:.2%}).", "",
             "| Drift (mV) | Cases | Forest detected | z detected | Forest median delay (s) | z median delay (s) |",
             "| --- | --- | --- | --- | --- | --- |"]
    for p in r["per_magnitude"]:
        lines.append(f"| {p['mv']} | {p['cases']} | {p['model_rate']:.0%} | {p['z_rate']:.0%} | "
                     f"{p['model_median_delay_s']} | {p['z_median_delay_s']} |")
    s = r["smallest_detected_mv"]
    lines += ["", f"Smallest drift detected: forest {s['model']} mV, z-score {s['z']} mV.", "", r["note"], ""]
    return "\n".join(lines)


def registry_entry(r: dict, seed: int = 42) -> dict:
    """Promotion needs a smaller drift detected than the z-score, or the same drift detected earlier
    in every magnitude both detect fully. Augmented-only evidence: never promoted (blocked), stated."""
    s = r["smallest_detected_mv"]
    smaller = s["model"] is not None and (s["z"] is None or s["model"] < s["z"])
    return {
        "version": "0.1.0", "trained_at": r["evaluated_at"], "seed": seed,
        "sessions": r["counts"]["sessions"],
        "samples": {"real": r["counts"]["real_points"], "augmented": r["counts"]["augmented_cases"], "synthetic": 0},
        "transport": r["counts"]["transport"],
        "metrics": {"name": r["metric"], "smallest_detected_mv": s["model"],
                    "false_positive_rate": r["operating_point"]["false_positive_rate"]["model"]},
        "baseline": {"name": "robust z-score > 3", "smallest_detected_mv": s["z"],
                     "false_positive_rate": r["operating_point"]["false_positive_rate"]["z"]},
        "beats_baseline": bool(smaller),
        "blocked": "drifts are injected (augmented) on one capture at rest: sensitivity only",
        "promoted": False,
    }


def main() -> None:
    from . import registry

    r = evaluate_cell_outliers()
    out = ML_DIR / "artifacts" / "eval"
    out.mkdir(parents=True, exist_ok=True)
    (out / "ML-B1.json").write_text(json.dumps(r, indent=2), encoding="utf-8")
    (out / "ML-B1.md").write_text(to_markdown(r), encoding="utf-8")
    reg = registry.load()
    reg["ML-B1"] = registry_entry(r)
    registry.save(reg)
    print(to_markdown(r))
    print(f"beats baseline: {reg['ML-B1']['beats_baseline']}, promoted: {reg['ML-B1']['promoted']}")


if __name__ == "__main__":
    main()
