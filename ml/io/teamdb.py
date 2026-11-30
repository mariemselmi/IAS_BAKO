"""Read-only access to the team's database (var/bako.db).

The live file is always opened with `mode=ro`, so any write fails inside SQLite.
The backend runs the file in WAL mode. A read-only connection needs the -wal and
-shm files, which exist while the backend runs. When the backend is stopped they
may be gone and the open fails: we wait and retry.

Offline work (training, replay) uses `snapshot()`: it copies the database through
SQLite's backup API (so rows still in the WAL are included) and opens the copy with
`immutable=1`. The live file is never opened as immutable.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

log = logging.getLogger("ml.teamdb")

TABLES = ("sessions", "events", "can_frames", "measurements", "anomalies", "interventions", "gaps")


class TeamDBUnavailable(RuntimeError):
    """The team database could not be opened after all retries."""


def _uri(path: Path, **params: str) -> str:
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return f"{path.resolve().as_uri()}?{query}"


def _connect(uri: str) -> sqlite3.Connection:
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # The open is lazy: this first read is what fails when the WAL files are missing.
    conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    return conn


class TeamDB:
    def __init__(self, conn: sqlite3.Connection, path: Path, immutable: bool = False):
        self.conn = conn
        self.path = path
        self.immutable = immutable

    # ---- opening ----------------------------------------------------------------------------
    @classmethod
    def open(cls, path: str | Path, attempts: int = 10, wait_s: float = 1.0, max_wait_s: float = 30.0,
             sleep=time.sleep) -> TeamDB:
        """Open the live database read-only, waiting and retrying while it cannot be opened."""
        path = Path(path)
        uri = _uri(path, mode="ro")
        delay = wait_s
        last: Exception | None = None
        for i in range(1, attempts + 1):
            try:
                if not path.exists():
                    raise sqlite3.OperationalError(f"{path} does not exist yet")
                return cls(_connect(uri), path)
            except sqlite3.OperationalError as e:
                last = e
                log.warning("team DB not readable (attempt %d/%d): %s", i, attempts, e)
                if i < attempts:
                    sleep(delay)
                    delay = min(delay * 2, max_wait_s)
        raise TeamDBUnavailable(f"could not open {path} read-only: {last}")

    @classmethod
    def snapshot(cls, path: str | Path, dest: str | Path) -> TeamDB:
        """Copy the live database to `dest` and open the copy with immutable=1 (offline use only)."""
        src = cls.open(path, attempts=1)
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest.unlink()
        out = sqlite3.connect(dest)
        try:
            src.conn.backup(out)
            out.execute("PRAGMA journal_mode = DELETE")  # a single self-contained file
        finally:
            out.close()
            src.close()
        return cls(_connect(_uri(dest, immutable="1")), dest, immutable=True)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> TeamDB:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---- generic reads ----------------------------------------------------------------------
    def all(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, tuple(params)).fetchall()]

    def scalar(self, sql: str, params: Iterable[Any] = ()) -> Any:
        r = self.conn.execute(sql, tuple(params)).fetchone()
        return r[0] if r else None

    # ---- watermark queries ------------------------------------------------------------------
    def max_frame_id(self) -> int:
        return self.scalar("SELECT COALESCE(MAX(id), 0) FROM can_frames")

    def max_event_id(self) -> int:
        return self.scalar("SELECT COALESCE(MAX(event_id), 0) FROM events")

    def frames_after(self, last_id: int, limit: int = 5000, session_id: int | None = None) -> list[dict]:
        """CAN frames with id > last_id, oldest first."""
        if session_id is None:
            return self.all("SELECT * FROM can_frames WHERE id > ? ORDER BY id LIMIT ?", (last_id, limit))
        return self.all("SELECT * FROM can_frames WHERE id > ? AND session_id = ? ORDER BY id LIMIT ?",
                        (last_id, session_id, limit))

    def events_after(self, last_id: int, limit: int = 5000, session_id: int | None = None) -> list[dict]:
        """Events with event_id > last_id, oldest first."""
        if session_id is None:
            return self.all("SELECT * FROM events WHERE event_id > ? ORDER BY event_id LIMIT ?", (last_id, limit))
        return self.all("SELECT * FROM events WHERE event_id > ? AND session_id = ? ORDER BY event_id LIMIT ?",
                        (last_id, session_id, limit))

    def sessions(self, status: str | None = None) -> list[dict]:
        if status:
            return self.all("SELECT * FROM sessions WHERE status = ? ORDER BY session_id", (status,))
        return self.all("SELECT * FROM sessions ORDER BY session_id")
