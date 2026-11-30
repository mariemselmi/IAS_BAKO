"""Test fixtures. The team database is always built by the team's own backend code:
a session is opened through their API, and the real BAKO capture is fed line by line
through their gateway ingest, formatted by their simulator's `frame_line`. No
hand-written SQL touches the team schema.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend import clock  # noqa: E402
from backend.main import create_app  # noqa: E402
from backend.runtime import Runtime  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from src.replay import read_log  # noqa: E402
from tools.gateway_sim import frame_line  # noqa: E402

CAPTURE = ROOT / "data" / "raw" / "bms_log_car_Bako.txt"
GATEWAY = "esp32-bms-001"
CHASSIS = "BK26-0146"
START = datetime(2026, 11, 23, 9, 0, 0, tzinfo=timezone.utc)


@dataclass
class TeamEnv:
    rt: Runtime
    client: TestClient
    db_path: Path
    session_id: int
    frames_sent: int


def replay_capture(rt: Runtime, path: Path = CAPTURE, gateway: str = GATEWAY) -> int:
    """Feed the recorded capture through the backend ingest at its own timing (server clock moved by hand)."""
    frames = list(read_log(path))
    rt.ingest.handle_line(None, f"HELLO {gateway}")
    last_ms = frames[0].ts_ms
    since_tick = 0.0
    for f in frames:
        dt = (f.ts_ms - last_ms) / 1000.0
        last_ms = f.ts_ms
        clock.advance(dt)
        since_tick += dt
        if since_tick >= 1.0:
            rt.tick()
            since_tick = 0.0
        rt.ingest.handle_line(gateway, frame_line(f.can_id & 0x1FFFFFFF, f.data))
    rt.tick()
    rt.ingest.flush()
    return len(frames)


@pytest.fixture(scope="session")
def team_env(tmp_path_factory):
    """A running team backend (in process) whose DB holds one session with the real capture.

    The backend's connection stays open for the whole test session, as it would on the
    plant laptop, so the WAL files exist and read-only opens work.
    """
    tmp = tmp_path_factory.mktemp("team")
    db_path = tmp / "bako.db"
    clock.freeze(START)
    rt = Runtime(db_path, data_dir=tmp / "var")
    rt.auto_reports = False
    app = create_app(rt, start_background=False)
    with TestClient(app) as client:
        r = client.post("/api/sessions", json={"chassis": CHASSIS, "model": "BAKO-B1", "gateway": GATEWAY,
                                               "manager_id": "mgr-01"})
        assert r.status_code == 201, r.text
        sid = r.json()["session_id"]
        for body in ({"type": "phase_change", "session": sid, "phase": 3},
                     {"type": "operation_start", "session": sid, "operation": "P3-BMS-CONNECT"}):
            r = client.post("/api/events", json=body)
            assert r.status_code == 201, r.text
        sent = replay_capture(rt)
        r = client.post("/api/events", json={"type": "operation_end", "session": sid, "operation": "P3-BMS-CONNECT",
                                             "result": "ok", "confirmed_by": "op-07"})
        assert r.status_code == 201, r.text
        yield TeamEnv(rt, client, db_path, sid, sent)
    clock.freeze(None)
    rt.db.close()
