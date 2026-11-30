"""ML-D fix suggestions.

- One case base per anomaly family (link, cell, process, other).
- Until a family has `min_cases` (10) real, resolved and coded cases, the seed table answers,
  labelled with its origin (BAKO technicians, the team's recorded faults, or a placeholder
  until Q16).
- From then on: kNN (k = 5) over a Gower distance on the case features; the suggestion is the
  fix code most often followed by an OK re-check among the neighbours, with its count
  ("4 of 5 similar cases").
- Only real cases are shown to operators. Synthetic cases may be used by tests only, and the
  result then says so.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone

import numpy as np

from ..config import ML_DIR
from .base import Finding

FIX_CODES = ML_DIR / "data" / "fix_codes.json"
SEED = ML_DIR / "data" / "seed_fixes.json"
ORIGIN_LABEL = {
    "bako": {"en": "from BAKO technicians", "fr": "des techniciens BAKO"},
    "team_record": {"en": "from faults the team recorded on the car", "fr": "des défauts relevés par l'équipe"},
    "placeholder": {"en": "placeholder until BAKO technicians answer (Q16)",
                    "fr": "provisoire en attendant les techniciens BAKO (Q16)"},
}


def fix_codes() -> dict[str, dict]:
    return {c["code"]: c for c in json.loads(FIX_CODES.read_text(encoding="utf-8"))["codes"]}


def seed_table() -> dict:
    return json.loads(SEED.read_text(encoding="utf-8"))


def family_of(kind_or_type: str, seed: dict | None = None) -> str:
    seed = seed or seed_table()
    for fam, members in seed["families"].items():
        if kind_or_type in members:
            return fam
    return "other"


def gower(a: dict, b: dict, ranges: dict[str, float]) -> float:
    """Gower distance on the features both cases have: numbers by range, others by mismatch."""
    parts = []
    for k in set(a) & set(b):
        x, y = a[k], b[k]
        if x is None or y is None:
            continue
        if isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool):
            r = ranges.get(k) or 0.0
            parts.append(abs(x - y) / r if r > 0 else float(x != y))
        else:
            parts.append(float(x != y))
    return float(np.mean(parts)) if parts else 1.0


def tag_intervention(mldb, intervention_id: int, fix_code: str, anomaly_id: int | None = None,
                     tagged_by: str | None = None, note: str | None = None) -> None:
    """Store a supervisor's fix code for a closed intervention (ml.db only)."""
    codes = fix_codes()
    if fix_code not in codes:
        raise ValueError(f"unknown fix code {fix_code!r}; use one of {sorted(codes)}")
    if codes[fix_code].get("needs_note") and not (note or "").strip():
        raise ValueError(f"{fix_code} needs a note")
    mldb.execute("INSERT OR REPLACE INTO fix_tags (intervention_id, anomaly_id, fix_code, note, tagged_by, tagged_at) "
                 "VALUES (?,?,?,?,?,?)", (intervention_id, anomaly_id, fix_code, note, tagged_by,
                                          datetime.now(timezone.utc).isoformat(timespec="seconds")))


def build_cases(teamdb, mldb, features_of=None) -> int:
    """Turn tagged, closed interventions into real cases. `features_of(anomaly)` gives the case
    features (default: the anomaly type, phase and station). The user is never a feature."""
    n = 0
    tags = {t["intervention_id"]: t for t in mldb.all("SELECT * FROM fix_tags")}
    if not tags:
        return 0
    q = ",".join("?" * len(tags))
    rows = teamdb.all(f"SELECT i.id AS intervention_id, i.recheck_result, a.id AS anomaly_id, a.type, a.phase, "
                      f"a.station FROM interventions i JOIN anomalies a ON a.id = i.anomaly_id WHERE i.id IN ({q})",
                      list(tags))
    for r in rows:
        feats = features_of(r) if features_of else {"type": r["type"], "phase": r["phase"], "station": r["station"]}
        feats.pop("user", None)
        mldb.execute("INSERT OR REPLACE INTO cases (family, anomaly_id, features, fix_code, recheck_ok, data_source, "
                     "created_at) VALUES (?,?,?,?,?,?,?)",
                     (family_of(r["type"]), r["anomaly_id"], json.dumps(feats), tags[r["intervention_id"]]["fix_code"],
                      int(r["recheck_result"] == "ok"), "real",
                      datetime.now(timezone.utc).isoformat(timespec="seconds")))
        n += 1
    return n


class Recommender:
    module = "ML-D"
    version = "0.1.0"

    def __init__(self, k: int = 5, min_cases: int = 10, seed: dict | None = None):
        self.k, self.min_cases = k, min_cases
        self.seed = seed or seed_table()
        self.codes = fix_codes()

    def _seed_entry(self, kind: str) -> dict:
        s = self.seed["seed"]
        return s.get(kind) or s.get(family_of(kind, self.seed)) or s["other"]

    def suggest(self, kind: str, features: dict, cases: list[dict], sources: tuple[str, ...] = ("real",)) -> dict:
        """Suggested fixes for one anomaly. `cases` rows: family, features (dict or JSON), fix_code,
        recheck_ok, data_source."""
        fam = family_of(kind, self.seed)
        pool = [c for c in cases if c["family"] == fam and c["data_source"] in sources and c.get("recheck_ok")
                is not None]
        if len(pool) < self.min_cases:
            e = self._seed_entry(kind)
            return {"family": fam, "method": "seed", "fixes": e["fixes"], "origin": e["origin"],
                    "source_label": ORIGIN_LABEL[e["origin"]], "n_cases": 0, "cases_in_family": len(pool),
                    "neighbours": []}
        feats = [c["features"] if isinstance(c["features"], dict) else json.loads(c["features"]) for c in pool]
        keys = {k for f in feats + [features] for k, v in f.items() if isinstance(v, (int, float))
                and not isinstance(v, bool)}
        ranges = {k: float(np.ptp([f[k] for f in feats + [features] if isinstance(f.get(k), (int, float))]) or 0)
                  for k in keys}
        d = np.array([gower(features, f, ranges) for f in feats])
        near = np.argsort(d, kind="stable")[: self.k]
        ok_fixes = Counter(pool[i]["fix_code"] for i in near if pool[i]["recheck_ok"])
        ranked = [code for code, _ in ok_fixes.most_common()]
        best, count = (ok_fixes.most_common(1)[0] if ok_fixes else (None, 0))
        synthetic = any(pool[i]["data_source"] != "real" for i in near)
        n = len(near)
        label = {"en": f"{count} of {n} similar cases", "fr": f"{count} cas similaires sur {n}"}
        if synthetic:
            label = {lang: v + (" (synthetic, test only)" if lang == "en" else " (synthétique, test seulement)")
                     for lang, v in label.items()}
        return {"family": fam, "method": "knn", "fixes": ranked, "best": best, "n_cases": int(count), "k": n,
                "source_label": label, "cases_in_family": len(pool),
                "neighbours": [{"anomaly_id": pool[i].get("anomaly_id"), "fix_code": pool[i]["fix_code"],
                                "recheck_ok": bool(pool[i]["recheck_ok"]), "distance": round(float(d[i]), 4)}
                               for i in near]}

    def finding(self, anomaly: dict, suggestion: dict, lang: str = "en") -> Finding:
        """An ML-D advisory on an anomaly. Fix labels in the finding's language."""
        fixes = [self.codes[c][lang] for c in suggestion["fixes"] if c in self.codes]
        return Finding(module=self.module, kind="ml_fix_suggestion", session_id=int(anomaly.get("session_id", 0)),
                       chassis_id=str(anomaly.get("chassis_id", "")), window_start=anomaly.get("opened_at", ""),
                       window_end=anomaly.get("opened_at", ""), score=float(suggestion["n_cases"]),
                       label=anomaly.get("kind") or anomaly.get("type"), severity="advisory",
                       decided_by="rule" if suggestion["method"] == "seed" else "model", model_version=self.version,
                       data_source=anomaly.get("data_source", "real"),
                       extra={**suggestion, "fixes": fixes, "fix_codes": suggestion["fixes"]})
