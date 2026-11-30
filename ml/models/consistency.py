"""ML-B2 consistency check: battery features in the first minutes after P3-BMS-CONNECT,
compared with tolerance bands for the vehicle's variant (ml/data/bands.json).

Each band has an origin:
- "bako": a tolerance given by BAKO (Q15). Outside it: anomaly ml_battery_inconsistent.
- "provisional": the measured reference widened by measurement resolution. Outside it:
  advisory only. A provisional band never produces an anomaly.

The result is the number of features inside their band and the list of features outside
it with their values and bands. That list is the explanation.

    python -m ml.models.consistency --make-bands     # regenerate provisional bands from the reference
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from ..config import ML_DIR, ROOT
from .base import Finding

BANDS = ML_DIR / "data" / "bands.json"
# Measurement resolution per feature, used to widen a measured reference into a provisional band.
RESOLUTION = {"cell_count": 0, "cell_spread_mv": 1.0, "temp_spread_c": 1.0,
              "pack_minus_cells_v": 0.1 + 19 * 0.001,   # pack voltage at 0.1 V, 19 cells at 1 mV
              "fault_level": 0, "error_code": 0}
RECORDED_ONLY = ("status_flags",)  # depends on charge state: recorded, never banded


def load_bands(path: str | Path = BANDS) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def provisional_bands(reference: dict, note: str) -> dict:
    out = {}
    for k, res in RESOLUTION.items():
        v = reference.get(k)
        if v is None:
            continue
        lo, hi = round(v - res, 4), round(v + res, 4)
        if k in ("cell_spread_mv", "temp_spread_c"):
            lo = 0.0  # a smaller spread is never inconsistent
        out[k] = {"min": lo, "max": hi, "origin": "provisional", "reference": round(v, 4),
                  "resolution": round(res, 4), "source": note}
    return out


def check(features: dict, variant_bands: dict) -> dict:
    """Count in band and the out-of-band list."""
    bands = variant_bands["bands"]
    in_band, out = 0, []
    for k, b in bands.items():
        v = features.get(k)
        if v is None:
            out.append({"feature": k, "value": None, "min": b["min"], "max": b["max"], "origin": b["origin"],
                        "reason": "not measured"})
            continue
        if b["min"] <= v <= b["max"]:
            in_band += 1
        else:
            out.append({"feature": k, "value": v, "min": b["min"], "max": b["max"], "origin": b["origin"]})
    return {"in_band": in_band, "of": len(bands), "out_of_band": out,
            "recorded": {k: features.get(k) for k in RECORDED_ONLY},
            "origins": sorted({b["origin"] for b in bands.values()})}


class ConsistencyCheck:
    module = "ML-B2"
    version = "rule-1"

    def __init__(self, bands: dict | None = None):
        self.bands = bands or load_bands()

    def featurize(self, raw):
        from ..features.battery import consistency_features
        return consistency_features(raw)

    def fit(self, X, y=None) -> None:
        return None

    def detect(self, X: dict, context: dict) -> list[Finding]:
        variant = context.get("model", "BAKO-B1")
        r = check(X, self.bands[variant])
        bako_out = [o for o in r["out_of_band"] if o["origin"] == "bako" and o.get("value") is not None]
        severity = "anomaly" if bako_out else ("advisory" if r["out_of_band"] else "info")
        kind = "ml_battery_inconsistent" if r["out_of_band"] else "ml_battery_consistent"
        return [Finding(module=self.module, kind=kind,
                        session_id=int(context.get("session_id", X.get("session_id", 0))),
                        chassis_id=str(context.get("chassis_id", "")), window_start=X.get("window_start", ""),
                        window_end=context.get("window_end", X.get("window_start", "")),
                        score=float(r["in_band"]), label=f"{r['in_band']}/{r['of']}", severity=severity,
                        decided_by="rule", model_version=self.version,
                        data_source=X.get("data_source", "real"), transport=X.get("transport", "none"),
                        extra={**r, "variant": variant, "features": {k: v for k, v in X.items()
                                                                      if k not in ("transport", "data_source")}})]

    def explain(self, X, findings):
        return findings

    def save(self, path: str) -> None:
        Path(path).write_text(json.dumps(self.bands), encoding="utf-8")

    @classmethod
    def load(cls, path: str) -> ConsistencyCheck:
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))


def store(mldb, finding: Finding, now: str) -> None:
    """Write an ML-B2 result into ml.db (one row per chassis and session)."""
    e = finding.extra
    origin = "bako" if "bako" in e["origins"] and any(o["origin"] == "bako" for o in e["out_of_band"]) \
        else ("bako" if e["origins"] == ["bako"] else "provisional")
    mldb.execute("INSERT OR REPLACE INTO consistency (chassis_id, session_id, features, bands, band_origin, in_band, "
                 "out_of_band, data_source, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                 (finding.chassis_id, finding.session_id, json.dumps(e["features"], default=str),
                  json.dumps({"variant": e["variant"], "of": e["of"]}), origin, e["in_band"],
                  json.dumps(e["out_of_band"], default=str), finding.data_source, now))


def make_bands(path: str | Path = BANDS) -> dict:
    from ..data.label_real import frames_from_capture, load_labels
    from ..features.battery import consistency_features

    e = next(x for x in load_labels() if x["key"] == "iss-capture")
    ref = consistency_features(frames_from_capture(ROOT / e["capture"]))
    data = {
        "_comment": "Tolerance bands per variant. 'provisional' = measured reference widened by measurement "
                    "resolution (generated by python -m ml.models.consistency --make-bands); they never raise an "
                    "anomaly. Replace a band with origin 'bako' only from BAKO's written tolerances (Q15).",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "BAKO-B1": {
            "reference": "iss-capture: ISS board log while charging, different bus from the car. The car capture "
                         "(live.db) reported fault level 2, code 27 and is not a healthy reference until Q1.",
            "bands": provisional_bands(ref, "iss-capture reference"),
        },
    }
    Path(path).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="python -m ml.models.consistency")
    ap.add_argument("--make-bands", action="store_true")
    if ap.parse_args().make_bands:
        print(json.dumps(make_bands(), indent=2))
