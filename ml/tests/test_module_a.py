"""M3: ML-A1 link state and ML-A2 change points."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ml.data import augment
from ml.data.label_real import frames_from_capture
from ml.data.link_dataset import link_sessions
from ml.features.can_windows import window_features
from ml.models.base import Finding
from ml.models.change_points import ChangePointDetector, Cusum, operation_at
from ml.models.link_state import FEATURES, LinkStateModel
from ml.models.rules import LinkRuleClassifier
from ml.pipeline import evaluate, registry, train

from .conftest import CAPTURE


@pytest.fixture(scope="module")
def frames():
    return frames_from_capture(CAPTURE, session_id=3)


@pytest.fixture(scope="module")
def data():
    d = link_sessions(per_label=2, seed=11)
    return d[d["label"].notna()].reset_index(drop=True)


@pytest.fixture(scope="module")
def model(data):
    m = LinkStateModel(seed=1)
    m.fit(data[FEATURES], data["label"])
    return m


# ---- ML-A1 -----------------------------------------------------------------------------------

def test_rule_classes_stay_rules(model):
    X = pd.DataFrame([{"capture_rate": 0.0, "rate_pack": 0, "rate_extremes": 0, "rate_temps": 0, "rate_cells": 0,
                       "repeat_ratio": 0, "longest_silence_s": 10, "types_present": 0, "phase": 3},
                      {"capture_rate": 8.0, "rate_pack": 80, "rate_extremes": 0, "rate_temps": 0, "rate_cells": 0,
                       "repeat_ratio": 0.99, "longest_silence_s": 0, "types_present": 1, "phase": 3}])
    assert list(model.predict(X)) == ["offline", "no_ack"]


def test_model_on_real_capture_is_ok(model, frames):
    w = window_features(frames, transport="usb")
    assert set(model.predict(w)) == {"ok"}
    found = model.detect(w, {"chassis_id": "BK26-0146"})
    assert all(f.kind == "ml_can_link_novelty" for f in found)  # nothing but at most a few novelty advisories
    assert len(found) <= 3


def test_sustained_loss_becomes_anomaly_after_30s(model, frames):
    w = window_features(augment.drop_frames(frames, 0.10, seed=4), transport="usb")
    found = [f for f in model.detect(w, {"chassis_id": "BK26-0146"}) if f.label == "termination"]
    assert found, "a steady 10 % loss is classed as termination"
    for f in found:
        assert isinstance(f, Finding) and f.decided_by == "model" and f.data_source == "augmented"
        assert f.score >= 0.8 and f.model_version == model.version
        assert f.severity == ("anomaly" if f.extra["held_s"] >= 30 else "advisory")
    assert any(f.severity == "anomaly" for f in found)
    assert found[0].severity == "advisory"  # not sustained yet at the first window


def test_novelty_flags_unseen_pattern(model):
    odd = pd.DataFrame([{"capture_rate": 1.0, "rate_pack": 2.0, "rate_extremes": 0.0, "rate_temps": 1.0,
                         "rate_cells": 1.0, "repeat_ratio": 0.0, "longest_silence_s": 0, "types_present": 8,
                         "phase": 3, "window_start": "a", "window_end": "b", "t_start": 0.0}])
    found = model.detect(odd, {})
    assert [f.kind for f in found] in (["ml_can_link_novelty"], ["ml_can_link_termination"],
                                       ["ml_can_link_intermittent"])
    assert model.novelty(odd)[0]


def test_save_load(model, tmp_path, data):
    model.save(str(tmp_path / "a1.joblib"))
    again = LinkStateModel.load(str(tmp_path / "a1.joblib"))
    assert (again.predict(data[FEATURES]) == model.predict(data[FEATURES])).all()


def test_ml_a1_training_refused_when_confounded(tmp_path):
    with pytest.raises(evaluate.ConfoundError):
        train.train_link_state(per_label=1, n_boot=20, out_dir=tmp_path, registry_path=tmp_path / "r.json")


def test_ml_a1_evaluated_against_rule(tmp_path):
    out = train.train_link_state(per_label=2, n_boot=200, allow_confounded=True, out_dir=tmp_path,
                                 registry_path=tmp_path / "r.json")
    real, sens, entry = out["real"], out["sensitivity"], out["entry"]
    # tested on real windows only, against the rule classifier, with intervals
    assert real["baseline"]["name"] == "rules.link_rule_classifier"
    assert real["counts"]["test"]["windows"] == {"real": 59} and real["classes_in_test"] == ["ok"]
    assert len(real["model"]["ci95"]) == 2 and len(real["improvement_ci95"]) == 2
    # the rule ships: no improvement on real data, and confounded anyway; recorded, not hidden
    assert entry["promoted"] is False and entry["confounded"]
    assert (tmp_path / "eval" / "ML-A1.md").exists() and (tmp_path / "ML-A1-0.1.0.joblib").exists()
    # counts on every result
    for r in (real, sens):
        assert r["counts"]["all"]["sessions"] and r["counts"]["all"]["windows"]
    assert sens["counts"]["test"]["sessions"]["augmented"] == 10
    saved = registry.load(tmp_path / "r.json")["ML-A1"]
    assert saved["samples"]["real"] == 59 and saved["sensitivity"]["counts"]


# ---- ML-A2 -----------------------------------------------------------------------------------

def test_cusum_unit():
    x = np.r_[np.ones(10), np.full(10, 0.92), np.ones(10)]
    assert Cusum().run(x) == [(10, 11)]                 # change at 10, alarm one step later, then latched
    assert Cusum().run(np.full(50, 0.985)) == []        # 1.5 % loss is within the slack
    up = Cusum(target=0.0, k=0.05, h=0.2, direction="up")
    assert up.run(np.r_[np.zeros(5), np.full(5, 0.9)]) == [(5, 5)]


@pytest.mark.parametrize("seed", range(5))
def test_sustained_drop_to_92_detected_within_30s(frames, seed):
    t0 = float(frames["t"].iloc[0])
    at = 30.0 + 8 * seed
    w = window_features(augment.drop_frames(frames, 0.08, seed=seed, at_s=at))
    alarms = [a for a in ChangePointDetector().online(w) if a["signal"] == "capture_rate"]
    assert len(alarms) == 1
    delay = alarms[0]["alarm_t"] - t0 - at
    assert 0 <= delay <= 30
    assert alarms[0]["after"] < 0.97


def test_no_false_alarm_on_healthy(frames):
    assert ChangePointDetector().online(window_features(frames)) == []          # real capture, 59 windows
    for seed in range(10):
        healthy = augment.drop_frames(frames, 0.01, seed=seed)
        assert ChangePointDetector().online(window_features(healthy)) == []


def test_repeat_storm_and_offline_segmentation(frames):
    w = window_features(augment.repeat_storm(frames, 50, 20))
    det = ChangePointDetector()
    assert [a["signal"] for a in det.online(w)] == ["repeat_ratio"]
    w = window_features(augment.drop_frames(frames, 0.3, seed=1, at_s=60))
    bkps = det.offline(w)
    assert bkps and any(abs((w["t_start"].iloc[b] - w["t_start"].iloc[0]) - 60) <= 12 for b in bkps)


def test_change_point_reports_operation_in_progress(frames):
    t0 = float(frames["t"].iloc[0])
    events = pd.DataFrame([
        {"t": t0 - 5, "type": "operation_start", "operation": "P3-BMS-CONNECT"},
        {"t": t0 + 1, "type": "operation_end", "operation": "P3-BMS-CONNECT"},
        {"t": t0 + 20, "type": "operation_start", "operation": "P4-DCDC"}])
    assert operation_at(events, t0 + 10) is None and operation_at(events, t0 + 50) == "P4-DCDC"
    w = window_features(augment.drop_frames(frames, 0.08, seed=2, at_s=40))
    found = ChangePointDetector().detect(w, {"events": events, "chassis_id": "BK26-0146", "session_id": 3})
    assert len(found) == 1
    f = found[0]
    assert f.kind == "ml_can_change_point" and f.severity == "advisory" and f.data_source == "augmented"
    assert f.extra["operation"] == "P4-DCDC" and "not cause" in f.extra["note"]


def test_ml_a2_evaluation_vs_team_rule(tmp_path):
    out = train.train_change_points(n_boot=200, out_dir=tmp_path, registry_path=tmp_path / "r.json",
                                    n_disturbed=4, n_healthy=2)
    r, entry = out["result"], out["entry"]
    assert r["model"]["value"] == 1.0                            # 4 of 4 sustained 92 % drops within 30 s
    assert r["delay_s"]["max"] <= 30
    assert r["false_alarms"]["real"]["alarms"] == 0
    assert r["baseline"]["name"].startswith("team gap rule")      # measured through the team's backend
    assert r["counts"]["all"]["sessions"] == {"real": 1, "augmented": 6}
    assert entry["promoted"] is False and "Q13" in entry["blocked"]


def test_rule_classifier_and_model_share_output_names(model, data):
    assert set(LinkRuleClassifier().predict(data[FEATURES])) <= {"ok", "termination", "intermittent", "no_ack",
                                                                   "offline"}
    assert set(model.predict(data[FEATURES])) <= {"ok", "termination", "intermittent", "no_ack", "offline"}
