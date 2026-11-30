"""Evaluation harness: leave-one-session-out splits, metric with a bootstrap 95 % interval,
the improvement over the baseline with its own interval, and a JSON + Markdown report.

Rules followed here:
- Splits are by session, never by random window.
- The test set can be limited to some data sources (for example real only).
- Confound guard: a learned class seen over one transport only is refused, unless the caller
  passes allow_confounded=True. The result is then marked confounded and can never be promoted.
- Counts (sessions, windows by source and transport) are part of every result.

    python -m ml.pipeline.evaluate --module ML-A1-rule
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import confusion_matrix, f1_score

from ..config import ML_DIR

LEARNED_TRANSPORTS = ("usb", "wifi")
REPORT_DIR = ML_DIR / "artifacts" / "eval"


class ConfoundError(ValueError):
    """A learned class is seen over one transport only."""


def confounded_classes(df: pd.DataFrame, classes: tuple[str, ...], label_col: str = "label",
                       transport_col: str = "transport") -> dict[str, list[str]]:
    """Each learned class present in df whose transports do not cover both USB and Wi-Fi."""
    out = {}
    for c in classes:
        seen = sorted(set(df.loc[df[label_col] == c, transport_col]))
        if seen and not set(LEARNED_TRANSPORTS) <= set(seen):
            out[c] = seen
    return out


def confound_guard(df: pd.DataFrame, classes: tuple[str, ...], allow_confounded: bool = False) -> dict:
    bad = confounded_classes(df, classes)
    if bad and not allow_confounded:
        detail = ", ".join(f"{c} only over {'/'.join(t)}" for c, t in bad.items())
        raise ConfoundError(f"confounded with transport: {detail}. Training refused: a learned class must be seen "
                            "over both USB and Wi-Fi (record the session grid, Q13).")
    return bad


def loso_splits(groups: pd.Series, test_mask: pd.Series | None = None):
    """(test_group, train_index, test_index) for each group that has test rows."""
    groups = groups.reset_index(drop=True)
    test_mask = pd.Series(True, index=groups.index) if test_mask is None else test_mask.reset_index(drop=True)
    for g in sorted(groups[test_mask].unique(), key=str):
        test = groups.index[(groups == g) & test_mask]
        train = groups.index[groups != g]
        yield g, train.to_numpy(), test.to_numpy()


def macro_f1(y, pred, labels) -> float:
    y, pred = np.asarray(y, dtype=object), np.asarray(pred, dtype=object)
    keep = np.isin(y, labels)
    if not keep.any():
        return float("nan")
    present = [c for c in labels if (y[keep] == c).any()]
    return float(f1_score(y[keep], pred[keep], labels=present, average="macro", zero_division=0))


def bootstrap(y, pred_m, pred_b, groups, metric: Callable, n: int = 1000, seed: int = 0) -> dict:
    """95 % percentile intervals for the model metric, the baseline metric and their difference.

    Resamples whole sessions when there are 5 or more test sessions, else single windows
    (recorded as 'unit' so a reader knows the interval ignores within-session correlation).
    """
    y, pred_m, pred_b = (np.asarray(a, dtype=object) for a in (y, pred_m, pred_b))
    groups = np.asarray(groups)
    rng = np.random.default_rng(seed)
    uniq = np.unique(groups)
    unit = "session" if len(uniq) >= 5 else "window"
    idx_by_group = {g: np.flatnonzero(groups == g) for g in uniq}
    vals = []
    for _ in range(n):
        if unit == "session":
            idx = np.concatenate([idx_by_group[g] for g in rng.choice(uniq, size=len(uniq), replace=True)])
        else:
            idx = rng.integers(0, len(y), size=len(y))
        m, b = metric(y[idx], pred_m[idx]), metric(y[idx], pred_b[idx])
        vals.append((m, b, m - b))
    v = np.array(vals, dtype=float)

    def ci(col):
        c = v[:, col][~np.isnan(v[:, col])]
        return [round(float(np.percentile(c, 2.5)), 4), round(float(np.percentile(c, 97.5)), 4)] if len(c) else [None,
                                                                                                                None]
    return {"unit": unit, "n": n, "model_ci95": ci(0), "baseline_ci95": ci(1), "improvement_ci95": ci(2)}


def evaluate_classifier(module: str, data: pd.DataFrame, make_model: Callable, make_baseline: Callable,
                        features: list[str], learned: tuple[str, ...], metric_labels: tuple[str, ...],
                        model_name: str, baseline_name: str, group_col: str = "session_key",
                        test_sources: tuple[str, ...] | None = None, allow_confounded: bool = False,
                        n_boot: int = 1000, seed: int = 42) -> dict:
    """Leave-one-session-out evaluation of a model against its baseline."""
    data = data[data["label"].notna()].reset_index(drop=True)
    confounded = confound_guard(data, learned, allow_confounded)
    test_mask = data["data_source"].isin(test_sources) if test_sources else pd.Series(True, index=data.index)
    pred_m = pd.Series(index=data.index, dtype=object)
    pred_b = pd.Series(index=data.index, dtype=object)
    folds = 0
    for _, train, test in loso_splits(data[group_col], test_mask):
        Xtr, ytr = data.loc[train, features], data.loc[train, "label"]
        m, b = make_model(), make_baseline()
        m.fit(Xtr, ytr)
        b.fit(Xtr, ytr)
        pred_m.loc[test] = m.predict(data.loc[test, features])
        pred_b.loc[test] = b.predict(data.loc[test, features])
        folds += 1
    tested = pred_m.notna()
    y, pm, pb, g = data.loc[tested, "label"], pred_m[tested], pred_b[tested], data.loc[tested, group_col]

    def metric(a, p):
        return macro_f1(a, p, metric_labels)

    boot = bootstrap(y, pm, pb, g, metric, n=n_boot, seed=seed)
    all_labels = sorted(set(y) | set(pm) | set(pb), key=str)
    m_val, b_val = metric(y, pm), metric(y, pb)
    lower = boot["improvement_ci95"][0]
    result = {
        "module": module, "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "metric": f"macro_f1 over {list(metric_labels)}",
        "classes_in_test": [c for c in metric_labels if (y == c).any()],
        "model": {"name": model_name, "value": round(m_val, 4), "ci95": boot["model_ci95"]},
        "baseline": {"name": baseline_name, "value": round(b_val, 4), "ci95": boot["baseline_ci95"]},
        "improvement": round(m_val - b_val, 4), "improvement_ci95": boot["improvement_ci95"],
        "bootstrap": {"unit": boot["unit"], "n": boot["n"]},
        "beats_baseline": bool(lower is not None and lower > 0),
        "confounded": confounded, "test_sources": list(test_sources) if test_sources else "all", "folds": folds,
        "counts": _counts(data, tested, group_col),
        "confusion": {"labels": all_labels,
                      "model": confusion_matrix(y, pm, labels=all_labels).tolist(),
                      "baseline": confusion_matrix(y, pb, labels=all_labels).tolist()},
    }
    return result


def _counts(data: pd.DataFrame, tested: pd.Series, group_col: str) -> dict:
    def c(df):
        return {"sessions": dict(df.groupby("data_source")[group_col].nunique()),
                "windows": dict(df["data_source"].value_counts()),
                "transport": dict(df["transport"].value_counts()),
                "labels": dict(df["label"].value_counts())}
    to_int = lambda d: {k: {kk: int(vv) for kk, vv in v.items()} for k, v in d.items()}  # noqa: E731
    return {"all": to_int(c(data)), "test": to_int(c(data[tested]))}


def write_report(result: dict, out_dir: str | Path = REPORT_DIR) -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    js = out_dir / f"{result['module']}.json"
    md = out_dir / f"{result['module']}.md"
    js.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    md.write_text(to_markdown(result), encoding="utf-8")
    return js, md


def to_markdown(r: dict) -> str:
    t = r["counts"]["test"]
    lines = [
        f"# Evaluation: {r['module']}", "",
        f"Evaluated {r['evaluated_at']}. Leave one session out, {r['folds']} folds. Test sources: {r['test_sources']}.",
        "",
        f"Test data: sessions {t['sessions']}, windows {t['windows']}, transport {t['transport']}. "
        f"Classes present in the test set: {r.get('classes_in_test')}.", "",
        "| | Value | 95 % interval |", "| --- | --- | --- |",
        f"| {r['model']['name']} ({r['metric']}) | {r['model']['value']} | {r['model']['ci95']} |",
        f"| {r['baseline']['name']} | {r['baseline']['value']} | {r['baseline']['ci95']} |",
        f"| Improvement | {r['improvement']} | {r['improvement_ci95']} |", "",
        f"Bootstrap: {r['bootstrap']['n']} resamples by {r['bootstrap']['unit']}.",
        f"Beats baseline (interval above 0): {'yes' if r['beats_baseline'] else 'no, the baseline stays in service'}.",
    ]
    if r["confounded"]:
        lines.append(f"Confounded with transport: {r['confounded']}. This result cannot be promoted.")
    if r["counts"]["test"]["windows"].get("augmented") or r["counts"]["test"]["windows"].get("synthetic"):
        lines.append("The test set includes augmented or synthetic windows: this is a sensitivity result, "
                     "not a BAKO field result.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    from ..data.link_dataset import link_sessions
    from ..features.can_windows import FEATURES
    from ..models.rules import MODEL_CLASSES, LinkRuleClassifier
    from . import registry
    from .baselines import MajorityBaseline

    ap = argparse.ArgumentParser(prog="python -m ml.pipeline.evaluate")
    ap.add_argument("--module", default="ML-A1-rule", choices=["ML-A1-rule"])
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--allow-confounded", action="store_true")
    args = ap.parse_args(argv)
    data = link_sessions(seed=args.seed)
    feats = [f for f in FEATURES if f != "phase"]
    r = evaluate_classifier(args.module, data, LinkRuleClassifier, MajorityBaseline, feats, MODEL_CLASSES,
                            MODEL_CLASSES, "rules.link_rule_classifier", "majority class",
                            allow_confounded=args.allow_confounded, seed=args.seed)
    js, md = write_report(r)
    registry.register(args.module, r, version="rule-1", seed=args.seed, data=data)
    print(md.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
