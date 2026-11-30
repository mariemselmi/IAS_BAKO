"""M1: CAN window and battery features on the real capture, checked against hand-computed values.

Hand values are computed here straight from the log text with plain Python (no pandas,
no feature code), then compared with the features computed from the team DB that the
team's backend filled (fixture `team_env`).
"""

from __future__ import annotations

import math
import re
import statistics

import pytest

from ml.data import label_real
from ml.features.battery import cell_points, consistency_features, snapshots
from ml.features.can_windows import FEATURES, window_features
from ml.features.frames import load_frames, load_phase_events
from ml.io.mldb import MLDB
from ml.io.teamdb import TeamDB

from .conftest import CAPTURE

LINE = re.compile(r"\[(\d+)ms\]\s+ID:\s+0x([0-9A-Fa-f]+)\s+DLC:\s+\d+\s+Data:\s+([0-9A-Fa-f ]+)")
BATTERY = {0x18FF28F4: 100, 0x18FE28F4: 100, 0x18C828F4: 2500, 0x18C928F4: 2500, 0x18CA28F4: 2500,
           0x18CB28F4: 2500, 0x18CC28F4: 2500, 0x18B428F4: 500, 0x18FFE5F4: 1000}
CELLS = (0x18C828F4, 0x18C928F4, 0x18CA28F4, 0x18CB28F4, 0x18CC28F4)


def raw_log():
    out = []
    for line in CAPTURE.read_text().splitlines():
        m = LINE.search(line)
        if m:
            out.append((int(m.group(1)), int(m.group(2), 16) & 0x1FFFFFFF, m.group(3).split()))
    return out


def hand_window(log, k, window_ms=10_000, step_ms=2_000):
    """Window k by hand: [first + k*step, first + k*step + window)."""
    t0 = log[0][0] + k * step_ms
    inside = [(t, cid, d) for t, cid, d in log if t0 <= t < t0 + window_ms]
    count = {cid: sum(1 for _, c, _ in inside if c == cid) for cid in BATTERY}
    expected = {cid: window_ms / p for cid, p in BATTERY.items()}
    times = [t0] + [t for t, _, _ in inside] + [t0 + window_ms]
    repeats = 0
    for i, (t, cid, d) in enumerate(log):
        if t0 <= t < t0 + window_ms and i > 0 and log[i - 1][1] == cid and log[i - 1][2] == d:
            repeats += 1
    return {
        "n": len(inside),
        "capture_rate": sum(count.values()) / sum(expected.values()),
        "rate_pack": count[0x18FF28F4] / 100,
        "rate_extremes": count[0x18FE28F4] / 100,
        "rate_temps": count[0x18B428F4] / 20,
        "rate_cells": sum(count[c] for c in CELLS) / 20,
        "repeat_ratio": repeats / len(inside),
        "longest_silence_s": math.floor(max(b - a for a, b in zip(times, times[1:], strict=False)) / 1000),
        "types_present": sum(1 for v in count.values() if v),
    }


@pytest.fixture(scope="module")
def team_windows(team_env):
    with TeamDB.open(team_env.db_path) as db:
        frames = load_frames(db, team_env.session_id)
        phases = load_phase_events(db, team_env.session_id)
        session = db.sessions()[0]
        labelled = label_real.label_session(db, session, label_real.load_labels())
    return frames, window_features(frames, 10, 2, phases), labelled


# ---- CAN windows ------------------------------------------------------------------------------

def test_window_count(team_windows):
    frames, w, _ = team_windows
    log = raw_log()
    span_s = (log[-1][0] - log[0][0]) / 1000
    assert len(frames) == len(log) == 3197
    assert len(w) == math.floor((span_s - 10) / 2) + 1 == 59


@pytest.mark.parametrize("k", [0, 17, 30, 58])
def test_known_windows_match_hand_values(team_windows, k):
    _, w, _ = team_windows
    hand = hand_window(raw_log(), k)
    row = w.iloc[k]
    assert row["n_frames"] == hand["n"]
    for key in ("capture_rate", "rate_pack", "rate_extremes", "rate_temps", "rate_cells", "repeat_ratio"):
        assert row[key] == pytest.approx(hand[key], abs=1e-9), key
    assert row["longest_silence_s"] == hand["longest_silence_s"]
    assert row["types_present"] == hand["types_present"] == 9


def test_phase_from_session_events(team_windows):
    _, w, _ = team_windows
    assert set(w["phase"]) == {3}  # fixture moved the session to phase 3 before P3-BMS-CONNECT


def test_no_jitter_by_default(team_windows):
    _, w, _ = team_windows
    assert "jitter_ms" not in w.columns  # off until R1
    assert set(FEATURES) <= set(w.columns)


def test_window_hand_case_with_gap():
    """A small hand-made session: 3 s with no frames gives longest silence 3 and a lower capture rate."""
    import pandas as pd

    rows = []
    t = 0.0
    while t <= 10.0:  # the frame at 10.0 closes the window (only full windows count) but is outside it
        if not 4.0 <= t < 7.0:
            rows.append((1, "gw", "", 1000.0 + t, 0x18FF28F4, f"{int(t * 10):016X}"))
        t = round(t + 0.1, 3)
    df = pd.DataFrame(rows, columns=["session_id", "gateway_id", "server_time", "t", "can_id", "data"])
    w = window_features(df, 10, 2)
    assert len(w) == 1
    r = w.iloc[0]
    assert r["n_frames"] == 70 and r["rate_pack"] == pytest.approx(0.70)
    assert r["capture_rate"] == pytest.approx(70 / 250)
    assert r["longest_silence_s"] == 3.0
    assert r["types_present"] == 1 and r["repeat_ratio"] == 0


# ---- labels -----------------------------------------------------------------------------------

def test_labels_and_tags_on_every_window(team_windows):
    _, _, labelled = team_windows
    assert len(labelled) == 59
    assert set(labelled["transport"]) == {"usb"}
    assert set(labelled["data_source"]) == {"real"}
    assert set(labelled["label"]) == {"ok"}
    assert set(labelled["capture_key"]) == {"iss-capture"}


def test_unknown_session_gets_no_label():
    e = label_real.match({"chassis_id": "BK-UNKNOWN"}, label_real.load_labels())
    assert e["label"] is None and e["transport"] == "none" and e["data_source"] == "real"


def test_wifi_session_label_is_unconfirmed():
    wifi = next(e for e in label_real.load_labels() if e["transport"] == "wifi")
    assert wifi["label"] == "degraded_unconfirmed" and "unconfirmed" in wifi["notes"]


def test_capture_file_path_gives_same_features(team_windows):
    """Windows straight from the log file equal the ones built through the backend."""
    _, w, _ = team_windows
    direct = label_real.label_capture("iss-capture")
    cols = ["n_frames", "capture_rate", "repeat_ratio", "longest_silence_s", "types_present"]
    assert direct[cols].equals(w[cols])


@pytest.mark.parametrize("key", ["car-usb-live", "car-wifi"])
def test_car_captures(key):
    e = next(x for x in label_real.load_labels() if x["key"] == key)
    if not e["available"]:
        pytest.skip(f"{key}: capture not in the repository yet (request R4 open)")
    w = label_real.label_capture(key)
    assert set(w["transport"]) == {e["transport"]}


def test_store_windows(team_windows, tmp_path):
    _, _, labelled = team_windows
    db = MLDB(tmp_path / "ml.db")
    assert label_real.store_windows(db, labelled) == 59
    label_real.store_windows(db, labelled)  # idempotent
    rows = db.all("SELECT transport, data_source, label FROM windows")
    assert len(rows) == 59
    assert all(r["transport"] == "usb" and r["data_source"] == "real" for r in rows)
    db.close()


# ---- battery ----------------------------------------------------------------------------------

def hand_snapshot(log, n):
    """Cells of the n-th complete cycle of the 5 cell frames, by hand."""
    latest, seen, count = {}, set(), 0
    first = {0x18C828F4: 1, 0x18C928F4: 5, 0x18CA28F4: 9, 0x18CB28F4: 13, 0x18CC28F4: 17}
    for _, cid, d in log:
        if cid not in first:
            continue
        b = [int(x, 16) for x in d]
        for i in range(4):
            mv = b[2 * i] * 256 + b[2 * i + 1]
            if mv:
                latest[first[cid] + i] = mv
        seen.add(cid)
        if len(seen) == 5:
            if count == n:
                return dict(latest)
            count += 1
            seen = set()
    raise IndexError(n)


@pytest.fixture(scope="module")
def points(team_windows):
    frames, _, _ = team_windows
    return cell_points(frames, transport="usb")


def test_snapshot_count(team_windows, points):
    frames, _, _ = team_windows
    assert len(snapshots(frames)) == 51
    assert points["cell"].nunique() == 19 and len(points) == 51 * 19


@pytest.mark.parametrize("n", [0, 10, 50])
def test_snapshot_points_match_hand_values(points, n):
    cells = hand_snapshot(raw_log(), n)
    vals = list(cells.values())
    med = statistics.median(vals)
    mad = max(statistics.median(abs(v - med) for v in vals), 1.0)
    p = points[points["snapshot"] == n].set_index("cell")
    for cell, mv in cells.items():
        assert p.loc[cell, "mv"] == mv
        assert p.loc[cell, "dev_mv"] == mv - med
        assert p.loc[cell, "robust_z"] == pytest.approx(0.6745 * (mv - med) / mad)
        assert p.loc[cell, "rank"] == sum(v < mv for v in vals) + (sum(v == mv for v in vals) + 1) / 2
    if n > 0:
        prev = hand_snapshot(raw_log(), n - 1)
        assert all(p.loc[c, "change_mv"] == cells[c] - prev[c] for c in cells)


def test_drift_slope_hand_value(points):
    """Slope of dev_mv over the last 8 snapshots for cell 13 at snapshot 20, by hand."""
    pts = points[(points["cell"] == 13) & points["snapshot"].between(13, 20)]
    t, d = list(pts["t"]), list(pts["dev_mv"])
    tm, dm = sum(t) / len(t), sum(d) / len(d)
    slope = sum((a - tm) * (b - dm) for a, b in zip(t, d, strict=True)) / sum((a - tm) ** 2 for a in t)
    got = points[(points["cell"] == 13) & (points["snapshot"] == 20)]["drift_slope_mv_s"].iloc[0]
    assert got == pytest.approx(slope)
    assert points[points["snapshot"] < 2]["drift_slope_mv_s"].isna().all()


def test_consistency_features(team_windows):
    frames, _, _ = team_windows
    c = consistency_features(frames, transport="usb")
    log = raw_log()
    spreads = []
    for n in range(51):
        v = hand_snapshot(log, n).values()
        spreads.append(max(v) - min(v))
    assert c["cell_count"] == 19 and c["n_snapshots"] == 51
    assert c["cell_spread_mv"] == statistics.median(spreads)
    assert c["fault_level"] == 0 and c["error_code"] == 0
    assert c["status_flags"] == 0x3B  # ISS capture, charging
    assert abs(c["pack_minus_cells_v"]) < 1.0
    assert c["transport"] == "usb" and c["data_source"] == "real"


def test_every_point_tagged(points):
    assert set(points["data_source"]) == {"real"} and set(points["transport"]) == {"usb"}
