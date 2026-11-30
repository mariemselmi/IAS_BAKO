"""Module C on the synthetic fleet: a sanity check that the pipeline runs end to end and that
the models recover the generator's stated rules. No figure here is a BAKO result.

Split by build: 60 % train, 20 % calibration (conformal), 20 % test.

ML-C1: MAE in hours of the median against the baseline (sum of remaining target times), the
80 % interval's coverage on test builds, and rule R2 (B-Van +25 % on phases 2 and 4) read
back from the model at the start of a build.
ML-C2: AUC against the base rate, and rule R3 (P2-HARNESS-CONT NOT OK 0.30 after a slow
P2-HARNESS-ROUTE, else 0.08) read back from the model's mean predicted probability.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from ..config import ML_DIR
from ..data import synth_fleet
from ..features.traces import prefixes, risk_rows
from ..models.remaining_time import RemainingTimeModel
from ..models.rework_risk import ReworkRiskModel

BLOCKED = "synthetic fleet only: a sanity check, never promoted and never a BAKO result"


def split_builds(build_ids, seed: int = 42):
    ids = np.array(sorted(build_ids))
    np.random.default_rng(seed).shuffle(ids)
    n = len(ids)
    return set(ids[: int(0.6 * n)]), set(ids[int(0.6 * n): int(0.8 * n)]), set(ids[int(0.8 * n):])


def load_fleet(n: int = 400, seed: int = 42, synth_db: str | Path | None = None):
    if synth_db and Path(synth_db).exists():
        from ..io.synthdb import SynthDB

        db = SynthDB(synth_db)
        builds = pd.DataFrame(db.all("SELECT * FROM synthetic_builds"))
        events = pd.DataFrame(db.all("SELECT * FROM synthetic_events"))
        db.close()
        return builds, events
    b, e = synth_fleet.generate(n, seed)
    return pd.DataFrame(b), pd.DataFrame(e)


def evaluate_module_c(n: int = 400, seed: int = 42, synth_db=None) -> dict:
    builds, events = load_fleet(n, seed, synth_db)
    tr, cal, te = split_builds(builds["build_id"], seed)
    P = prefixes(events, builds)
    ptr, pcal, pte = (P[P["build_id"].isin(s)] for s in (tr, cal, te))

    c1 = RemainingTimeModel(seed=seed)
    c1.fit(ptr, ptr["remaining_min"], pcal, pcal["remaining_min"])
    pred = c1.predict(pte)
    err_m = (pred["median"] - pte["remaining_min"]).abs()
    err_b = (pte["remaining_target_min"] - pte["remaining_min"]).abs()
    covered = ((pte["remaining_min"] >= pred["lower"]) & (pte["remaining_min"] <= pred["upper"])).mean()
    start = pte[pte["n_done"] == 0]
    sp = c1.predict(start).assign(is_bvan=start["is_bvan"].to_numpy())
    route = synth_fleet.route()
    stated_bvan = (synth_fleet.BVAN_FACTOR - 1) * sum(op["target_min"] for op in route
                                                      if op["phase"] in synth_fleet.BVAN_PHASES)
    learned_bvan = float(sp.loc[sp["is_bvan"] == 1, "median"].mean() - sp.loc[sp["is_bvan"] == 0, "median"].mean())

    R = risk_rows(events, builds)
    rtr, rte = R[R["build_id"].isin(tr | cal)], R[R["build_id"].isin(te)]
    c2 = ReworkRiskModel(seed=seed)
    c2.fit(rtr)
    p = c2.predict_proba(rte)
    auc = float(roc_auc_score(rte["not_ok"], p))
    cont = rte["operation"] == "P2-HARNESS-CONT"
    slow = cont & (rte["route_ratio"] > synth_fleet.SLOW_RATIO)
    fast = cont & (rte["route_ratio"] <= synth_fleet.SLOW_RATIO)
    pa = pd.Series(p, index=rte.index)

    counts = {"builds": {"train": len(tr), "calibration": len(cal), "test": len(te)},
              "prefix_rows": {"train": len(ptr), "test": len(pte)}, "risk_rows": {"train": len(rtr), "test": len(rte)},
              "data_source": "synthetic"}
    return {
        "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "seed": seed, "n_builds": len(builds),
        "rules": synth_fleet.RULES, "counts": counts, "blocked": BLOCKED,
        "ML-C1": {"mae_h": round(float(err_m.mean()) / 60, 3), "baseline_mae_h": round(float(err_b.mean()) / 60, 3),
                  "baseline": "sum of remaining target times", "coverage_80": round(float(covered), 3),
                  "conformal_q_min": round(c1.q_, 2),
                  "rule_R2_bvan_extra_min": {"stated": round(stated_bvan, 1), "learned": round(learned_bvan, 1)}},
        "ML-C2": {"auc": round(auc, 3), "baseline_auc": 0.5, "baseline": "base rate (constant)",
                  "rule_R3_cont_not_ok": {"stated": {"slow_route": synth_fleet.P_CONT_SLOW,
                                                     "normal_route": synth_fleet.P_CONT_BASE},
                                          "learned": {"slow_route": round(float(pa[slow].mean()), 3),
                                                      "normal_route": round(float(pa[fast].mean()), 3)},
                                          "test_rows": {"slow_route": int(slow.sum()),
                                                        "normal_route": int(fast.sum())}}},
    }


def to_markdown(r: dict) -> str:
    c1, c2 = r["ML-C1"], r["ML-C2"]
    b = r["counts"]["builds"]
    return "\n".join([
        "# Module C on the synthetic fleet (simulated)", "",
        f"Evaluated {r['evaluated_at']}. {r['n_builds']} synthetic builds: {b['train']} train, {b['calibration']} "
        f"calibration, {b['test']} test. **Simulated data: no figure here is a BAKO result.**", "",
        "| Check | Model | Baseline / stated rule |", "| --- | --- | --- |",
        f"| ML-C1 MAE (hours) | {c1['mae_h']} | {c1['baseline_mae_h']} ({c1['baseline']}) |",
        f"| ML-C1 80 % interval coverage | {c1['coverage_80']} | 0.80 target |",
        f"| R2: B-Van extra minutes at start | {c1['rule_R2_bvan_extra_min']['learned']} | "
        f"{c1['rule_R2_bvan_extra_min']['stated']} |",
        f"| ML-C2 AUC | {c2['auc']} | 0.5 (base rate) |",
        f"| R3: P2-HARNESS-CONT NOT OK after slow route | {c2['rule_R3_cont_not_ok']['learned']['slow_route']} | "
        f"{c2['rule_R3_cont_not_ok']['stated']['slow_route']} |",
        f"| R3: after normal route | {c2['rule_R3_cont_not_ok']['learned']['normal_route']} | "
        f"{c2['rule_R3_cont_not_ok']['stated']['normal_route']} |", "",
        f"Not promoted: {r['blocked']}.", ""])


def write(r: dict, out_dir: Path = ML_DIR / "artifacts" / "eval") -> None:
    from . import registry

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "ML-C.json").write_text(json.dumps(r, indent=2), encoding="utf-8")
    (out_dir / "ML-C.md").write_text(to_markdown(r), encoding="utf-8")
    reg = registry.load()
    for m in ("ML-C1", "ML-C2"):
        reg[m] = {"version": "0.1.0", "trained_at": r["evaluated_at"], "seed": r["seed"],
                  "samples": {"real": 0, "augmented": 0, "synthetic": r["n_builds"]},
                  "sessions": {"synthetic": r["n_builds"]},
                  "metrics": r[m], "blocked": r["blocked"], "beats_baseline": None, "promoted": False}
    reg["ML-C1"]["beats_baseline"] = r["ML-C1"]["mae_h"] < r["ML-C1"]["baseline_mae_h"]
    reg["ML-C2"]["beats_baseline"] = r["ML-C2"]["auc"] > 0.5
    registry.save(reg)
