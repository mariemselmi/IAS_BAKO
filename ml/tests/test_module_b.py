"""M4: ML-B1 cell outliers and ML-B2 consistency."""

from __future__ import annotations

import copy
import json

import pytest

from ml.data import augment
from ml.data.label_real import frames_from_capture
from ml.features.battery import cell_points, consistency_features
from ml.features.frames import load_frames
from ml.io.mldb import MLDB
from ml.io.teamdb import TeamDB
from ml.models.cell_outliers import CellOutlierModel
from ml.models.consistency import BANDS, ConsistencyCheck, check, load_bands, provisional_bands, store
from ml.pipeline.eval_cell_outliers import evaluate_cell_outliers, registry_entry, to_markdown

from .conftest import CAPTURE


@pytest.fixture(scope="module")
def frames():
    return frames_from_capture(CAPTURE, session_id=4)


@pytest.fixture(scope="module")
def real_points(frames):
    return cell_points(frames, transport="usb")


# ---- ML-B1 -----------------------------------------------------------------------------------

def test_forest_false_positive_rate_on_real(real_points):
    m = CellOutlierModel(seed=1)
    m.fit(real_points)
    assert m.flags(real_points).mean() <= 0.01  # at most 1 % of 969 untouched real points


def test_forest_flags_large_drift_and_findings(real_points, frames):
    m = CellOutlierModel(seed=1)
    m.fit(real_points)
    pts = cell_points(augment.cell_drift(frames, cell=10, total_mv=50, at_s=20, ramp_s=30))
    found = [f for f in m.detect(pts, {"chassis_id": "BK26-0146"}) if f.label == "10"]
    assert found and found[0].decided_by == "model" and found[0].data_source == "augmented"
    assert any(f.severity == "anomaly" and f.extra["consecutive"] >= 3 for f in found)


def test_drift_sensitivity_model_vs_z():
    r = evaluate_cell_outliers(magnitudes=(5, 20, 50), cells=(1, 10, 19))
    op = r["operating_point"]["false_positive_rate"]
    assert op["model"] <= 0.01 and op["z"] <= 0.01        # same <= 1 % operating point
    assert r["counts"]["real_points"] == 969 and r["counts"]["augmented_cases"] == 18
    by = {p["mv"]: p for p in r["per_magnitude"]}
    assert by[50]["z_rate"] == 1.0 and by[50]["model_rate"] == 1.0
    assert r["smallest_detected_mv"]["z"] is not None      # reported for both, whichever wins
    for p in r["per_magnitude"]:
        assert p["cases"] == 6
    md = to_markdown(r)
    assert "not field performance" in md and "Smallest drift detected" in md
    e = registry_entry(r)
    assert e["promoted"] is False and e["baseline"]["name"].startswith("robust z")


# ---- ML-B2 -----------------------------------------------------------------------------------

def test_bands_file_is_generated_and_provisional():
    b = load_bands()
    bands = b["BAKO-B1"]["bands"]
    assert set(bands) == {"cell_count", "cell_spread_mv", "temp_spread_c", "pack_minus_cells_v", "fault_level",
                          "error_code"}
    assert {v["origin"] for v in bands.values()} == {"provisional"}   # no BAKO tolerance yet (Q15)
    assert bands["cell_count"]["min"] == bands["cell_count"]["max"] == 19


def test_no_false_flag_on_reference_session(team_env):
    """The reference capture, ingested by the team's backend, is inside every band."""
    with TeamDB.open(team_env.db_path) as db:
        frames = load_frames(db, team_env.session_id)
    f = ConsistencyCheck().detect(consistency_features(frames, transport="usb"),
                                  {"model": "BAKO-B1", "chassis_id": "BK26-0146", "session_id": team_env.session_id})
    assert len(f) == 1 and f[0].kind == "ml_battery_consistent"
    assert f[0].extra["out_of_band"] == [] and f[0].extra["in_band"] == f[0].extra["of"] == 6
    assert f[0].severity == "info" and f[0].label == "6/6"


def test_provisional_band_never_gives_anomaly(frames):
    feats = consistency_features(augment.cell_drift(frames, cell=19, total_mv=-40, ramp_s=0))
    f = ConsistencyCheck().detect(feats, {"model": "BAKO-B1"})[0]
    assert f.kind == "ml_battery_inconsistent"
    assert [o["feature"] for o in f.extra["out_of_band"]] == ["cell_spread_mv"]
    assert f.severity == "advisory"                       # provisional: advisory only
    assert f.data_source == "augmented"


def test_bako_band_gives_anomaly(frames):
    bands = copy.deepcopy(load_bands())
    bands["BAKO-B1"]["bands"]["cell_spread_mv"].update(origin="bako", max=30)
    feats = consistency_features(augment.cell_drift(frames, cell=19, total_mv=-40, ramp_s=0))
    f = ConsistencyCheck(bands).detect(feats, {"model": "BAKO-B1"})[0]
    assert f.severity == "anomaly" and f.extra["out_of_band"][0]["origin"] == "bako"


def test_result_lists_values_and_bands():
    variant = {"bands": provisional_bands({"cell_count": 19, "fault_level": 0}, "t")}
    r = check({"cell_count": 18, "fault_level": 2}, variant)
    assert r["in_band"] == 0 and r["of"] == 2
    assert r["out_of_band"][0] == {"feature": "cell_count", "value": 18, "min": 19, "max": 19, "origin": "provisional"}


def test_store_consistency(frames, tmp_path):
    db = MLDB(tmp_path / "ml.db")
    f = ConsistencyCheck().detect(consistency_features(frames, transport="usb"), {"chassis_id": "BK26-0146"})[0]
    store(db, f, "2026-11-30T10:00:00Z")
    row = db.all("SELECT * FROM consistency")[0]
    assert row["band_origin"] == "provisional" and row["in_band"] == 6 and json.loads(row["out_of_band"]) == []
    assert row["data_source"] == "real"
    db.close()


def test_bands_file_on_disk():
    assert BANDS.exists() and "generated_at" in json.loads(BANDS.read_text())
