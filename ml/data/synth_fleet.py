"""Synthetic fleet for the Module C demo and tests, into var/ml_synth.db.

Builds follow the draft 17-operation route in config/reference.json. No CAN data is
spliced in, and no user exists. Every value is synthetic and labelled so. The generator's
rules are written here so anyone can check what the models can and cannot learn:

R1  Each operation takes target x a log-normal factor (median 1.0, sigma 0.15).
R2  Variant "B-Van" (40 % of builds) takes 1.25 x longer on phase 2 and phase 4 operations.
R3  P2-HARNESS-CONT is NOT OK with probability 0.30 when P2-HARNESS-ROUTE took more than
    1.2 x its target, else 0.08. Every other operation is NOT OK with probability 0.03.
R4  A NOT OK operation adds rework of 10 to 20 minutes (uniform) before the next operation.
R5  The wait before each operation is exponential with mean 10 minutes.

    python -m ml.data.synth_fleet --n 400 --seed 42
"""

from __future__ import annotations

import argparse
import json

import numpy as np

from ..features.frames import REFERENCE
from ..io.synthdb import SynthDB

RULES = {
    "R1": "duration = target x lognormal(0, 0.15)",
    "R2": "B-Van (40 %): phase 2 and 4 operations x 1.25",
    "R3": "P2-HARNESS-CONT not OK: 0.30 if P2-HARNESS-ROUTE > 1.2 x target, else 0.08; others 0.03",
    "R4": "not OK adds rework uniform(10, 20) min",
    "R5": "wait before each operation exponential(mean 10 min)",
}
BVAN_SHARE, BVAN_FACTOR, BVAN_PHASES = 0.40, 1.25, (2, 4)
P_CONT_SLOW, P_CONT_BASE, P_OTHER, SLOW_RATIO = 0.30, 0.08, 0.03, 1.2


def route(model: str = "BAKO-B1") -> list[dict]:
    ref = json.loads(REFERENCE.read_text(encoding="utf-8"))
    return [{**op, "phase": ph["phase"]} for ph in ref["models"][model]["phases"] for op in ph["operations"]]


def generate(n: int = 400, seed: int = 42) -> tuple[list[dict], list[dict]]:
    rng = np.random.default_rng(seed)
    ops = route()
    builds, events = [], []
    for b in range(1, n + 1):
        variant = "B-Van" if rng.random() < BVAN_SHARE else "Bee"
        t = 0.0
        route_ratio = None
        for seq, op in enumerate(ops):
            wait = float(rng.exponential(10.0))
            dur = op["target_min"] * float(rng.lognormal(0.0, 0.15))
            if variant == "B-Van" and op["phase"] in BVAN_PHASES:
                dur *= BVAN_FACTOR
            if op["code"] == "P2-HARNESS-ROUTE":
                route_ratio = dur / op["target_min"]
            if op["code"] == "P2-HARNESS-CONT":
                p = P_CONT_SLOW if route_ratio is not None and route_ratio > SLOW_RATIO else P_CONT_BASE
            else:
                p = P_OTHER
            not_ok = rng.random() < p
            rework = float(rng.uniform(10, 20)) if not_ok else 0.0
            start = t + wait
            end = start + dur
            events.append({"build_id": b, "seq": seq, "operation": op["code"], "phase": op["phase"],
                           "station": op["station"], "target_min": float(op["target_min"]), "wait_min": wait,
                           "start_min": start, "end_min": end, "result": "not_ok" if not_ok else "ok",
                           "rework_min": rework})
            t = end + rework
        builds.append({"build_id": b, "variant": variant, "total_min": t})
    return builds, events


def write(db: SynthDB, n: int = 400, seed: int = 42) -> dict:
    builds, events = generate(n, seed)
    db.reset()
    db.conn.executemany("INSERT INTO synthetic_builds (build_id, variant, total_min) VALUES (:build_id, :variant, "
                        ":total_min)", builds)
    db.conn.executemany("INSERT INTO synthetic_events (build_id, seq, operation, phase, station, target_min, "
                        "wait_min, start_min, end_min, result, rework_min) VALUES (:build_id, :seq, :operation, "
                        ":phase, :station, :target_min, :wait_min, :start_min, :end_min, :result, :rework_min)",
                        events)
    db.conn.commit()
    db.set_meta("rules", RULES)
    db.set_meta("generator", {"n": n, "seed": seed, "data_source": "synthetic"})
    return {"builds": len(builds), "events": len(events)}


def main(argv: list[str] | None = None) -> None:
    from .. import config

    ap = argparse.ArgumentParser(prog="python -m ml.data.synth_fleet", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=400)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", help="synthetic DB (default from config: var/ml_synth.db)")
    args = ap.parse_args(argv)
    path = args.out or config.load().resolve("synth_db")
    db = SynthDB(path)
    print(write(db, args.n, args.seed), "->", path)
    db.close()


if __name__ == "__main__":
    main()
