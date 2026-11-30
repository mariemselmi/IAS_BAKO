"""Run frames through the team's own backend, in process, with its server clock moved by hand.

Used to build team databases for tests and to measure the team's existing rules (gap
detection, alerts) as baselines. Nothing here writes to a team database the backend did
not create itself: each run gets a fresh database in a folder the caller gives.

The team's code is imported, never copied: backend Runtime and API, tools.gateway_sim.frame_line.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ..config import ROOT

START = datetime(2026, 11, 23, 9, 0, 0, tzinfo=timezone.utc)
GATEWAY = "esp32-bms-001"


def _team():
    import sys

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from backend import clock
    from backend.main import create_app
    from backend.runtime import Runtime
    from tools.gateway_sim import frame_line
    return clock, create_app, Runtime, frame_line


def feed_frames(rt, frames: pd.DataFrame, gateway: str = GATEWAY) -> int:
    """Send HELLO then every frame at its own timing (offsets from the first frame), ticking every second."""
    clock, _, _, frame_line = _team()
    rt.ingest.handle_line(None, f"HELLO {gateway}")
    t = frames["t"].to_numpy(dtype=float)
    since_tick = 0.0
    last = t[0] if len(t) else 0.0
    for ti, cid, data in zip(t, frames["can_id"], frames["data"], strict=True):
        dt = float(ti - last)
        last = ti
        # move the clock in steps of at most 1 s so the backend's 1 s tick runs during silences
        while dt > 1e-12:
            step = min(dt, 1.0 - since_tick)
            clock.advance(step)
            dt -= step
            since_tick += step
            if since_tick >= 1.0 - 1e-9:
                rt.tick()
                since_tick = 0.0
        rt.ingest.handle_line(gateway, frame_line(int(cid) & 0x1FFFFFFF, bytes.fromhex(data)))
    rt.tick()
    rt.ingest.flush()
    return len(t)


@dataclass
class TeamRun:
    rt: object
    client: object
    db_path: Path
    session_id: int
    frames_sent: int
    can_start: str      # server time from which the team's gap rule expects CAN frames


class team_session:
    """Context manager: a team backend with one open session, BMS connected, frames fed.

        with team_session(frames, tmp_dir) as run:
            run.rt.db.all("SELECT * FROM gaps")
    """

    def __init__(self, frames: pd.DataFrame, folder: str | Path, chassis: str = "BK26-0146",
                 gateway: str = GATEWAY, start: datetime = START, bms_connected_before: bool = True):
        self.frames, self.folder, self.chassis, self.gateway = frames, Path(folder), chassis, gateway
        self.start, self.before = start, bms_connected_before

    def __enter__(self) -> TeamRun:
        from fastapi.testclient import TestClient

        clock, create_app, Runtime, _ = _team()
        self._clock = clock
        self._prev = clock._frozen  # restore the caller's clock afterwards (tests share it)
        clock.freeze(self.start)
        self.folder.mkdir(parents=True, exist_ok=True)
        db_path = self.folder / "bako.db"
        rt = Runtime(db_path, data_dir=self.folder / "var")
        rt.auto_reports = False
        self._client_cm = TestClient(create_app(rt, start_background=False))
        c = self._client_cm.__enter__()
        r = c.post("/api/sessions", json={"chassis": self.chassis, "model": "BAKO-B1", "gateway": self.gateway,
                                          "manager_id": "mgr-01"})
        assert r.status_code == 201, r.text
        sid = r.json()["session_id"]
        steps = [{"type": "phase_change", "session": sid, "phase": 3},
                 {"type": "operation_start", "session": sid, "operation": "P3-BMS-CONNECT"}]
        end = {"type": "operation_end", "session": sid, "operation": "P3-BMS-CONNECT", "result": "ok",
               "confirmed_by": "op-07"}
        if self.before:
            steps.append(end)
        for body in steps:
            r = c.post("/api/events", json=body)
            assert r.status_code == 201, r.text
        can_start = clock.iso()
        sent = feed_frames(rt, self.frames, self.gateway)
        if not self.before:
            r = c.post("/api/events", json=end)
            assert r.status_code == 201, r.text
        self.run = TeamRun(rt, c, db_path, sid, sent, can_start)
        return self.run

    def __exit__(self, *exc) -> None:
        self._client_cm.__exit__(*exc)
        self.run.rt.db.close()
        self._clock.freeze(self._prev)


def team_gap_alarms(frames: pd.DataFrame, folder: str | Path) -> list[dict]:
    """The team's live gap rule on these frames: every can_missing or gateway_offline gap it raised.
    `t_s` is when the rule raised it (its 'gap' event), in seconds from the first frame (= START)."""
    import json

    with team_session(frames, folder) as run:
        rows = run.rt.db.all("SELECT timestamp, payload FROM events WHERE type = 'gap' ORDER BY event_id")
    out = []
    for r in rows:
        p = json.loads(r["payload"])
        if p["kind"] in ("can_missing", "gateway_offline"):
            out.append({"kind": p["kind"], "key": p.get("key"),
                        "t_s": pd.Timestamp(r["timestamp"]).timestamp() - START.timestamp()})
    return out
