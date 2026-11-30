"""M5: every finding kind renders in English and French; every number in a sentence comes
from the finding; SHAP fills shap_top for the tree models."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

import pytest

from ml.data import augment
from ml.data.label_real import frames_from_capture
from ml.data.link_dataset import link_sessions
from ml.explain.templates import KINDS, TEMPLATES, render
from ml.features.battery import cell_points
from ml.features.can_windows import window_features
from ml.models.base import Finding
from ml.models.cell_outliers import CellOutlierModel
from ml.models.link_state import FEATURES, LinkStateModel

from .conftest import CAPTURE

T0, T1 = "2026-11-23T09:41:07.000+00:00", "2026-11-23T09:41:17.000+00:00"
LINK = {"capture_rate": 0.8937, "longest_silence_s": 3.0, "repeat_ratio": 0.0, "rate_cells": 0.85}


def F(kind, **kw):
    base = dict(module="ML-A1", kind=kind, session_id=12, chassis_id="BK26-0146", window_start=T0, window_end=T1,
                score=0.93, label=None, severity="advisory")
    base.update(kw)
    return Finding(**base)


SAMPLES = {
    "ml_can_link_offline": F("ml_can_link_offline", decided_by="rule", score=1.0, label="offline",
                             extra={**LINK, "capture_rate": 0.0, "longest_silence_s": 12.0}),
    "ml_can_link_no_ack": F("ml_can_link_no_ack", decided_by="rule", score=1.0, label="no_ack",
                            extra={**LINK, "repeat_ratio": 0.97, "rate_cells": 0.05}),
    "ml_can_link_termination": F("ml_can_link_termination", label="termination", extra={**LINK, "held_s": 34.0},
                                 shap_top=[("capture_rate", 0.8937, 2.31), ("rate_pack", 0.88, 0.7)]),
    "ml_can_link_intermittent": F("ml_can_link_intermittent", decided_by="rule", score=1.0, label="intermittent",
                                  extra={**LINK, "capture_rate": 0.71, "longest_silence_s": 4.0}),
    "ml_can_link_novelty": F("ml_can_link_novelty", score=-0.71, label="novelty", extra=LINK,
                             shap_top=[("rate_extremes", 0.0, 0.42)]),
    "ml_can_change_point": F("ml_can_change_point", module="ML-A2", label="capture_rate", score=-0.075,
                             extra={"signal": "capture_rate", "before": 0.998, "after": 0.923,
                                    "change_time": "2026-11-23T09:42:00.000+00:00", "operation": "P4-DCDC"}),
    "ml_battery_cell_outlier": F("ml_battery_cell_outlier", module="ML-B1", decided_by="rule", score=-4.1,
                                 label="7", extra={"dev_mv": -38.0, "robust_z": -4.1, "consecutive": 3}),
    "ml_battery_inconsistent": F("ml_battery_inconsistent", module="ML-B2", decided_by="rule", score=5.0,
                                 label="5/6", extra={"in_band": 5, "of": 6, "origins": ["provisional"],
                                                     "out_of_band": [{"feature": "cell_spread_mv", "value": 45.0,
                                                                      "min": 0.0, "max": 6.0,
                                                                      "origin": "provisional"}]}),
    "ml_battery_consistent": F("ml_battery_consistent", module="ML-B2", decided_by="rule", score=6.0, label="6/6",
                               severity="info", extra={"in_band": 6, "of": 6, "origins": ["provisional"],
                                                       "out_of_band": []}),
    "ml_remaining_time": F("ml_remaining_time", module="ML-C1", decided_by="rule", score=675.0, severity="info",
                           extra={"remaining_ops": ["P4-DCDC", "P4-MPPT", "P5-BODY"], "method": "sum of target times"}),
    "ml_rework_risk": F("ml_rework_risk", module="ML-C2", score=0.27, label="P2-HARNESS-CONT",
                        data_source="synthetic", extra={"source": "simulated"}),
    "ml_fix_suggestion": F("ml_fix_suggestion", module="ML-D", decided_by="rule", score=1.0,
                           label="ml_can_link_intermittent", extra={"fixes": ["RESEAT_CONNECTOR"], "n_cases": 0}),
}

NUM = re.compile(r"-?\d+(?:[.,]\d+)?")
FORBIDDEN = ("terminator", "connector", "loose", "cable", "wiring", "broken", "faulty", "connecteur", "câble",
             "desserré", "bouchon", "résistance de fin")


def numbers_from(f: Finding, offset_h: int = 1) -> set[str]:
    """Every number the finding holds, in the forms a sentence may show it (x, 100x, |x|, 0/1/3 digits)."""
    raw: list[float] = [f.score]

    def walk(v):
        if isinstance(v, bool):
            return
        if isinstance(v, (int, float)):
            raw.append(float(v))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
            raw.append(float(len(v)))
        elif isinstance(v, str):
            for m in NUM.findall(v):
                raw.append(float(m.replace(",", ".")))
            try:
                dt = datetime.fromisoformat(v.replace("Z", "+00:00")) + timedelta(hours=offset_h)
                raw.extend([dt.hour, dt.minute, dt.second])
            except ValueError:
                pass

    walk(f.extra)
    walk(f.shap_top)
    walk(f.label or "")
    walk(f.window_start)
    out = set()
    for x in raw:
        for y in (x, 100 * x, abs(x), abs(100 * x)):
            for d in (0, 1, 3):
                s = f"{y:.{d}f}"
                out |= {s, s.rstrip("0").rstrip("."), f"{int(round(y)):02d}"}
    return out


def test_every_kind_has_en_and_fr():
    assert set(KINDS) == set(SAMPLES)          # the samples enumerate every kind
    for kind in KINDS:
        assert set(TEMPLATES[kind]) == {"en", "fr"}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("lang", ["en", "fr"])
def test_renders_and_numbers_come_from_finding(kind, lang):
    f = SAMPLES[kind]
    s = render(f, lang)
    assert s and "{" not in s and "}" not in s
    allowed = numbers_from(f)
    for n in NUM.findall(s):
        assert n.replace(",", ".") in allowed, f"{n!r} in {s!r} does not come from the finding"
    low = s.lower()
    if kind != "ml_fix_suggestion":  # a fix suggestion names technicians' fixes by design, not a cause
        assert not any(w in low for w in FORBIDDEN), s
    assert "—" not in s   # no em dashes


def test_sentence_follows_the_finding():
    f = SAMPLES["ml_battery_cell_outlier"]
    assert "cell 7 is 38 mV below the pack median, 4.1 robust deviations" in render(f)
    g = Finding(**{**f.__dict__, "label": "12", "extra": {"dev_mv": 22.0, "robust_z": 6.25}})
    s = render(g)
    assert "cell 12 is 22 mV above" in s and "6.2" in s
    assert "cellule 12 est 22 mV au-dessus" in render(g, "fr")


def test_link_sentences_quote_values():
    s = render(SAMPLES["ml_can_link_termination"])
    assert "capture 89.4 %" in s and "The model gives 93 %" in s and "cause not confirmed" in s
    assert "Main factors: capture rate 0.894" in s
    assert "10:41:07" in s                      # plant time, UTC+1
    assert "capture 89,4 %" in render(SAMPLES["ml_can_link_termination"], "fr")
    assert "while P4-DCDC was in progress" in render(SAMPLES["ml_can_change_point"])
    assert "not cause" in render(SAMPLES["ml_can_change_point"])


def test_unknown_kind_raises():
    with pytest.raises(KeyError):
        render(F("ml_something_new"))


# ---- real findings from the models -------------------------------------------------------------

def test_real_model_findings_render_with_shap():
    data = link_sessions(per_label=2, seed=11)
    data = data[data["label"].notna()]
    m = LinkStateModel(seed=1)
    m.fit(data[FEATURES], data["label"])
    w = window_features(augment.drop_frames(frames_from_capture(CAPTURE), 0.10, seed=4), transport="usb")
    found = m.explain(w, m.detect(w, {"chassis_id": "BK26-0146"}))
    model_found = [f for f in found if f.decided_by == "model"]
    assert model_found
    for f in model_found:
        assert 1 <= len(f.shap_top) <= 3
        name, value, contrib = f.shap_top[0]
        assert name in FEATURES and isinstance(value, float) and isinstance(contrib, float)
        assert abs(contrib) >= abs(f.shap_top[-1][2])            # sorted by |SHAP|
        for lang in ("en", "fr"):
            s = render(f, lang)
            for n in NUM.findall(s):
                assert n.replace(",", ".") in numbers_from(f), (n, s)


def test_cell_forest_shap():
    frames = frames_from_capture(CAPTURE)
    m = CellOutlierModel(seed=1)
    m.fit(cell_points(frames))
    pts = cell_points(augment.cell_drift(frames, cell=10, total_mv=50, at_s=20, ramp_s=30))
    found = m.explain(pts, m.detect(pts, {}))
    assert found and all(len(f.shap_top) == 3 for f in found)
    top = [f for f in found if f.label == "10"][-1]
    assert top.shap_top[0][0] in ("dev_mv", "robust_z", "change_mv", "drift_slope_mv_s")
    assert top.shap_top[0][2] > 0                                  # pushes toward "unusual"
    assert "cell 10 is" in render(top)
