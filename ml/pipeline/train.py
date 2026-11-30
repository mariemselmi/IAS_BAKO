"""Offline training and evaluation of a module, then its registry entry.

    python -m ml.pipeline.train --module ML-A1 [--allow-confounded]
    python -m ml.pipeline.train --module ML-A2

ML-A1: every learned class comes from one transport today (Q13 open), so training is refused
unless --allow-confounded is given. With it, the model is trained on augmented and real
windows, tested on real windows only (leave one session out), compared with the rule
classifier, and recorded as confounded: it cannot be promoted, and the rule stays in service.
A second evaluation over all sessions (augmented included) is stored as a sensitivity result.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..config import ML_DIR
from . import evaluate, registry

ARTIFACTS = ML_DIR / "artifacts"


def train_link_state(seed: int = 42, per_label: int = 6, allow_confounded: bool = False, n_boot: int = 1000,
                     out_dir: Path = ARTIFACTS, registry_path: Path = registry.REGISTRY) -> dict:
    from ..data.link_dataset import link_sessions
    from ..models.link_state import FEATURES, LinkStateModel
    from ..models.rules import MODEL_CLASSES, LinkRuleClassifier

    data = link_sessions(per_label=per_label, seed=seed)
    common = dict(features=FEATURES, learned=MODEL_CLASSES, metric_labels=MODEL_CLASSES,
                  model_name="XGBoost + rules (ML-A1)", baseline_name="rules.link_rule_classifier",
                  allow_confounded=allow_confounded, n_boot=n_boot, seed=seed)
    real = evaluate.evaluate_classifier("ML-A1", data, lambda: LinkStateModel(seed=seed), LinkRuleClassifier,
                                        test_sources=("real",), **common)
    sens = evaluate.evaluate_classifier("ML-A1-sensitivity", data, lambda: LinkStateModel(seed=seed),
                                        LinkRuleClassifier, **common)
    evaluate.write_report(real, out_dir / "eval")
    evaluate.write_report(sens, out_dir / "eval")
    model = LinkStateModel(seed=seed)
    labelled = data[data["label"].notna()]
    model.fit(labelled[FEATURES], labelled["label"])
    out_dir.mkdir(parents=True, exist_ok=True)
    model.save(str(out_dir / f"ML-A1-{model.version}.joblib"))
    entry = registry.register("ML-A1", real, version=model.version, seed=seed, data=data, path=registry_path)
    reg = registry.load(registry_path)
    reg["ML-A1"]["sensitivity"] = {k: sens[k] for k in ("model", "baseline", "improvement_ci95", "counts")}
    registry.save(reg, registry_path)
    return {"entry": entry, "real": real, "sensitivity": sens}


def train_change_points(seed: int = 42, n_boot: int = 1000, out_dir: Path = ARTIFACTS,
                        registry_path: Path = registry.REGISTRY, n_disturbed: int = 20, n_healthy: int = 20,
                        team_baseline: bool = True) -> dict:
    import pandas as pd

    from .eval_change_points import evaluate_change_points, to_markdown

    r = evaluate_change_points(n_disturbed=n_disturbed, n_healthy=n_healthy, seed=seed, n_boot=n_boot,
                               team_baseline=team_baseline)
    (out_dir / "eval").mkdir(parents=True, exist_ok=True)
    import json
    (out_dir / "eval" / "ML-A2.json").write_text(json.dumps(r, indent=2, default=str), encoding="utf-8")
    (out_dir / "eval" / "ML-A2.md").write_text(to_markdown(r), encoding="utf-8")
    data = pd.DataFrame(r["sessions"])
    registry.register("ML-A2", r, version="0.1.0", seed=seed, data=data, path=registry_path,
                              gateways=["esp32-bms-001"])
    reg = registry.load(registry_path)
    reg["ML-A2"].update(delay_s=r["delay_s"], false_alarms=r["false_alarms"], blocked=r["blocked"])
    registry.save(reg, registry_path)
    return {"entry": reg["ML-A2"], "result": r}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ml.pipeline.train", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--module", required=True, choices=["ML-A1", "ML-A2", "ML-C1", "ML-C2"])
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--allow-confounded", action="store_true",
                    help="train even though a learned class is seen over one transport (result is never promoted)")
    args = ap.parse_args(argv)
    if args.module == "ML-A1":
        try:
            out = train_link_state(seed=args.seed, allow_confounded=args.allow_confounded)
        except evaluate.ConfoundError as e:
            print(f"refused: {e}", file=sys.stderr)
            return 2
        print((ARTIFACTS / "eval" / "ML-A1.md").read_text(encoding="utf-8"))
        print((ARTIFACTS / "eval" / "ML-A1-sensitivity.md").read_text(encoding="utf-8"))
    elif args.module == "ML-A2":
        out = train_change_points(seed=args.seed)
        print((ARTIFACTS / "eval" / "ML-A2.md").read_text(encoding="utf-8"))
    else:  # ML-C1 and ML-C2 are trained and checked together on the synthetic fleet
        from .. import config
        from .eval_module_c import evaluate_module_c, to_markdown, write

        r = evaluate_module_c(seed=args.seed, synth_db=config.load().resolve("synth_db"))
        write(r)
        print(to_markdown(r))
        out = {"entry": registry.load()[args.module]}
    print(f"registry: promoted = {out['entry']['promoted']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
