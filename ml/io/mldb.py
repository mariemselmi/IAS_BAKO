"""The ML service's own database, var/ml.db (ARCHITECTURE "Data stores").

Only the ML service writes here. Every row that holds data or results carries
`data_source` (real, augmented or synthetic) and `transport`.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS watermarks (
    name        TEXT PRIMARY KEY,          -- 'can_frames' or 'events'
    last_id     INTEGER NOT NULL DEFAULT 0,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS windows (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   INTEGER NOT NULL,
    gateway_id   TEXT,
    window_start TEXT NOT NULL,
    window_end   TEXT NOT NULL,
    features     TEXT NOT NULL,            -- JSON
    transport    TEXT NOT NULL DEFAULT 'none',
    label        TEXT,
    data_source  TEXT NOT NULL CHECK (data_source IN ('real','augmented','synthetic')),
    UNIQUE (session_id, gateway_id, window_start, data_source)
);

CREATE TABLE IF NOT EXISTS findings (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    module        TEXT NOT NULL,
    kind          TEXT NOT NULL,
    session_id    INTEGER NOT NULL,
    chassis_id    TEXT,
    window_start  TEXT NOT NULL,
    window_end    TEXT NOT NULL,
    score         REAL,
    label         TEXT,
    severity      TEXT NOT NULL CHECK (severity IN ('info','advisory','anomaly')),
    decided_by    TEXT NOT NULL CHECK (decided_by IN ('rule','model')),
    shap_top      TEXT,                    -- JSON
    model_version TEXT,
    data_source   TEXT NOT NULL CHECK (data_source IN ('real','augmented','synthetic')),
    transport     TEXT NOT NULL DEFAULT 'none',
    extra         TEXT,                    -- JSON
    created_at    TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'open'
);
CREATE INDEX IF NOT EXISTS ix_findings_session ON findings (session_id, kind);
CREATE UNIQUE INDEX IF NOT EXISTS ux_findings
    ON findings (session_id, module, kind, COALESCE(label, ''), window_start, data_source);

CREATE TABLE IF NOT EXISTS predictions (
    session_id    INTEGER NOT NULL,
    kind          TEXT NOT NULL,           -- 'remaining_time' or 'rework_risk'
    target        TEXT NOT NULL DEFAULT '',-- operation code for rework risk
    value         REAL,
    lower         REAL,
    upper         REAL,
    model_version TEXT,
    data_source   TEXT NOT NULL CHECK (data_source IN ('real','augmented','synthetic')),
    updated_at    TEXT NOT NULL,
    PRIMARY KEY (session_id, kind, target)
);

CREATE TABLE IF NOT EXISTS consistency (
    chassis_id   TEXT NOT NULL,
    session_id   INTEGER NOT NULL,
    features     TEXT NOT NULL,            -- JSON
    bands        TEXT NOT NULL,            -- JSON
    band_origin  TEXT NOT NULL CHECK (band_origin IN ('bako','provisional')),
    in_band      INTEGER NOT NULL,
    out_of_band  TEXT,                     -- JSON list
    data_source  TEXT NOT NULL CHECK (data_source IN ('real','augmented','synthetic')),
    updated_at   TEXT NOT NULL,
    PRIMARY KEY (chassis_id, session_id)
);

CREATE TABLE IF NOT EXISTS sentences (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    finding_id   INTEGER NOT NULL REFERENCES findings(id),
    lang         TEXT NOT NULL,
    text         TEXT NOT NULL,
    written_by   TEXT NOT NULL CHECK (written_by IN ('template','llm')),
    faithful     INTEGER,                  -- result of the faithfulness check, NULL for templates
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS posts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    finding_id   INTEGER NOT NULL REFERENCES findings(id),
    posted_at    TEXT NOT NULL,
    status_code  INTEGER,
    response     TEXT,
    anomaly_id   INTEGER,
    retry_count  INTEGER NOT NULL DEFAULT 0,
    next_try_at  TEXT,                     -- set while a backend outage is being retried
    dedupe_key   TEXT                      -- session|kind|label
);

CREATE TABLE IF NOT EXISTS suspensions (
    module       TEXT PRIMARY KEY,         -- module dropped to advisory-only (false-positive budget)
    reason       TEXT NOT NULL,
    at           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fix_tags (
    intervention_id INTEGER PRIMARY KEY,
    anomaly_id      INTEGER,
    fix_code        TEXT NOT NULL,
    note            TEXT,
    tagged_by       TEXT,
    tagged_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cases (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    family       TEXT NOT NULL,
    anomaly_id   INTEGER,
    features     TEXT NOT NULL,            -- JSON
    fix_code     TEXT NOT NULL,
    recheck_ok   INTEGER,                  -- 1 when the re-check after the fix was OK
    data_source  TEXT NOT NULL CHECK (data_source IN ('real','augmented','synthetic')),
    created_at   TEXT NOT NULL,
    UNIQUE (family, anomaly_id, data_source)
);
CREATE INDEX IF NOT EXISTS ix_cases_family ON cases (family);
"""

TABLES = ("watermarks", "windows", "findings", "predictions", "consistency", "sentences", "posts",
          "fix_tags", "cases", "suspensions")


class MLDB:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.conn.execute("PRAGMA journal_mode = WAL")
            self.conn.execute("PRAGMA foreign_keys = ON")
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self.lock:
            cur = self.conn.execute(sql, tuple(params))
            self.conn.commit()
            return cur.lastrowid or cur.rowcount

    def all(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, tuple(params)).fetchall()]

    def tables(self) -> list[str]:
        return [r["name"] for r in self.all("SELECT name FROM sqlite_master WHERE type = 'table' "
                                            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]

    # ---- watermarks -------------------------------------------------------------------------
    def get_watermark(self, name: str) -> int:
        rows = self.all("SELECT last_id FROM watermarks WHERE name = ?", (name,))
        return rows[0]["last_id"] if rows else 0

    def set_watermark(self, name: str, last_id: int, now: str) -> None:
        self.execute("INSERT INTO watermarks (name, last_id, updated_at) VALUES (?,?,?) "
                     "ON CONFLICT(name) DO UPDATE SET last_id = excluded.last_id, updated_at = excluded.updated_at",
                     (name, last_id, now))
