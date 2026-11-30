"""Test fixtures. The team database is always built by the team's own backend code:
a session is opened through their API, and the real BAKO capture is fed line by line
through their gateway ingest, formatted by their simulator's `frame_line`
(ml.pipeline.team_replay). No hand-written SQL touches the team schema.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ml.data.label_real import frames_from_capture  # noqa: E402
from ml.pipeline.team_replay import GATEWAY, START, TeamRun, team_session  # noqa: E402

CAPTURE = ROOT / "data" / "raw" / "bms_log_car_Bako.txt"
CHASSIS = "BK26-0146"
__all__ = ["CAPTURE", "CHASSIS", "GATEWAY", "ROOT", "START", "TeamRun"]


@pytest.fixture(scope="session")
def team_env(tmp_path_factory):
    """A running team backend (in process) whose DB holds one session with the real capture.

    The backend's connection stays open for the whole test session, as it would on the
    plant laptop, so the WAL files exist and read-only opens work.
    """
    frames = frames_from_capture(CAPTURE, gateway_id=GATEWAY, start=START)
    with team_session(frames, tmp_path_factory.mktemp("team"), chassis=CHASSIS) as run:
        yield run
