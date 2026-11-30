"""M1: each augmentation produces the expected feature change, and is tagged 'augmented'."""

from __future__ import annotations

import pytest

from ml.data import augment
from ml.data.label_real import frames_from_capture
from ml.features.battery import cell_points, consistency_features
from ml.features.can_windows import window_features

from .conftest import CAPTURE


@pytest.fixture(scope="module")
def frames():
    return frames_from_capture(CAPTURE, session_id=1, gateway_id="esp32-bms-001")


@pytest.fixture(scope="module")
def base(frames):
    return window_features(frames, 10, 2, transport="usb")


def _at(w, start_s):
    """The window starting start_s seconds after the first frame."""
    return w.iloc[int(start_s // 2)]


def test_inputs_not_modified(frames):
    before = frames.copy()
    augment.drop_frames(frames, 0.5)
    augment.insert_silence(frames, 10, 5)
    augment.repeat_storm(frames, 10, 5)
    augment.cell_drift(frames, 7, 20)
    assert frames.equals(before) and "data_source" not in frames


def test_drop_lowers_capture_rate(frames, base):
    out = augment.drop_frames(frames, 0.10, seed=1)
    w = window_features(out, 10, 2, transport="usb")
    assert len(frames) - len(out) == round(0.10 * len(frames))  # exact count
    assert w["capture_rate"].mean() == pytest.approx(base["capture_rate"].mean() * 0.9, abs=0.02)
    assert w["capture_rate"].mean() == pytest.approx(len(out) / len(frames), abs=0.01)
    assert (w["data_source"] == "augmented").all() and (w["transport"] == "usb").all()


def test_drop_rate_curve_is_monotonic(frames):
    rates = [window_features(augment.drop_frames(frames, r, seed=3), 10, 2)["capture_rate"].mean()
             for r in (0.0, 0.05, 0.08, 0.2)]
    assert rates == sorted(rates, reverse=True)
    assert rates[2] == pytest.approx(0.92, abs=0.01)  # the "92 % capture" case used in M3


def test_silence_sets_longest_silence(frames, base):
    out = augment.insert_silence(frames, at_s=40, duration_s=5)
    w = window_features(out, 10, 2)
    assert (base["longest_silence_s"] == 0).all()
    assert _at(w, 36)["longest_silence_s"] == 5      # window [36, 46) holds the whole silence
    assert _at(w, 40)["longest_silence_s"] == 5
    assert _at(w, 20)["longest_silence_s"] == 0      # far before: unchanged
    assert _at(w, 60)["longest_silence_s"] == 0      # far after: unchanged
    assert _at(w, 36)["capture_rate"] == pytest.approx(0.5, abs=0.01)
    assert set(out["data_source"]) == {"augmented"}


def test_repeat_storm_raises_repeat_ratio(frames, base):
    out = augment.repeat_storm(frames, at_s=60, duration_s=5, period_ms=5)
    w = window_features(out, 10, 2)
    assert (base["repeat_ratio"] == 0).all()
    r = _at(w, 60)
    assert r["repeat_ratio"] > 0.85                  # 999 repeats among about 1,125 frames
    assert r["rate_cells"] == pytest.approx(0.5, abs=0.1)  # cell frames stop during the storm
    assert _at(w, 20)["repeat_ratio"] == 0
    assert "repeat storm" in out["augment"].iloc[0]


def test_cell_drift_step(frames):
    base = cell_points(frames).set_index(["snapshot", "cell"])
    out = augment.cell_drift(frames, cell=7, total_mv=20, at_s=30, ramp_s=0)
    pts = cell_points(out).set_index(["snapshot", "cell"])
    t0 = frames["t"].iloc[0]
    for (snap, cell), row in pts.iterrows():
        delta = row["mv"] - base.loc[(snap, cell), "mv"]
        moved = cell == 7 and row["t"] - t0 >= 30 + 2.5  # the snapshot after the first drifted frame
        if cell != 7 or row["t"] - t0 < 30:
            assert delta == 0
        elif moved:
            assert delta == 20
    late = pts.xs(7, level="cell")
    assert late["robust_z"].iloc[-1] > base.xs(7, level="cell")["robust_z"].iloc[-1] + 5
    assert set(pts["data_source"]) == {"augmented"}


def test_cell_drift_ramp_shows_in_slope(frames):
    base = cell_points(frames)
    out = augment.cell_drift(frames, cell=13, total_mv=50, at_s=0, ramp_s=120)
    pts = cell_points(out)
    mid = len(pts["snapshot"].unique()) // 2
    b = base[(base.cell == 13) & (base.snapshot == mid)]["drift_slope_mv_s"].iloc[0]
    a = pts[(pts.cell == 13) & (pts.snapshot == mid)]["drift_slope_mv_s"].iloc[0]
    assert a - b == pytest.approx(50 / 120, rel=0.05)   # +0.42 mV/s on the slope


def test_cell_drift_moves_consistency_spread(frames):
    c0 = consistency_features(frames)
    c1 = consistency_features(augment.cell_drift(frames, cell=19, total_mv=-40, ramp_s=0))
    assert c1["cell_spread_mv"] >= c0["cell_spread_mv"] + 30
    assert c1["data_source"] == "augmented"


def test_cell_drift_rejects_padding_slot(frames):
    with pytest.raises(ValueError):
        augment.cell_drift(frames, cell=20, total_mv=5)


def test_chained_augments_keep_history(frames):
    out = augment.cell_drift(augment.drop_frames(frames, 0.05, seed=2), cell=3, total_mv=10)
    assert out["augment"].iloc[0].startswith("drop") and "cell 3 drift" in out["augment"].iloc[0]
