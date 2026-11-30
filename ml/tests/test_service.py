"""M7 runner and app, in process, on team databases built by the team's backend."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from ml import config
from ml.data import augment
from ml.data.label_real import frames_from_capture
from ml.io.mldb import MLDB
from ml.pipeline.team_replay import team_session
from ml.service.app import create_app
from ml.service.runner import Runner

from .conftest import CAPTURE


def cfg_for(tmp_path, team_db, publish=False):
    cfg = config.load(team_db=str(team_db), ml_db=str(tmp_path / "ml.db"))
    cfg.data["publish"] = publish
    return cfg


@pytest.fixture(scope="module")
def degraded(tmp_path_factory):
    """A team session where the link loses 8 % of frames from 5 s on (augmented frames, fed through the backend)."""
    tmp = tmp_path_factory.mktemp("deg")
    frames = augment.drop_frames(frames_from_capture(CAPTURE), 0.08, seed=3, at_s=5)
    with team_session(frames, tmp / "team", chassis="BK-DEMO-01") as run:
        yield run, tmp


def test_runner_pass_stores_findings_and_sentences(degraded, tmp_path):
    run, _ = degraded
    cfg = cfg_for(tmp_path, run.db_path)
    mldb = MLDB(cfg.resolve("ml_db"))
    r = Runner(cfg, mldb)
    out = r.step()
    assert out["status"] == "ok" and out["new"] > 0 and r.status == "ok"
    rows = mldb.all("SELECT kind, severity, decided_by, data_source, transport FROM findings")
    kinds = {x["kind"] for x in rows}
    assert "ml_can_link_termination" in kinds and "ml_can_change_point" in kinds
    assert any(x["kind"] == "ml_can_link_termination" and x["severity"] == "anomaly" for x in rows)
    assert {x["data_source"] for x in rows} == {"real"}         # as far as the ML layer can tell from the team DB
    n_sent = mldb.all("SELECT COUNT(*) n FROM sentences")[0]["n"]
    assert n_sent == 2 * len(rows)                                # en + fr per finding
    assert mldb.get_watermark("can_frames") > 0
    # a second pass with no new rows adds nothing
    assert r.step()["new"] == 0
    # predictions and consistency
    assert mldb.all("SELECT kind FROM predictions") == [{"kind": "remaining_time"}]
    assert len(mldb.all("SELECT * FROM consistency")) == 1
    mldb.close()


def test_runner_waits_then_recovers(tmp_path):
    missing = tmp_path / "team" / "bako.db"
    cfg = cfg_for(tmp_path, missing)
    mldb = MLDB(cfg.resolve("ml_db"))
    r = Runner(cfg, mldb)
    assert r.step()["status"] == "waiting" and r.status.startswith("waiting")
    frames = frames_from_capture(CAPTURE).head(400)
    with team_session(frames, tmp_path / "team"):
        assert r.step()["status"] == "ok" and r.status == "ok"
    mldb.close()


def test_app_endpoints(degraded, tmp_path):
    run, _ = degraded
    cfg = cfg_for(tmp_path, run.db_path)
    app = create_app(cfg, start_loop=False)
    with TestClient(app) as c:
        app.state.runner.step()
        h = c.get("/ml/api/health").json()
        assert h["team_db"]["readable"] and h["runner"] == "ok" and h["publish"] is False
        assert h["detectors"]["link"] == "LinkRuleClassifier"     # ML-A1 not promoted: the rule runs
        sid = run.session_id
        fs = c.get(f"/ml/api/sessions/{sid}/findings").json()
        assert fs and all(set(f["sentence"]) == {"en", "fr"} for f in fs)
        assert all(f["status"] in ("publish_off", "open") for f in fs)
        assert c.get(f"/ml/api/sessions/{sid}/predictions").json()[0]["simulated"] is False
        cons = c.get(f"/ml/api/sessions/{sid}/consistency").json()[0]
        assert cons["band_origin"] == "provisional"
        assert "ML-A1" in c.get("/ml/api/models").json()
        ov = c.get("/ml/api/overview").json()
        assert ov["findings"] and ov["link"] and len(ov["fix_codes"]) == 8
        page = c.get("/ml")
        assert page.status_code == 200 and "theme.css" in page.text
        assert c.get("/static/theme.css").status_code == 200       # the team's theme, served read-only
        rep = c.post("/ml/api/replay", json={"capture": "iss-capture"}).json()
        assert rep["windows"] == 59 and all(not f["would_post"] and f["transport"] == "replay"
                                            for f in rep["findings"])


def test_recommendation_and_fix_code(tmp_path):
    frames = frames_from_capture(CAPTURE).head(200)
    with team_session(frames, tmp_path / "team") as run:
        r = run.client.post("/api/events", json={"type": "anomaly", "session": run.session_id,
                                                 "anomaly_type": "wiring fault", "user": "op-07"})
        aid = r.json()["anomaly_id"]
        run.client.post("/api/events", json={"type": "intervention", "session": run.session_id, "anomaly": aid,
                                             "action": "reseated plug", "recheck": "ok", "user": "op-07"})
        cfg = cfg_for(tmp_path, run.db_path)
        app = create_app(cfg, start_loop=False)
        with TestClient(app) as c:
            app.state.runner.step()
            rec = c.get(f"/ml/api/anomalies/{aid}/recommendation").json()
            assert rec["method"] == "seed" and rec["family"] == "link" and rec["fix_labels"]
            sug = [f for f in c.get(f"/ml/api/sessions/{run.session_id}/findings").json()
                   if f["kind"] == "ml_fix_suggestion"]
            assert len(sug) == 1 and sug[0]["extra"]["anomaly_id"] == aid
            waiting = c.get("/ml/api/overview").json()["waiting_fix_code"]
            assert [w["anomaly_id"] for w in waiting] == [aid]
            assert c.post(f"/ml/api/interventions/{waiting[0]['id']}/fix_code",
                          json={"fix_code": "NOPE"}).status_code == 422
            ok = c.post(f"/ml/api/interventions/{waiting[0]['id']}/fix_code",
                        json={"fix_code": "RESEAT_CONNECTOR", "user": "sup-01"})
            assert ok.status_code == 200
            assert c.get("/ml/api/overview").json()["waiting_fix_code"] == []
            app.state.runner.step()
            cases = app.state.mldb.all("SELECT family, fix_code, recheck_ok, data_source FROM cases")
            assert cases == [{"family": "link", "fix_code": "RESEAT_CONNECTOR", "recheck_ok": 1,
                              "data_source": "real"}]
            assert json.loads(app.state.mldb.all("SELECT features FROM cases")[0]["features"])["type"] == "wiring fault"
