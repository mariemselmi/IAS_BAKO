"""Write-back policy (ARCHITECTURE "Write-back policy"). Only confident, actionable faults
become backend anomalies, through POST /api/events. Everything else stays on /ml.

A finding is posted only if all of these hold, checked in this order:
- publish is on in ml/config.json (default off)
- the backend knows user `ml-service` (R2), checked at start and again until known
- severity is "anomaly" and the kind is one of POSTABLE
- the finding is real: never synthetic, augmented or replay
- it comes from a rule baseline or a promoted model (registry)
- for ML-B2, the out-of-band band is BAKO-validated (provisional bands never post)
- the module is not suspended by the false-positive budget
- no open ML anomaly with the same session, kind and label (dedupe)
- the last one with that key closed more than `cooldown_min` ago (cooldown)

A 409 (session complete) is recorded and not retried. A backend outage is recorded and
retried with back-off.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Protocol

import httpx

from ..explain.templates import render
from ..models.base import Finding

log = logging.getLogger("ml.publisher")

POSTABLE = {"ml_can_link_termination", "ml_can_link_intermittent", "ml_battery_cell_outlier",
            "ml_battery_inconsistent"}
NO_FAULT = "no fault found"


class TeamState(Protocol):
    """What the publisher needs to know about the team's anomalies (read-only)."""

    def anomalies(self, ids: list[int]) -> list[dict]: ...          # id, session_id, closed_at
    def interventions(self, anomaly_ids: list[int]) -> list[dict]: ...  # anomaly_id, action


class TeamDBState:
    def __init__(self, open_db: Callable):
        self.open_db = open_db

    def anomalies(self, ids):
        if not ids:
            return []
        with self.open_db() as db:
            marks = ",".join("?" * len(ids))
            return db.all(f"SELECT id, session_id, type, closed_at FROM anomalies WHERE id IN ({marks})", ids)

    def interventions(self, anomaly_ids):
        if not anomaly_ids:
            return []
        with self.open_db() as db:
            return db.all(f"SELECT anomaly_id, action FROM interventions WHERE anomaly_id IN "
                          f"({','.join('?' * len(anomaly_ids))})", anomaly_ids)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


class Publisher:
    def __init__(self, cfg, mldb, client, state: TeamState, promoted: Callable[[str], bool],
                 now: Callable[[], datetime] = _now):
        self.cfg, self.mldb, self.client, self.state = cfg, mldb, client, state
        self.promoted, self.now = promoted, now
        self.user = cfg.get("service_user", "ml-service")
        self.user_known: bool | None = None
        self.status = "starting"

    # ---- start-up check (R2) ---------------------------------------------------------------------
    def check_user(self) -> bool:
        try:
            self.user_known = self.user in self.client.users()
            self.status = "ready" if self.user_known else f"unknown user {self.user} (R2): not publishing"
        except (httpx.HTTPError, OSError) as e:
            self.user_known = None
            self.status = f"backend unreachable: {e.__class__.__name__}"
        return bool(self.user_known)

    # ---- decision --------------------------------------------------------------------------------
    def decide(self, f: Finding) -> str:
        """'post' or the reason it is not posted."""
        if not self.cfg.publish:
            return "publish_off"
        if f.severity != "anomaly" or f.kind not in POSTABLE:
            return "advisory"
        if f.data_source != "real" or f.transport == "replay":
            return "not_real"
        if f.decided_by == "model" and not self.promoted(f.module):
            return "not_promoted"
        if f.kind == "ml_battery_inconsistent" and not any(
                o.get("origin") == "bako" for o in f.extra.get("out_of_band", [])):
            return "provisional_band"
        if self.mldb.all("SELECT 1 FROM suspensions WHERE module = ?", (f.module,)):
            return "suspended"
        if self.user_known is not True and not self.check_user():
            return "unknown_user" if self.user_known is False else "backend_down"
        key = self.key(f)
        posts = self.mldb.all("SELECT anomaly_id, posted_at FROM posts WHERE dedupe_key = ? AND anomaly_id IS NOT NULL",
                              (key,))
        if posts:
            state = {a["id"]: a for a in self.state.anomalies([p["anomaly_id"] for p in posts])}
            if any(a["closed_at"] is None for a in state.values()):
                return "duplicate"
            last_closed = max((a["closed_at"] for a in state.values() if a["closed_at"]), default=None)
            if last_closed:
                closed = datetime.fromisoformat(last_closed.replace("Z", "+00:00"))
                if self.now() - closed < timedelta(minutes=self.cfg["cooldown_min"]):
                    return "cooldown"
        if self.mldb.all("SELECT 1 FROM posts WHERE dedupe_key = ? AND anomaly_id IS NULL AND status_code IS NULL",
                         (key,)):
            return "retry_pending"
        return "post"

    @staticmethod
    def key(f: Finding) -> str:
        return f"{f.session_id}|{f.kind}|{f.label or ''}"

    # ---- posting ---------------------------------------------------------------------------------
    def consider(self, finding_id: int, f: Finding) -> str:
        self.update_budget()
        decision = self.decide(f)
        if decision == "post":
            decision = self._post(finding_id, f)
        self.mldb.execute("UPDATE findings SET status = ? WHERE id = ?", (decision, finding_id))
        return decision

    def body(self, finding_id: int, f: Finding) -> dict:
        sentence = render(f, self.cfg.get("language", "en"), self.cfg.get("display_utc_offset_h", 1))
        return {"type": "anomaly", "session": f.session_id, "anomaly_type": f.kind, "user": self.user,
                "description": f"{sentence} [ML finding {finding_id}, {f.module} {f.model_version}]"}

    def _post(self, finding_id: int, f: Finding, post_id: int | None = None) -> str:
        now = self.now()
        try:
            r = self.client.post_event(self.body(finding_id, f))
        except (httpx.HTTPError, OSError) as e:
            retry = 0 if post_id is None else self.mldb.all("SELECT retry_count FROM posts WHERE id = ?",
                                                           (post_id,))[0]["retry_count"] + 1
            wait = min(2 ** retry * 5, 300)
            if post_id is None:
                self.mldb.execute("INSERT INTO posts (finding_id, posted_at, status_code, response, retry_count, "
                                  "next_try_at, dedupe_key) VALUES (?,?,?,?,?,?,?)",
                                  (finding_id, _iso(now), None, f"outage: {e.__class__.__name__}", retry,
                                   _iso(now + timedelta(seconds=wait)), self.key(f)))
            else:
                self.mldb.execute("UPDATE posts SET retry_count = ?, next_try_at = ?, response = ? WHERE id = ?",
                                  (retry, _iso(now + timedelta(seconds=wait)), f"outage: {e.__class__.__name__}",
                                   post_id))
            return "backend_down"
        aid = r.json().get("anomaly_id") if r.status_code == 201 else None
        values = (r.status_code, r.text[:2000], aid, None)
        if post_id is None:
            self.mldb.execute("INSERT INTO posts (finding_id, posted_at, status_code, response, anomaly_id, "
                              "next_try_at, dedupe_key) VALUES (?,?,?,?,?,?,?)",
                              (finding_id, _iso(now), *values, self.key(f)))
        else:
            self.mldb.execute("UPDATE posts SET posted_at = ?, status_code = ?, response = ?, anomaly_id = ?, "
                              "next_try_at = ? WHERE id = ?", (_iso(now), *values, post_id))
        if r.status_code == 201:
            log.info("posted %s for session %s as anomaly %s", f.kind, f.session_id, aid)
            return "posted"
        return "session_complete" if r.status_code == 409 else f"rejected_{r.status_code}"

    def retry_pending(self, load: Callable[[int], Finding]) -> int:
        """Retry posts that failed on a backend outage, once their back-off has passed."""
        now = _iso(self.now())
        done = 0
        for p in self.mldb.all("SELECT id, finding_id FROM posts WHERE status_code IS NULL AND next_try_at <= ?",
                               (now,)):
            result = self._post(p["finding_id"], load(p["finding_id"]), post_id=p["id"])
            self.mldb.execute("UPDATE findings SET status = ? WHERE id = ?", (result, p["finding_id"]))
            done += result == "posted"
        return done

    # ---- false-positive budget --------------------------------------------------------------------
    def update_budget(self) -> None:
        """Suspend a module whose ML anomalies were closed as 'no fault found' more than
        `fp_budget_per_build` times on one build."""
        posts = self.mldb.all("SELECT p.anomaly_id, f.module, f.session_id FROM posts p JOIN findings f "
                              "ON f.id = p.finding_id WHERE p.anomaly_id IS NOT NULL")
        if not posts:
            return
        by_id = {p["anomaly_id"]: p for p in posts}
        notes = {t["anomaly_id"]: (t["note"] or "") for t in self.mldb.all("SELECT anomaly_id, note FROM fix_tags")}
        nff: dict[tuple[str, int], int] = {}
        for iv in self.state.interventions(list(by_id)):
            text = f"{iv.get('action', '')} {notes.get(iv['anomaly_id'], '')}".lower()
            if NO_FAULT in text:
                p = by_id[iv["anomaly_id"]]
                nff[(p["module"], p["session_id"])] = nff.get((p["module"], p["session_id"]), 0) + 1
        for (module, session_id), n in nff.items():
            if n > self.cfg["fp_budget_per_build"]:
                self.mldb.execute("INSERT OR IGNORE INTO suspensions (module, reason, at) VALUES (?,?,?)",
                                  (module, f"{n} 'no fault found' closures on session {session_id}", _iso(self.now())))
