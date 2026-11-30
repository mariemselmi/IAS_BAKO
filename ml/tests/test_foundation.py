"""M0: package, config, read-only team DB access, ml.db, core types."""

from __future__ import annotations

import dataclasses
import sqlite3
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from ml import config
from ml.io import mldb as mldb_mod
from ml.io.mldb import MLDB
from ml.io.teamdb import TeamDB, TeamDBUnavailable
from ml.models.base import Detector, Finding

from .conftest import ROOT

# ---- package and config -----------------------------------------------------------------------

def test_cli_help():
    r = subprocess.run([sys.executable, "-m", "ml", "--help"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    for opt in ("--team-db", "--port", "--config"):
        assert opt in r.stdout


def test_config_defaults():
    cfg = config.load()
    assert cfg.publish is False
    assert cfg["port"] == 8001
    assert (cfg["poll_interval_s"], cfg["window_s"], cfg["step_s"]) == (5, 10, 2)
    assert cfg["cooldown_min"] == 10
    assert cfg["llm"]["provider"] == "none"
    assert cfg["language"] in ("en", "fr")
    assert not any(cfg["jitter_features"].values())  # off until R1
    assert cfg.threshold("ML-A1", "probability") == 0.8
    for key in ("team_db", "ml_db", "synth_db", "backend_url", "fp_budget_per_build"):
        assert key in cfg.data


def test_config_overrides_and_checks(tmp_path):
    cfg = config.load(team_db=str(tmp_path / "x.db"), port=9001)
    assert cfg.resolve("team_db") == tmp_path / "x.db" and cfg["port"] == 9001
    bad = tmp_path / "bad.json"
    data = dict(config.load().data, llm={"provider": "openai"})
    bad.write_text(__import__("json").dumps(data))
    with pytest.raises(ValueError):
        config.load(bad)


# ---- read-only team database ------------------------------------------------------------------

def test_team_db_built_by_backend(team_env):
    """The fixture DB holds the real capture, ingested by the team's backend."""
    with TeamDB.open(team_env.db_path) as db:
        n = db.scalar("SELECT COUNT(*) FROM can_frames WHERE session_id = ?", (team_env.session_id,))
        assert n == team_env.frames_sent == 3197  # the real capture, as in the team's V1 replay
        assert db.scalar("SELECT COUNT(DISTINCT can_id) FROM can_frames") == 9  # all 9 battery messages
        assert len(db.sessions()) == 1


def test_team_db_writes_fail(team_env):
    with TeamDB.open(team_env.db_path) as db:
        before = db.max_event_id()
        for sql in ("INSERT INTO events (type, timestamp) VALUES ('anomaly', '2026-11-30T00:00:00Z')",
                    "UPDATE sessions SET status = 'complete'",
                    "DELETE FROM can_frames",
                    "CREATE TABLE ml_x (a)"):
            with pytest.raises(sqlite3.OperationalError, match="readonly"):
                db.conn.execute(sql)
        assert db.max_event_id() == before
        assert db.scalar("SELECT status FROM sessions") == "open"


def test_watermark_queries(team_env):
    with TeamDB.open(team_env.db_path) as db:
        total = db.max_frame_id()
        first = db.frames_after(0, limit=1000)
        assert len(first) == 1000 and first[0]["id"] < first[-1]["id"]
        rest = db.frames_after(first[-1]["id"], limit=10_000)
        assert len(first) + len(rest) == db.scalar("SELECT COUNT(*) FROM can_frames")
        assert db.frames_after(total) == []
        evs = db.events_after(0)
        assert [e["event_id"] for e in evs] == sorted(e["event_id"] for e in evs)
        assert {"open_session", "operation_end"} <= {e["type"] for e in evs}
        assert db.events_after(db.max_event_id()) == []
        assert db.frames_after(0, session_id=team_env.session_id + 99) == []


def test_reads_see_new_backend_writes(team_env):
    """WAL: the read-only connection sees rows the backend commits after it opened."""
    with TeamDB.open(team_env.db_path) as db:
        before = db.max_event_id()
        r = team_env.client.post("/api/events", json={"type": "manual_check", "session": team_env.session_id,
                                                      "operation": "P3-BATT-CHECK", "result": "ok",
                                                      "confirmed_by": "op-07"})
        assert r.status_code == 201, r.text
        assert db.max_event_id() == before + 1


def test_open_waits_and_retries(tmp_path):
    path = tmp_path / "late.db"
    calls = []

    def fake_sleep(s):
        calls.append(s)
        if len(calls) == 2:  # the backend creates the file during our second wait
            sqlite3.connect(path).execute("CREATE TABLE t (a)").connection.commit()

    with TeamDB.open(path, attempts=5, wait_s=0.5, sleep=fake_sleep) as db:
        assert db.scalar("SELECT COUNT(*) FROM t") == 0
    assert calls == [0.5, 1.0]  # back-off doubles


def test_open_gives_up(tmp_path):
    calls = []
    with pytest.raises(TeamDBUnavailable):
        TeamDB.open(tmp_path / "never.db", attempts=3, wait_s=1, sleep=calls.append)
    assert calls == [1, 2]


def test_snapshot_is_immutable_copy(team_env, tmp_path):
    snap = TeamDB.snapshot(team_env.db_path, tmp_path / "snap.db")
    try:
        assert snap.immutable and snap.path != team_env.db_path
        with TeamDB.open(team_env.db_path) as live:
            assert snap.max_frame_id() == live.max_frame_id()
        with pytest.raises(sqlite3.OperationalError):
            snap.conn.execute("DELETE FROM events")
    finally:
        snap.close()


# ---- ml.db ------------------------------------------------------------------------------------

def test_mldb_created_with_all_tables(tmp_path):
    path = tmp_path / "var" / "ml.db"
    assert not path.exists()
    db = MLDB(path)
    assert path.exists()
    assert set(db.tables()) == set(mldb_mod.TABLES)
    db.close()
    db = MLDB(path)  # opening again is safe
    assert set(db.tables()) == set(mldb_mod.TABLES)
    db.set_watermark("can_frames", 42, "2026-11-30T10:00:00Z")
    db.set_watermark("can_frames", 43, "2026-11-30T10:00:05Z")
    assert db.get_watermark("can_frames") == 43 and db.get_watermark("events") == 0
    db.close()


def test_mldb_rejects_unlabelled_source(tmp_path):
    db = MLDB(tmp_path / "ml.db")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO windows (session_id, window_start, window_end, features, data_source) "
                   "VALUES (1, 'a', 'b', '{}', 'made_up')")
    db.close()


def test_service_health_creates_mldb(team_env, tmp_path):
    from ml.service.app import create_app

    cfg = config.load(team_db=str(team_env.db_path), ml_db=str(tmp_path / "ml.db"))
    with TestClient(create_app(cfg, start_loop=False)) as c:
        h = c.get("/ml/api/health").json()
    assert (tmp_path / "ml.db").exists()
    assert h["status"] == "ok" and h["publish"] is False
    assert h["team_db"]["readable"] is True and h["team_db"]["frames_behind"] >= 3197


# ---- core types -------------------------------------------------------------------------------

def test_finding_shape():
    names = [f.name for f in dataclasses.fields(Finding)]
    assert names == ["module", "kind", "session_id", "chassis_id", "window_start", "window_end", "score", "label",
                     "severity", "decided_by", "shap_top", "model_version", "data_source", "transport", "extra"]
    f = Finding("ML-A1", "ml_can_link_termination", 1, "BK26-0146", "t0", "t1", 0.9, "termination", "anomaly")
    assert (f.decided_by, f.data_source, f.transport, f.shap_top, f.extra) == ("model", "real", "none", [], {})
    g = Finding("ML-A1", "k", 1, "c", "t0", "t1", 0.1, None, "info")
    g.extra["x"] = 1
    assert f.extra == {}  # no shared mutable defaults


def test_detector_protocol_members():
    for m in ("featurize", "fit", "detect", "explain", "save", "load"):
        assert hasattr(Detector, m)
