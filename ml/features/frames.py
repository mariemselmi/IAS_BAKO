"""Shared helpers: CAN frames from the team DB as a DataFrame, and the nominal message periods.

A frames DataFrame has one row per frame, sorted by time:
    session_id, gateway_id, server_time (ISO str), t (float, unix seconds), can_id (int), data (hex str)
Augmentation keeps the same columns, so features run the same on real and augmented frames.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import pandas as pd

from ..config import ROOT

REFERENCE = ROOT / "config" / "reference.json"

FRAME_COLUMNS = ["session_id", "gateway_id", "server_time", "t", "can_id", "data"]

PACK = 0x18FF28F4
EXTREMES = 0x18FE28F4
TEMPS = 0x18B428F4
CHARGE = 0x18FFE5F4
CELL_IDS = (0x18C828F4, 0x18C928F4, 0x18CA28F4, 0x18CB28F4, 0x18CC28F4)


@lru_cache(maxsize=4)
def nominal_periods_ms(path: str | Path = REFERENCE) -> dict[int, int]:
    """CAN id -> nominal period in ms for the battery messages, read from the team's reference data."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {int(m["can_id"], 16): int(m["period_ms"]) for m in data["can"]["messages"]}


def source_of(frames: pd.DataFrame, default: str = "real") -> str:
    """The data source of a frames DataFrame: augmented frames always win over the caller's default."""
    if "data_source" in frames and len(frames):
        values = set(frames["data_source"].dropna())
        for s in ("synthetic", "augmented"):
            if s in values:
                return s
    return default


def to_epoch(server_time: pd.Series) -> pd.Series:
    # Via total_seconds, not astype(int64): pandas 3 may parse at us resolution, so the int unit varies.
    dt = pd.to_datetime(server_time, utc=True, format="ISO8601")
    return (dt - pd.Timestamp(0, tz="UTC")).dt.total_seconds()


def from_epoch(t: float) -> str:
    return pd.Timestamp(t, unit="s", tz="UTC").isoformat(timespec="milliseconds")


def frames_frame(rows: list[dict]) -> pd.DataFrame:
    """Rows from the team's can_frames table -> a sorted frames DataFrame."""
    if not rows:
        return pd.DataFrame(columns=FRAME_COLUMNS)
    df = pd.DataFrame(rows)
    df["t"] = to_epoch(df["server_time"])
    df["can_id"] = df["can_id"].astype("int64") & 0x1FFFFFFF
    return df.sort_values(["t", "id"] if "id" in df else ["t"], kind="stable")[FRAME_COLUMNS].reset_index(drop=True)


def load_frames(db, session_id: int) -> pd.DataFrame:
    """All CAN frames of one session from a TeamDB."""
    rows = db.all("SELECT id, session_id, gateway_id, server_time, can_id, data FROM can_frames "
                  "WHERE session_id = ? ORDER BY id", (session_id,))
    return frames_frame(rows)


def load_phase_events(db, session_id: int) -> pd.DataFrame:
    """(t, phase) for every event of the session that carries a phase, oldest first."""
    rows = db.all("SELECT timestamp, phase FROM events WHERE session_id = ? AND phase IS NOT NULL "
                  "ORDER BY event_id", (session_id,))
    df = pd.DataFrame(rows, columns=["timestamp", "phase"])
    df["t"] = to_epoch(df["timestamp"]) if len(df) else pd.Series(dtype=float)
    return df[["t", "phase"]]
