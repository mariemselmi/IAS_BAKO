"""M2: rule baselines return well-formed findings; the harness evaluates a rule end to end and
writes a registry entry; the confound guard refuses one-transport classes."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from ml.data import augment
from ml.data.label_real import frames_from_capture
from ml.data.link_dataset import link_sessions
from ml.features.battery import cell_points
from ml.features.can_windows import FEATURES
from ml.features.frames import REFERENCE
from ml.io.teamdb import TeamDB
from ml.models.base import Finding
from ml.models.rules import (
    LINK_CLASSES,
    MODEL_CLASSES,
    LinkRuleClassifier,
    RobustZCellRule,
    remaining_target_time,
    remaining_time_finding,
)
from ml.pipeline import evaluate, registry
from ml.pipeline.baselines import MajorityBaseline

from .conftest import CAPTURE

FEATS = [f for f in FEATURES if f != "phase"]


def _row(**kw):
    base = {"window_start": "2026-11-23T09:00:00.000+00:00", "window_end": "2026-11-23T09:00:10.000+00:00",
            "capture_rate": 1.0, "rate_pack": 1.0, "rate_extremes": 1.0, "rate_temps": 1.0, "rate_cells": 1.0,
            "repeat_ratio": 0.0, "longest_silence_s": 0.0, "types_present": 9, "session_id": 7,
            "transport": "usb", "data_source": "real"}
    return {**base, **kw}


CASES = {
    "ok": _row(),
    "termination": _row(capture_rate=0.90),
    "intermittent": _row(capture_rate=0.70, longest_silence_s=3.0),
    "no_ack": _row(capture_rate=8.0, repeat_ratio=0.95, rate_cells=0.0),
    "offline": _row(capture_rate=0.0, longest_silence_s=10.0, types_present=0),
}


def assert_well_formed(f: Finding):
    assert isinstance(f, Finding)
    assert f.decided_by == "rule" and f.model_version.startswith("rule")
    assert f.severity in ("info", "advisory", "anomaly")
    assert f.data_source in ("real", "augmented", "synthetic") and f.transport in ("usb", "wifi", "replay", "none")
    assert isinstance(f.score, float) and f.window_start and f.window_end and f.module.startswith("ML-")


# ---- link rule ---------------------------------------------------------------------------------

def test_link_rule_classes():
    X = pd.DataFrame(list(CASES.values()))
    assert list(LinkRuleClassifier().predict(X)) == list(CASES)


def test_link_rule_findings_well_formed():
    X = pd.DataFrame(list(CASES.values()))
    found = LinkRuleClassifier().detect(X, {"chassis_id": "BK26-0146"})
    assert [f.label for f in found] == ["termination", "intermittent", "no_ack", "offline"]  # no finding for OK
    for f in found:
        assert_well_formed(f)
        assert f.kind == f"ml_can_link_{f.label}" and f.session_id == 7 and f.chassis_id == "BK26-0146"
        assert f.transport == "usb" and f.data_source == "real" and f.extra["rule"]
    sev = {f.label: f.severity for f in found}
    # single windows: not sustained for 30 s yet
    assert sev == {"termination": "advisory", "intermittent": "advisory", "no_ack": "info", "offline": "info"}


def test_link_rule_anomaly_only_when_sustained():
    rows = [{**CASES["termination"], "t_start": 1000.0 + 2 * i} for i in range(15)]
    found = LinkRuleClassifier().detect(pd.DataFrame(rows), {})
    held = [f.extra["held_s"] for f in found]
    assert held[0] == 10.0 and held[-1] == 38.0
    assert [f.severity for f in found] == ["advisory"] * 10 + ["anomaly"] * 5  # from 30 s held


def test_link_rule_real_capture_is_ok():
    from ml.features.can_windows import window_features

    w = window_features(frames_from_capture(CAPTURE), transport="usb")
    assert LinkRuleClassifier().detect(w, {}) == []  # 59 healthy windows, no finding


def test_link_rule_fit_and_roundtrip(tmp_path):
    data = link_sessions(per_label=2, seed=1)
    data = data[data["label"].notna()]
    rule = LinkRuleClassifier()
    rule.fit(data[FEATS], data["label"])
    assert 0.80 <= rule.capture_min <= 1.0 and rule.fitted_on["windows"] > 0
    rule.save(tmp_path / "r.json")
    again = LinkRuleClassifier.load(tmp_path / "r.json")
    assert again == rule and set(again.predict(data[FEATS])) <= set(LINK_CLASSES)


# ---- cell rule ---------------------------------------------------------------------------------

def test_cell_rule_flags_injected_drift():
    frames = frames_from_capture(CAPTURE)
    clean = cell_points(frames, transport="usb")
    drifted = cell_points(augment.cell_drift(frames, cell=7, total_mv=20, at_s=30, ramp_s=0), transport="usb")
    rule = RobustZCellRule()
    found = [f for f in rule.detect(drifted, {"chassis_id": "BK26-0146"}) if f.label == "7"]
    assert found and all(f.data_source == "augmented" for f in found)
    assert any(f.severity == "anomaly" and f.extra["consecutive"] >= 3 for f in found)
    for f in rule.detect(clean, {}) + found:
        assert_well_formed(f)
        assert f.kind == "ml_battery_cell_outlier" and abs(f.score) > 3


def test_cell_rule_consecutive_count():
    pts = pd.DataFrame([{"session_id": 1, "snapshot": s, "time": f"t{s}", "cell": 4, "dev_mv": 9.0,
                         "robust_z": z, "transport": "usb", "data_source": "real"}
                        for s, z in enumerate([4, 4, 0, 4, 4, 4])])
    found = RobustZCellRule().detect(pts, {})
    assert [f.extra["consecutive"] for f in found] == [1, 2, 1, 2, 3]
    assert [f.severity for f in found] == ["advisory"] * 4 + ["anomaly"]


# ---- remaining time ----------------------------------------------------------------------------

def test_remaining_target_time():
    ref = json.loads(REFERENCE.read_text(encoding="utf-8"))
    assert remaining_target_time(ref, "BAKO-B1", [])["remaining_min"] == 690  # 17 ops of the draft route
    ev = [{"type": "operation_end", "operation": "P0-CHASSIS-SCAN"},
          {"type": "operation_start", "operation": "P0-FRAME-CHECK"}]
    r = remaining_target_time(ref, "BAKO-B1", ev)
    assert r["remaining_min"] == 680 and "P0-FRAME-CHECK" in r["remaining_ops"]


def test_remaining_time_finding_on_team_session(team_env):
    ref = json.loads(REFERENCE.read_text(encoding="utf-8"))
    with TeamDB.open(team_env.db_path) as db:
        session = db.sessions()[0]
        events = db.events_after(0, session_id=session["session_id"])
    f = remaining_time_finding(ref, session, events, now="2026-11-23T09:03:00+00:00")
    assert_well_formed(f)
    ended = {e["operation"] for e in events if e["type"] in ("operation_end", "confirmation")}
    assert "P3-BMS-CONNECT" in ended               # the fixture finished it
    targets = {"P3-BMS-CONNECT": 15, "P3-BATT-CHECK": 10}
    assert f.score == 690 - sum(targets[op] for op in ended)  # a manual_check does not finish an operation
    assert f.module == "ML-C1" and f.extra["unit"] == "min"


# ---- confound guard ----------------------------------------------------------------------------

def test_confound_guard_refuses_one_transport():
    data = link_sessions(per_label=1, seed=3)
    with pytest.raises(evaluate.ConfoundError, match="ok only over usb"):
        evaluate.evaluate_classifier("T", data, LinkRuleClassifier, MajorityBaseline, FEATS, MODEL_CLASSES,
                                     MODEL_CLASSES, "rule", "majority", n_boot=10)


def test_confound_guard_accepts_both_transports():
    df = pd.DataFrame({"label": ["ok", "ok", "termination", "termination", "offline"],
                       "transport": ["usb", "wifi", "usb", "wifi", "usb"]})
    assert evaluate.confound_guard(df, MODEL_CLASSES) == {}   # offline is a rule class: not checked
    df.loc[3, "transport"] = "usb"
    assert evaluate.confounded_classes(df, MODEL_CLASSES) == {"termination": ["usb"]}


# ---- harness end to end --------------------------------------------------------------------------

@pytest.fixture(scope="module")
def result():
    data = link_sessions(per_label=2, seed=5)
    r = evaluate.evaluate_classifier("ML-A1-rule", data, LinkRuleClassifier, MajorityBaseline, FEATS,
                                     MODEL_CLASSES, MODEL_CLASSES, "rules.link_rule_classifier", "majority class",
                                     allow_confounded=True, n_boot=200, seed=5)
    return data, r


def test_harness_result(result):
    data, r = result
    n_sessions = data["session_key"].nunique()
    assert r["folds"] == n_sessions == 11
    assert r["counts"]["test"]["sessions"] == {"augmented": 10, "real": 1}
    assert r["counts"]["test"]["windows"]["real"] == 59
    assert r["bootstrap"]["unit"] == "session"
    lo, hi = r["model"]["ci95"]
    assert lo <= r["model"]["value"] <= hi
    assert r["confounded"] == {"ok": ["usb"], "termination": ["usb"], "intermittent": ["usb"]}


def test_harness_writes_report_and_registry(result, tmp_path):
    data, r = result
    js, md = evaluate.write_report(r, tmp_path / "eval")
    assert json.loads(js.read_text())["module"] == "ML-A1-rule"
    text = md.read_text()
    assert "cannot be promoted" in text and "not a BAKO field result" in text
    reg_path = tmp_path / "registry.json"
    e = registry.register("ML-A1-rule", r, version="rule-1", seed=5, data=data, path=reg_path)
    saved = json.loads(reg_path.read_text())["ML-A1-rule"]
    assert saved == json.loads(json.dumps(e))
    for key in ("version", "trained_at", "seed", "data_hash", "sessions", "samples", "transport", "gateways",
                "firmware", "metrics", "baseline", "improvement_ci95", "beats_baseline", "promoted"):
        assert key in saved
    assert saved["samples"]["real"] == 59 and saved["transport"]["wifi"] == 0
    assert saved["promoted"] is False  # confounded results are never promoted
    assert saved["data_hash"] == registry.data_hash(data)


def test_real_only_test_set():
    data = link_sessions(per_label=1, seed=9)
    r = evaluate.evaluate_classifier("T", data, LinkRuleClassifier, MajorityBaseline, FEATS, MODEL_CLASSES,
                                     MODEL_CLASSES, "rule", "majority", test_sources=("real",),
                                     allow_confounded=True, n_boot=50)
    assert r["folds"] == 1 and r["counts"]["test"]["windows"] == {"real": 59}
    assert r["bootstrap"]["unit"] == "window"  # one test session: the interval is by window, and says so


def test_loso_never_mixes_a_session():
    g = pd.Series(["a", "a", "b", "c", "c", "c"])
    for key, train, test in evaluate.loso_splits(g):
        assert set(g[test]) == {key} and key not in set(g[train])


@pytest.mark.parametrize("ci,confounded,expected", [
    ([0.01, 0.2], {}, True), ([0.0, 0.2], {}, False), ([-0.1, 0.2], {}, False), ([0.1, 0.2], {"ok": ["usb"]}, False)])
def test_promotion_rule(ci, confounded, expected):
    assert registry.is_promotable({"improvement_ci95": ci, "confounded": confounded}) is expected
