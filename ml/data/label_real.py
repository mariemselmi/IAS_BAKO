"""Label real CAN windows per session from ml/data/sessions.json.

Every window gets the label, transport and data source of its session. A session that
matches no entry keeps label None, transport "none" and data source "real".

    python -m ml.data.label_real --team-db var/bako.db            # windows into var/ml.db
    python -m ml.data.label_real --capture iss-capture             # straight from a capture file

The team DB is opened read-only; results go to the ML database only.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ..config import ML_DIR, ROOT
from ..features.can_windows import FEATURES, window_features
from ..features.frames import FRAME_COLUMNS, from_epoch, load_frames, load_phase_events

SESSIONS = ML_DIR / "data" / "sessions.json"
UNKNOWN = {"key": None, "label": None, "transport": "none", "data_source": "real"}


def load_labels(path: str | Path = SESSIONS) -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))["sessions"]


def match(session: dict, labels: list[dict], gateway_id: str | None = None) -> dict:
    """The labels entry for a team-DB session, or UNKNOWN."""
    for e in labels:
        if e.get("chassis") and e["chassis"] == session.get("chassis_id") and \
                (not e.get("gateway") or e["gateway"] == gateway_id):
            return e
    return UNKNOWN


def frames_from_capture(path: str | Path, session_id: int = 0, gateway_id: str = "capture",
                        start: datetime = datetime(2026, 11, 23, 9, 0, tzinfo=timezone.utc)) -> pd.DataFrame:
    """A capture log file as a frames DataFrame, times = start + log offset (no backend involved)."""
    from src.replay import read_log

    frames = list(read_log(Path(path)))
    t0 = start.timestamp() - frames[0].ts_ms / 1000.0
    rows = [(session_id, gateway_id, None, t0 + f.ts_ms / 1000.0, f.can_id & 0x1FFFFFFF, f.data.hex().upper())
            for f in frames]
    df = pd.DataFrame(rows, columns=FRAME_COLUMNS)
    df["server_time"] = [from_epoch(t) for t in df["t"]]
    return df


def label_session(db, session: dict, labels: list[dict], window_s: float = 10, step_s: float = 2) -> pd.DataFrame:
    """Labelled windows for one team-DB session (one block per gateway)."""
    frames = load_frames(db, session["session_id"])
    phases = load_phase_events(db, session["session_id"])
    out = []
    for gw, f in frames.groupby("gateway_id", sort=True):
        e = match(session, labels, gw)
        w = window_features(f.reset_index(drop=True), window_s, step_s, phases, transport=e["transport"],
                            data_source=e["data_source"], label=e["label"])
        w["chassis_id"] = session["chassis_id"]
        w["capture_key"] = e["key"]
        out.append(w)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def label_capture(key: str, labels: list[dict] | None = None, window_s: float = 10, step_s: float = 2) -> pd.DataFrame:
    """Labelled windows straight from a capture file listed in sessions.json."""
    e = next(x for x in (labels or load_labels()) if x["key"] == key)
    if not e.get("available") or not e.get("capture"):
        raise FileNotFoundError(f"capture {key!r} is not in the repository yet (R4)")
    frames = frames_from_capture(ROOT / e["capture"])
    w = window_features(frames, window_s, step_s, None, transport=e["transport"], data_source=e["data_source"],
                        label=e["label"])
    w["capture_key"] = key
    return w


def store_windows(mldb, windows: pd.DataFrame) -> int:
    """Write windows into ml.db (idempotent on session, gateway, start and source)."""
    n = 0
    for r in windows.to_dict("records"):
        feats = {k: (None if pd.isna(r[k]) else r[k]) for k in FEATURES if k in r}
        mldb.execute(
            "INSERT OR REPLACE INTO windows (session_id, gateway_id, window_start, window_end, features, transport, "
            "label, data_source) VALUES (?,?,?,?,?,?,?,?)",
            (int(r["session_id"]), r["gateway_id"], r["window_start"], r["window_end"], json.dumps(feats),
             r["transport"], r["label"], r["data_source"]))
        n += 1
    return n


def main(argv: list[str] | None = None) -> None:
    from .. import config
    from ..io.mldb import MLDB
    from ..io.teamdb import TeamDB

    ap = argparse.ArgumentParser(prog="python -m ml.data.label_real", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--team-db")
    ap.add_argument("--ml-db")
    ap.add_argument("--capture", help="key in sessions.json: window a capture file and print a summary")
    args = ap.parse_args(argv)
    cfg = config.load(team_db=args.team_db, ml_db=args.ml_db)
    if args.capture:
        w = label_capture(args.capture, window_s=cfg["window_s"], step_s=cfg["step_s"])
        print(w[["window_start", "capture_rate", "repeat_ratio", "longest_silence_s", "types_present"]].describe())
        return
    labels = load_labels()
    mldb = MLDB(cfg.resolve("ml_db"))
    with TeamDB.open(cfg.resolve("team_db")) as db:
        for s in db.sessions():
            w = label_session(db, s, labels, cfg["window_s"], cfg["step_s"])
            n = store_windows(mldb, w) if len(w) else 0
            print(f"session {s['session_id']} ({s['chassis_id']}): {n} windows, "
                  f"label {w['label'].iloc[0] if len(w) else None}")
    mldb.close()


if __name__ == "__main__":
    main()
