"""M7 end to end, with real processes: the team's backend, the team's simulator
(tools/gateway_sim.py --fault-at 30) and `python -m ml` with publish on in a test config.

One link fault is injected: the simulator replays a capture log in which 8 % of frames are
dropped from 5 s on (augmented log written to a temp folder; the simulator itself is
unchanged). Expected: exactly one ML anomaly on the session. The battery fault injected by
--fault-at is the team's own alert and must not produce an ML anomaly.

Then the backend is stopped and restarted: the ML service keeps answering and recovers.
Everything runs on temp copies: the team DB, the backend's config (R2: ml-service added
through PUT /api/config, as the request asks) and the ML DB.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time

import httpx

from ml.data import augment
from ml.data.label_real import frames_from_capture

from .conftest import CAPTURE, ROOT

PY = sys.executable


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(fn, timeout=60.0, every=0.5):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        try:
            last = fn()
            if last:
                return last
        except (httpx.HTTPError, OSError, KeyError, ValueError):
            pass
        time.sleep(every)
    raise TimeoutError(f"condition not met in {timeout} s (last: {last!r})")


def write_log(frames, path):
    t0 = float(frames["t"].iloc[0])
    with open(path, "w", encoding="utf-8") as fh:
        for t, cid, data in zip(frames["t"], frames["can_id"], frames["data"], strict=True):
            b = bytes.fromhex(data)
            fh.write(f"[{int(round((t - t0) * 1000)) + 1000}ms] ID: 0x{int(cid):08X}  DLC: {len(b)} Data: "
                     + " ".join(f"{x:02X}" for x in b) + "\n")


def start_backend(tmp, http, tcp):
    env = {**os.environ, "BAKO_DATA": str(tmp / "var")}
    return subprocess.Popen([PY, "-m", "backend", "--host", "127.0.0.1", "--port", str(http), "--tcp-port", str(tcp),
                             "--db", str(tmp / "bako.db"), "--config", str(tmp / "reference.json")],
                            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop(p):
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=15)
        except subprocess.TimeoutExpired:
            p.kill()


def test_end_to_end_one_link_fault_one_ml_anomaly(tmp_path):
    http, tcp, mlp = free_port(), free_port(), free_port()
    shutil.copy(ROOT / "config" / "reference.json", tmp_path / "reference.json")
    backend = ml = sim = None
    try:
        backend = start_backend(tmp_path, http, tcp)
        api = httpx.Client(base_url=f"http://127.0.0.1:{http}", timeout=10)
        wait_for(lambda: api.get("/api/config").status_code == 200)

        # R2, on the temp config only: add the ml-service user through the backend's own API
        conf = api.get("/api/config").json()
        conf["users"].append({"id": "ml-service", "role": "service", "name": "ML service"})
        assert api.put("/api/config", json=conf).status_code == 200

        s = api.post("/api/sessions", json={"chassis": "BK-E2E-01", "model": "BAKO-B1", "gateway": "esp32-bms-001",
                                            "manager_id": "mgr-01"}).json()
        sid = s["session_id"]
        for body in ({"type": "phase_change", "session": sid, "phase": 3},
                     {"type": "operation_start", "session": sid, "operation": "P3-BMS-CONNECT"},
                     {"type": "operation_end", "session": sid, "operation": "P3-BMS-CONNECT", "result": "ok",
                      "confirmed_by": "op-07"}):
            assert api.post("/api/events", json=body).status_code == 201

        cfg = json.loads((ROOT / "ml" / "config.json").read_text(encoding="utf-8"))
        cfg.update(team_db=str(tmp_path / "bako.db"), ml_db=str(tmp_path / "ml.db"),
                   backend_url=f"http://127.0.0.1:{http}", publish=True, poll_interval_s=2)
        (tmp_path / "ml_config.json").write_text(json.dumps(cfg), encoding="utf-8")
        ml = subprocess.Popen([PY, "-m", "ml", "--config", str(tmp_path / "ml_config.json"), "--host", "127.0.0.1",
                               "--port", str(mlp)], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        mlc = httpx.Client(base_url=f"http://127.0.0.1:{mlp}", timeout=10)
        wait_for(lambda: mlc.get("/ml/api/health").json()["publisher"] == "ready")

        frames = augment.drop_frames(frames_from_capture(CAPTURE), 0.08, seed=7, at_s=5)
        write_log(frames, tmp_path / "link_fault.txt")
        sim = subprocess.Popen([PY, "tools/gateway_sim.py", "--port", str(tcp),
                                "--log", str(tmp_path / "link_fault.txt"), "--fault-at", "30", "--duration", "75"],
                               cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sim.wait(timeout=150)

        def ml_anomalies():
            rows = api.get("/api/anomalies", params={"status": "all", "session": sid}).json()
            return [a for a in rows if a["type"].startswith("ml_")]

        found = wait_for(ml_anomalies, timeout=30)
        time.sleep(6)  # a few more runner passes: still exactly one
        found = ml_anomalies()
        assert len(found) == 1, found
        a = found[0]
        assert a["type"] == "ml_can_link_termination" and a["opened_by"] == "ml-service"
        assert "ML finding" in a["description"] and "Steady frame loss" in a["description"]
        # the battery fault from --fault-at is the team's alert, not an ML anomaly
        alerts = api.get("/api/alerts").json()
        assert any(x["rule"] == "bms_fault" for x in (alerts if isinstance(alerts, list) else alerts.get("alerts", [])))
        h = mlc.get("/ml/api/health").json()
        assert h["runner"] == "ok" and h["publish"] is True

        # backend restart: the ML service keeps answering, then recovers
        stop(backend)
        assert mlc.get("/ml/api/health").status_code == 200
        backend = start_backend(tmp_path, http, tcp)
        wait_for(lambda: api.get("/api/config").status_code == 200)
        wait_for(lambda: (lambda x: x["runner"] == "ok" and x["team_db"]["readable"])(mlc.get("/ml/api/health").json()),
                 timeout=30)
        assert len(ml_anomalies()) == 1
    finally:
        for p in (sim, ml, backend):
            stop(p)
