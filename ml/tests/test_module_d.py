"""M6: ML-D fix suggestions and the ML-C1 heuristic."""

from __future__ import annotations

import json

import pytest

from ml.data.label_real import frames_from_capture
from ml.explain.templates import render
from ml.features.frames import REFERENCE
from ml.io.mldb import MLDB
from ml.io.teamdb import TeamDB
from ml.models import remaining_time
from ml.models.recommender import (
    ORIGIN_LABEL,
    Recommender,
    build_cases,
    family_of,
    fix_codes,
    gower,
    seed_table,
    tag_intervention,
)
from ml.pipeline.team_replay import team_session

from .conftest import CAPTURE

REF = json.loads(REFERENCE.read_text(encoding="utf-8"))
TEAM_TYPES = REF["anomaly_types"]


# ---- fix codes and seed table ------------------------------------------------------------------

def test_fix_codes_are_the_8_of_d1():
    codes = fix_codes()
    assert len(codes) == 8 and codes["OTHER"]["needs_note"]
    assert all(c["en"] and c["fr"] for c in codes.values())


def test_seed_table_uses_known_codes_and_origins():
    s = seed_table()
    codes = fix_codes()
    for entry in s["seed"].values():
        assert entry["fixes"] and set(entry["fixes"]) <= set(codes)
        assert entry["origin"] in ORIGIN_LABEL
    assert set(s["families"]) == {"link", "cell", "process", "other"}


ALL_KINDS = sorted({k for members in seed_table()["families"].values() for k in members} | set(TEAM_TYPES))


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_every_anomaly_family_returns_a_suggestion_with_its_source(kind):
    rec = Recommender()
    s = rec.suggest(kind, {}, [])
    assert s["method"] == "seed" and s["fixes"] and s["family"] in ("link", "cell", "process", "other")
    assert s["source_label"]["en"] and s["source_label"]["fr"]
    f = rec.finding({"session_id": 1, "chassis_id": "BK26-0146", "opened_at": "2026-11-23T09:00:00Z", "kind": kind},
                    s)
    assert f.kind == "ml_fix_suggestion" and f.severity == "advisory"
    sentence = render(f)
    assert s["source_label"]["en"] in sentence
    assert s["source_label"]["fr"] in render(rec.finding({"kind": kind}, s, lang="fr"), "fr")


def test_placeholders_are_labelled_as_such():
    s = Recommender().suggest("torque out of spec", {}, [])
    assert s["origin"] == "placeholder" and "Q16" in s["source_label"]["en"]
    s = Recommender().suggest("ml_can_link_intermittent", {}, [])
    assert s["origin"] == "team_record" and s["fixes"][0] == "RESEAT_CONNECTOR"


def test_family_mapping():
    assert family_of("ml_can_link_intermittent") == "link" and family_of("wiring fault") == "link"
    assert family_of("battery fault") == "cell" and family_of("damage") == "process"
    assert family_of("something new") == "other"


# ---- retrieval -------------------------------------------------------------------------------

def _cases(n, source, fix="RESEAT_CONNECTOR", family="link"):
    return [{"family": family, "anomaly_id": i, "features": {"phase": 3 + (i % 2), "capture": 0.9 - 0.01 * i},
             "fix_code": fix if i % 4 else "RECRIMP_REPAIR_WIRE", "recheck_ok": 1, "data_source": source}
            for i in range(n)]


def test_gower():
    assert gower({"a": 1.0, "b": "x"}, {"a": 3.0, "b": "x"}, {"a": 4.0}) == pytest.approx(0.25)
    assert gower({"a": 1.0}, {"b": 2.0}, {}) == 1.0


def test_synthetic_cases_never_reach_operators():
    rec = Recommender()
    s = rec.suggest("ml_can_link_intermittent", {"phase": 3, "capture": 0.9}, _cases(12, "synthetic"))
    assert s["method"] == "seed"      # synthetic cases are ignored by default


def test_knn_in_tests_with_synthetic_cases():
    rec = Recommender()
    s = rec.suggest("ml_can_link_intermittent", {"phase": 3, "capture": 0.9}, _cases(12, "synthetic"),
                    sources=("synthetic",))
    # nearest 5 = cases 0, 2, 4, 6, 8 (same phase); 0, 4 and 8 were re-crimped
    assert s["method"] == "knn" and s["k"] == 5 and s["best"] == "RECRIMP_REPAIR_WIRE" and s["n_cases"] == 3
    assert [n["anomaly_id"] for n in s["neighbours"]] == [0, 2, 4, 6, 8]
    assert s["source_label"]["en"].startswith(f"{s['n_cases']} of 5 similar cases") and "test only" in \
        s["source_label"]["en"]
    assert len(s["neighbours"]) == 5


def test_tag_validation(tmp_path):
    db = MLDB(tmp_path / "ml.db")
    with pytest.raises(ValueError):
        tag_intervention(db, 1, "GLUE_IT")
    with pytest.raises(ValueError):
        tag_intervention(db, 1, "OTHER")
    tag_intervention(db, 1, "OTHER", note="cleaned contact")
    assert db.all("SELECT note FROM fix_tags")[0]["note"] == "cleaned contact"
    db.close()


def test_real_cases_from_team_backend_switch_on_knn(tmp_path):
    """10 real faults recorded through the team's API, tagged in ml.db, give kNN suggestions."""
    frames = frames_from_capture(CAPTURE).head(50)
    mldb = MLDB(tmp_path / "ml.db")
    with team_session(frames, tmp_path / "team") as run:
        c, sid = run.client, run.session_id
        anomaly_ids = []
        for i in range(10):
            r = c.post("/api/events", json={"type": "anomaly", "session": sid, "anomaly_type": "wiring fault",
                                            "description": f"fault {i}", "user": "op-07"})
            assert r.status_code == 201, r.text
            aid = r.json()["anomaly_id"]
            anomaly_ids.append(aid)
            r = c.post("/api/events", json={"type": "intervention", "session": sid, "anomaly": aid,
                                            "action": "reseated", "recheck": "ok", "user": "op-07"})
            assert r.status_code == 201, r.text
        with TeamDB.open(run.db_path) as db:
            for iv in db.all("SELECT id, anomaly_id FROM interventions"):
                tag_intervention(mldb, iv["id"], "RESEAT_CONNECTOR" if iv["anomaly_id"] % 3 else "RECRIMP_REPAIR_WIRE",
                                 anomaly_id=iv["anomaly_id"], tagged_by="sup-01")
            assert build_cases(db, mldb) == 10
    cases = mldb.all("SELECT * FROM cases")
    assert len(cases) == 10 and {c["data_source"] for c in cases} == {"real"} and {c["family"] for c in cases} == {
        "link"}
    assert all("user" not in json.loads(c["features"]) for c in cases)
    s = Recommender().suggest("wiring fault", {"type": "wiring fault", "phase": 3, "station": "S3"}, cases)
    assert s["method"] == "knn" and s["cases_in_family"] == 10
    assert s["source_label"]["en"] == f"{s['n_cases']} of 5 similar cases" and s["n_cases"] >= 1
    f = Recommender().finding({"session_id": 1, "kind": "wiring fault"}, s)
    assert f"{s['n_cases']} of 5 similar cases" in render(f)
    mldb.close()


# ---- ML-C1 heuristic -------------------------------------------------------------------------

def test_heuristic_baseline_without_finished_ops():
    h = remaining_time.heuristic(REF, "BAKO-B1", [])
    assert h["delay_ratio"] == 1.0 and h["remaining_min"] == 690.0


def test_heuristic_runs_on_simulator_session(tmp_path):
    """A session built by the team's backend: real capture replayed, operations timed through the API."""
    from backend import clock

    frames = frames_from_capture(CAPTURE)
    with team_session(frames, tmp_path / "team", bms_connected_before=False) as run:
        c, sid = run.client, run.session_id
        for code, minutes in (("P0-CHASSIS-SCAN", 12), ("P0-FRAME-CHECK", 30)):
            assert c.post("/api/events", json={"type": "operation_start", "session": sid,
                                               "operation": code}).status_code == 201
            clock.advance(minutes * 60)
            assert c.post("/api/events", json={"type": "operation_end", "session": sid, "operation": code,
                                               "result": "ok", "confirmed_by": "op-07"}).status_code == 201
        with TeamDB.open(run.db_path) as db:
            session = db.sessions()[0]
            events = db.events_after(0, session_id=sid)
    h = remaining_time.heuristic(REF, "BAKO-B1", events)
    # P3-BMS-CONNECT ran for the length of the replay (127.8 s of capture), target 15 min
    bms_min = remaining_time.operation_durations(events)["P3-BMS-CONNECT"]
    assert bms_min == pytest.approx(127.812 / 60, abs=0.02)
    ratio = (12 + 30 + bms_min) / (10 + 20 + 15)
    assert h["delay_ratio"] == pytest.approx(ratio, abs=1e-3)
    assert h["remaining_target_min"] == 690 - 10 - 20 - 15
    assert h["remaining_min"] == pytest.approx((690 - 45) * ratio, abs=0.2)
    f = remaining_time.remaining_time_finding(REF, session, events, now="2026-11-23T10:00:00Z")
    assert f.decided_by == "rule" and f.severity == "info" and f.module == "ML-C1"
    assert "delay ratio" in render(f) and str(len(h["remaining_ops"])) in render(f)


def test_heuristic_never_reads_user():
    ev = [{"type": "operation_start", "operation": "P0-CHASSIS-SCAN", "timestamp": "2026-11-23T09:00:00Z",
           "user": "op-01"},
          {"type": "operation_end", "operation": "P0-CHASSIS-SCAN", "timestamp": "2026-11-23T09:20:00Z",
           "user": "op-02"}]
    a = remaining_time.heuristic(REF, "BAKO-B1", ev)
    b = remaining_time.heuristic(REF, "BAKO-B1", [{**e, "user": "op-07"} for e in ev])
    assert a == b and a["delay_ratio"] == 2.0
