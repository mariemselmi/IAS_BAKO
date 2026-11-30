"""M7 publisher tests, each against a stub backend (httpx MockTransport): dedupe, cooldown,
false-positive budget, publish off, provisional bands, unknown user, synthetic never posted,
session complete and outage retry."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from ml import config
from ml.io.backend_client import BackendClient
from ml.io.mldb import MLDB
from ml.models.base import Finding
from ml.service.publisher import Publisher

NOW = datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc)


class StubBackend:
    """A team backend stand-in: knows users, stores anomalies, can be complete or down."""

    def __init__(self, users=("mgr-01", "ml-service")):
        self.users = list(users)
        self.anomalies: dict[int, dict] = {}
        self.interventions: list[dict] = []
        self.posts: list[dict] = []
        self.complete: set[int] = set()
        self.down = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("backend down", request=request)
        if request.url.path == "/api/config":
            return httpx.Response(200, json={"users": [{"id": u} for u in self.users]})
        if request.url.path == "/api/events" and request.method == "POST":
            body = json.loads(request.content)
            self.posts.append(body)
            if body["session"] in self.complete:
                return httpx.Response(409, json={"detail": "session is complete"})
            aid = len(self.anomalies) + 1
            self.anomalies[aid] = {"id": aid, "session_id": body["session"], "type": body["anomaly_type"],
                                   "closed_at": None}
            return httpx.Response(201, json={"anomaly_id": aid})
        return httpx.Response(404)

    # TeamState
    def anomalies_by(self, ids):
        return [self.anomalies[i] for i in ids if i in self.anomalies]

    def close(self, aid, at, action="reseated connector"):
        self.anomalies[aid]["closed_at"] = at.isoformat()
        self.interventions.append({"anomaly_id": aid, "action": action})


class State:
    def __init__(self, stub):
        self.stub = stub

    def anomalies(self, ids):
        return self.stub.anomalies_by(ids)

    def interventions(self, ids):
        return [i for i in self.stub.interventions if i["anomaly_id"] in ids]


@pytest.fixture()
def env(tmp_path):
    def make(publish=True, users=("mgr-01", "ml-service"), promoted=lambda m: False):
        stub = StubBackend(users)
        cfg = config.load(ml_db=str(tmp_path / "ml.db"))
        cfg.data["publish"] = publish
        db = MLDB(tmp_path / "ml.db")
        clock = {"now": NOW}
        pub = Publisher(cfg, db, BackendClient("http://stub", transport=httpx.MockTransport(stub.handler)),
                        State(stub), promoted, now=lambda: clock["now"])
        return stub, pub, db, clock
    return make


def link(session=7, label="intermittent", **kw):
    base = dict(module="ML-A1", kind=f"ml_can_link_{label}", session_id=session, chassis_id="BK26-0146",
                window_start="2026-12-07T09:59:00+00:00", window_end="2026-12-07T09:59:10+00:00", score=1.0,
                label=label, severity="anomaly", decided_by="rule", model_version="rule-1",
                extra={"capture_rate": 0.82, "longest_silence_s": 3.0, "repeat_ratio": 0.0, "rate_cells": 0.8,
                       "held_s": 32.0})
    base.update(kw)
    return Finding(**base)


def store(db, f) -> int:
    return db.execute("INSERT INTO findings (module, kind, session_id, window_start, window_end, severity, decided_by, "
                      "data_source, transport, created_at, label) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (f.module, f.kind, f.session_id, f.window_start + str(id(f)), f.window_end, f.severity,
                       f.decided_by, f.data_source, f.transport, "now", f.label))


def test_posts_one_rule_anomaly(env):
    stub, pub, db, _ = env()
    assert pub.check_user() and pub.status == "ready"
    f = link()
    assert pub.consider(store(db, f), f) == "posted"
    assert len(stub.posts) == 1
    body = stub.posts[0]
    assert body["type"] == "anomaly" and body["anomaly_type"] == "ml_can_link_intermittent"
    assert body["user"] == "ml-service" and body["session"] == 7
    assert "ML finding" in body["description"] and "rule-1" in body["description"]
    assert "Frame loss in bursts" in body["description"]       # the template sentence
    assert db.all("SELECT anomaly_id FROM posts")[0]["anomaly_id"] == 1


def test_publish_off_posts_nothing(env):
    stub, pub, db, _ = env(publish=False)
    f = link()
    assert pub.consider(store(db, f), f) == "publish_off" and stub.posts == []


def test_dedupe_one_open_anomaly_per_key(env):
    stub, pub, db, _ = env()
    for _ in range(5):
        f = link()
        pub.consider(store(db, f), f)
    assert len(stub.posts) == 1
    other = link(label="termination")
    assert pub.consider(store(db, other), other) == "posted"   # a different kind is its own key
    elsewhere = link(session=8)
    assert pub.consider(store(db, elsewhere), elsewhere) == "posted"
    assert len(stub.posts) == 3


def test_cooldown_after_close(env):
    stub, pub, db, clock = env()
    f = link()
    pub.consider(store(db, f), f)
    stub.close(1, NOW)
    clock["now"] = NOW + timedelta(minutes=5)
    f = link()
    assert pub.consider(store(db, f), f) == "cooldown"
    clock["now"] = NOW + timedelta(minutes=11)
    f = link()
    assert pub.consider(store(db, f), f) == "posted"
    assert len(stub.posts) == 2


def test_false_positive_budget_suspends_module(env):
    stub, pub, db, clock = env()
    for label in ("intermittent", "termination"):
        f = link(label=label)
        pub.consider(store(db, f), f)
    stub.close(1, NOW, action="No fault found, connector was fine")
    stub.close(2, NOW, action="no fault found")
    clock["now"] = NOW + timedelta(hours=1)
    f = link()
    assert pub.consider(store(db, f), f) == "suspended"
    assert db.all("SELECT module FROM suspensions") == [{"module": "ML-A1"}]
    cell = Finding(module="ML-B1", kind="ml_battery_cell_outlier", session_id=7, chassis_id="", window_start="t",
                   window_end="t", score=4.2, label="7", severity="anomaly", decided_by="rule", model_version="rule-1",
                   extra={"dev_mv": -30.0, "robust_z": -4.2})
    assert pub.consider(store(db, cell), cell) == "posted"    # other modules are not affected


def test_one_no_fault_found_is_within_budget(env):
    stub, pub, db, clock = env()
    f = link()
    pub.consider(store(db, f), f)
    stub.close(1, NOW, action="no fault found")
    clock["now"] = NOW + timedelta(hours=1)
    f = link()
    assert pub.consider(store(db, f), f) == "posted"


@pytest.mark.parametrize("origin,expected", [("provisional", "provisional_band"), ("bako", "posted")])
def test_provisional_bands_never_posted(env, origin, expected):
    stub, pub, db, _ = env()
    f = Finding(module="ML-B2", kind="ml_battery_inconsistent", session_id=7, chassis_id="BK26-0146",
                window_start="2026-12-07T09:00:00+00:00", window_end="t", score=5.0, label="5/6", severity="anomaly",
                decided_by="rule", model_version="rule-1",
                extra={"in_band": 5, "of": 6, "origins": [origin], "out_of_band": [
                    {"feature": "cell_spread_mv", "value": 45.0, "min": 0.0, "max": 6.0, "origin": origin}]})
    assert pub.consider(store(db, f), f) == expected


def test_unknown_user_blocks_publishing(env):
    stub, pub, db, _ = env(users=("mgr-01",))
    assert pub.check_user() is False and "unknown user ml-service" in pub.status
    f = link()
    assert pub.consider(store(db, f), f) == "unknown_user"
    assert stub.posts == []


@pytest.mark.parametrize("source,transport", [("synthetic", "none"), ("augmented", "usb"), ("real", "replay")])
def test_synthetic_augmented_replay_never_posted(env, source, transport):
    stub, pub, db, _ = env()
    f = link(data_source=source, transport=transport)
    assert pub.consider(store(db, f), f) == "not_real" and stub.posts == []


def test_only_promoted_models_post(env):
    stub, pub, db, _ = env()
    f = link(decided_by="model", model_version="0.1.0", score=0.93)
    assert pub.consider(store(db, f), f) == "not_promoted"
    stub2, pub2, db2, _ = env(promoted=lambda m: m == "ML-A1")
    f = link(decided_by="model", model_version="0.1.0", score=0.93, session=9)
    assert pub2.consider(store(db2, f), f) == "posted"


def test_advisories_and_rule_classes_stay_on_page(env):
    stub, pub, db, _ = env()
    for f in (link(severity="advisory"), link(label="offline", severity="info"),
              link(label="no_ack", severity="info")):
        assert pub.consider(store(db, f), f) == "advisory"
    assert stub.posts == []


def test_session_complete_is_recorded_not_retried(env):
    stub, pub, db, clock = env()
    stub.complete.add(7)
    f = link()
    assert pub.consider(store(db, f), f) == "session_complete"
    clock["now"] = NOW + timedelta(hours=1)
    assert pub.retry_pending(lambda i: f) == 0
    assert len(stub.posts) == 1 and db.all("SELECT status_code FROM posts")[0]["status_code"] == 409


def test_outage_is_retried_with_backoff(env):
    stub, pub, db, clock = env()
    pub.check_user()
    stub.down = True
    f = link()
    fid = store(db, f)
    assert pub.consider(fid, f) == "backend_down"
    row = db.all("SELECT * FROM posts")[0]
    assert row["status_code"] is None and row["next_try_at"] > NOW.isoformat()
    f2 = link()
    assert pub.consider(store(db, f2), f2) == "retry_pending"     # no second post while one is pending
    assert pub.retry_pending(lambda i: f) == 0                     # back-off not over yet
    stub.down = False
    clock["now"] = NOW + timedelta(minutes=1)
    assert pub.retry_pending(lambda i: f) == 1
    assert len(stub.posts) == 1 and db.all("SELECT anomaly_id FROM posts")[0]["anomaly_id"] == 1
    assert db.all("SELECT status FROM findings WHERE id = ?", (fid,))[0]["status"] == "posted"
