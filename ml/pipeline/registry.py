"""ml/artifacts/registry.json: one entry per module, in the shape shown in ARCHITECTURE.

Every value comes from an evaluation result; nothing is typed by hand. A module is
promoted only if the lower bound of its improvement interval is above 0 and the result
is not confounded with transport.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ..config import ML_DIR

REGISTRY = ML_DIR / "artifacts" / "registry.json"


def data_hash(data: pd.DataFrame) -> str:
    raw = data.sort_index(axis=1).to_csv(index=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def load(path: str | Path = REGISTRY) -> dict:
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def save(reg: dict, path: str | Path = REGISTRY) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(reg, indent=2, default=str) + "\n", encoding="utf-8")


def is_promotable(result: dict) -> bool:
    lower = (result.get("improvement_ci95") or [None])[0]
    return lower is not None and lower > 0 and not result.get("confounded") and not result.get("blocked")


def entry_from(result: dict, version: str, seed: int, data: pd.DataFrame, gateways: list[str] | None = None,
               firmware: list[str] | None = None) -> dict:
    counts = result["counts"]["all"]
    return {
        "version": version,
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seed": seed,
        "data_hash": data_hash(data),
        "sessions": counts["sessions"],
        "samples": {s: counts["windows"].get(s, 0) for s in ("real", "augmented", "synthetic")},
        "transport": {t: counts["transport"].get(t, 0) for t in ("usb", "wifi")},
        "gateways": sorted(gateways or (sorted(set(data["gateway_id"])) if "gateway_id" in data else [])),
        "firmware": firmware or [],
        "metrics": {"name": result["metric"], "value": result["model"]["value"], "ci95": result["model"]["ci95"]},
        "baseline": {"name": result["baseline"]["name"], "value": result["baseline"]["value"],
                     "ci95": result["baseline"]["ci95"]},
        "improvement_ci95": result["improvement_ci95"],
        "beats_baseline": result["beats_baseline"],
        "confounded": result.get("confounded") or {},
        "test_sources": result.get("test_sources"),
        "promoted": is_promotable(result),
    }


def register(module: str, result: dict, version: str, seed: int, data: pd.DataFrame,
             path: str | Path = REGISTRY, **kw) -> dict:
    reg = load(path)
    reg[module] = entry_from(result, version, seed, data, **kw)
    save(reg, path)
    return reg[module]


def promoted(module: str, path: str | Path = REGISTRY) -> bool:
    return bool(load(path).get(module, {}).get("promoted"))
