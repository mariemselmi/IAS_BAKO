"""var/ml_synth.db: the synthetic fleet only. Read by training and the Module C demo.
The publisher never imports this module or opens this file."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS synthetic_builds (
    build_id     INTEGER PRIMARY KEY,
    variant      TEXT NOT NULL,
    total_min    REAL NOT NULL,
    data_source  TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_source = 'synthetic')
);
CREATE TABLE IF NOT EXISTS synthetic_events (
    build_id     INTEGER NOT NULL REFERENCES synthetic_builds(build_id),
    seq          INTEGER NOT NULL,
    operation    TEXT NOT NULL,
    phase        INTEGER NOT NULL,
    station      TEXT NOT NULL,
    target_min   REAL NOT NULL,
    wait_min     REAL NOT NULL,
    start_min    REAL NOT NULL,
    end_min      REAL NOT NULL,
    result       TEXT NOT NULL,
    rework_min   REAL NOT NULL,
    data_source  TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_source = 'synthetic'),
    PRIMARY KEY (build_id, seq)
);
"""


class SynthDB:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def reset(self) -> None:
        self.conn.executescript("DELETE FROM synthetic_events; DELETE FROM synthetic_builds; DELETE FROM meta;")

    def set_meta(self, key: str, value) -> None:
        self.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?,?)", (key, json.dumps(value)))
        self.conn.commit()

    def meta(self, key: str):
        r = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return json.loads(r[0]) if r else None

    def all(self, sql: str, params=()) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, tuple(params)).fetchall()]

    def close(self) -> None:
        self.conn.close()
