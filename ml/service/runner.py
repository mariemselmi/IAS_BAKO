"""The online loop: every `poll_interval_s`, read only rows newer than the watermarks, compute
features, run the detectors, explain, store findings and sentences in ml.db, and hand
anomaly findings to the publisher. It never trains: models come from the registry, and a
module whose model is not promoted runs its rule baseline.

If the team database cannot be opened (backend stopped, WAL files gone), the pass is skipped
and the next one tries again.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timezone

import pandas as pd

from ..config import ML_DIR
from ..data.label_real import load_labels, match
from ..explain.narrator import reword
from ..explain.templates import render
from ..features.battery import cell_points, consistency_features
from ..features.can_windows import window_features
from ..features.frames import REFERENCE, frames_frame, to_epoch
from ..io.teamdb import TeamDB, TeamDBUnavailable
from ..models.base import Finding
from ..models.change_points import ChangePointDetector, Cusum
from ..models.consistency import ConsistencyCheck
from ..models.consistency import store as store_consistency
from ..models.recommender import Recommender, build_cases
from ..models.remaining_time import heuristic
from ..models.rules import LinkRuleClassifier, RobustZCellRule
from ..pipeline import registry

log = logging.getLogger("ml.runner")
ARTIFACTS = ML_DIR / "artifacts"


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_detectors(cfg, registry_path=registry.REGISTRY) -> dict:
    """Promoted models from the registry, otherwise the rule baselines."""
    reg = registry.load(registry_path)
    th = cfg.get("thresholds", {})
    out: dict = {}
    a1 = reg.get("ML-A1", {})
    if a1.get("promoted"):
        from ..models.link_state import LinkStateModel
        out["link"] = LinkStateModel.load(str(ARTIFACTS / f"ML-A1-{a1['version']}.joblib"))
    else:
        out["link"] = LinkRuleClassifier(sustain_s=th.get("ML-A1", {}).get("sustain_s", 30))
    a2 = th.get("ML-A2", {})
    out["change"] = ChangePointDetector(
        capture=Cusum(a2.get("capture_target", 1.0), a2.get("capture_k", 0.025), a2.get("capture_h", 0.10), "down",
                      a2.get("rearm_steps", 3)),
        repeats=Cusum(0.0, a2.get("repeat_k", 0.05), a2.get("repeat_h", 0.20), "up", a2.get("rearm_steps", 3)))
    b1 = reg.get("ML-B1", {})
    if b1.get("promoted"):
        from ..models.cell_outliers import CellOutlierModel
        out["cell"] = CellOutlierModel.load(str(ARTIFACTS / f"ML-B1-{b1['version']}.joblib"))
    else:
        out["cell"] = RobustZCellRule(threshold=th.get("ML-B1", {}).get("robust_z", 3.0),
                                      consecutive=th.get("ML-B1", {}).get("consecutive_snapshots", 3))
    out["consistency"] = ConsistencyCheck()
    out["recommender"] = Recommender()
    out["promoted"] = {m: bool(e.get("promoted")) for m, e in reg.items()}
    return out


class Runner:
    def __init__(self, cfg, mldb, publisher=None, registry_path=registry.REGISTRY,
                 on_finding: Callable[[dict], None] | None = None):
        self.cfg, self.mldb, self.publisher = cfg, mldb, publisher
        self.det = load_detectors(cfg, registry_path)
        self.labels = load_labels()
        self.reference = json.loads(REFERENCE.read_text(encoding="utf-8"))
        self.on_finding = on_finding
        self.status = "starting"
        self.last_pass: str | None = None
        self.lag_s: float | None = None
        self.lock = threading.Lock()

    # ---- storage -----------------------------------------------------------------------------------
    def store(self, f: Finding) -> int | None:
        """Insert a finding (ignored if already stored). Returns its id when new."""
        cur = self.mldb.conn.execute(
            "INSERT OR IGNORE INTO findings (module, kind, session_id, chassis_id, window_start, window_end, score, "
            "label, severity, decided_by, shap_top, model_version, data_source, transport, extra, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f.module, f.kind, f.session_id, f.chassis_id, f.window_start, f.window_end, f.score, f.label, f.severity,
             f.decided_by, json.dumps(f.shap_top), f.model_version, f.data_source, f.transport,
             json.dumps(f.extra, default=str), _iso_now()))
        self.mldb.conn.commit()
        if not cur.rowcount:
            return None
        fid = cur.lastrowid
        for lang in ("en", "fr"):
            template = render(f, lang, self.cfg.get("display_utc_offset_h", 1))
            text, written_by, ok = reword(f, template, lang, self.cfg)  # template unless a local LLM passes the check
            self.mldb.execute("INSERT INTO sentences (finding_id, lang, text, written_by, faithful, created_at) "
                              "VALUES (?,?,?,?,?,?)", (fid, lang, text, written_by, ok, _iso_now()))
        return fid

    def load(self, finding_id: int) -> Finding:
        r = self.mldb.all("SELECT * FROM findings WHERE id = ?", (finding_id,))[0]
        return finding_from_row(r)

    # ---- one pass --------------------------------------------------------------------------------
    def step(self) -> dict:
        with self.lock:
            return self._step()

    def _step(self) -> dict:
        try:
            db = TeamDB.open(self.cfg.resolve("team_db"), attempts=1)
        except TeamDBUnavailable as e:
            self.status = f"waiting for team DB: {e}"
            return {"status": "waiting", "new": 0}
        new = 0
        try:
            if self.publisher is not None and self.publisher.user_known is None:
                self.publisher.check_user()
            wf, we = self.mldb.get_watermark("can_frames"), self.mldb.get_watermark("events")
            max_f, max_e = db.max_frame_id(), db.max_event_id()
            frame_sessions = [r["session_id"] for r in db.all(
                "SELECT DISTINCT session_id FROM can_frames WHERE id > ? AND session_id IS NOT NULL", (wf,))]
            new_events = db.events_after(we, limit=100_000)
            event_sessions = sorted({e["session_id"] for e in new_events if e["session_id"]})
            sessions = {s["session_id"]: s for s in db.sessions()}
            for sid in frame_sessions:
                if sid in sessions:
                    new += self._can_session(db, sessions[sid])
            for sid in event_sessions:
                if sid in sessions:
                    self._predictions(db, sessions[sid])
            new += self._suggestions(db, [e for e in new_events if e["type"] == "anomaly"], sessions)
            build_cases(db, self.mldb)
            if self.publisher is not None:
                self.publisher.retry_pending(self.load)
            latest = db.scalar("SELECT MAX(server_time) FROM can_frames")
            self.mldb.set_watermark("can_frames", max_f, _iso_now())
            self.mldb.set_watermark("events", max_e, _iso_now())
            self.lag_s = 0.0 if latest is None else max(
                0.0, (datetime.now(timezone.utc) - datetime.fromisoformat(latest)).total_seconds())
            self.status = "ok"
            self.last_pass = _iso_now()
        finally:
            db.close()
        return {"status": "ok", "new": new}

    def _context(self, session: dict, gateway: str | None) -> dict:
        e = match(session, self.labels, gateway)
        return {"session_id": session["session_id"], "chassis_id": session["chassis_id"], "model": session["model"],
                "transport": e["transport"], "data_source": e["data_source"]}

    def _emit(self, f: Finding) -> int:
        fid = self.store(f)
        if fid is None:
            return 0
        if self.publisher is not None:
            self.publisher.consider(fid, f)
        if self.on_finding:
            self.on_finding({"id": fid, **finding_dict(f), "sentence": render(f, self.cfg.get("language", "en"))})
        return 1

    def _can_session(self, db: TeamDB, session: dict) -> int:
        sid = session["session_id"]
        first = db.scalar("SELECT MIN(server_time) FROM can_frames WHERE session_id = ?", (sid,))
        last = db.scalar("SELECT MAX(server_time) FROM can_frames WHERE session_id = ?", (sid,))
        if first is None:
            return 0
        t_first, t_last = (float(to_epoch(pd.Series([x])).iloc[0]) for x in (first, last))
        step, horizon = self.cfg["step_s"], self.cfg.get("runner_horizon_s", 900)
        anchor = t_first + max(0, int((t_last - horizon - t_first) // step)) * step
        rows = db.all("SELECT id, session_id, gateway_id, server_time, can_id, data FROM can_frames "
                      "WHERE session_id = ? AND server_time >= ? ORDER BY id",
                      (sid, pd.Timestamp(anchor, unit="s", tz="UTC").isoformat(timespec="milliseconds")))
        frames = frames_frame(rows)
        ev = pd.DataFrame(db.events_after(0, limit=100_000, session_id=sid))
        events = None
        if len(ev):
            events = ev.assign(t=to_epoch(ev["timestamp"]))[["t", "type", "operation"]]
        phases = ev.assign(t=to_epoch(ev["timestamp"]))[["t", "phase"]].dropna() if len(ev) else None
        new = 0
        for gw, f in frames.groupby("gateway_id"):
            f = f.reset_index(drop=True)
            ctx = self._context(session, gw)
            w = window_features(f, self.cfg["window_s"], step, phases, transport=ctx["transport"],
                                data_source=ctx["data_source"], start=anchor)
            if len(w):
                link = self.det["link"]
                found = link.explain(w, link.detect(w, ctx))
                found += self.det["change"].detect(w, {**ctx, "events": events})
                for x in found:
                    new += self._emit(x)
            pts = cell_points(f, transport=ctx["transport"], data_source=ctx["data_source"])
            if len(pts):
                cell = self.det["cell"]
                for x in cell.explain(pts, cell.detect(pts, ctx)):
                    new += self._emit(x)
            new += self._consistency(db, session, gw, ctx)
        return new

    def _consistency(self, db: TeamDB, session: dict, gateway: str, ctx: dict) -> int:
        """ML-B2 once per session and gateway, when the first `consistency_window_s` of battery data
        are in, or when at least `consistency_min_snapshots` cell snapshots exist."""
        if self.mldb.all("SELECT 1 FROM consistency WHERE session_id = ? AND chassis_id = ?",
                         (session["session_id"], session["chassis_id"])):
            return 0
        win = self.cfg.get("consistency_window_s", 300)
        rows = db.all("SELECT id, session_id, gateway_id, server_time, can_id, data FROM can_frames "
                      "WHERE session_id = ? AND gateway_id = ? ORDER BY id", (session["session_id"], gateway))
        frames = frames_frame(rows)
        span = float(frames["t"].iloc[-1] - frames["t"].iloc[0]) if len(frames) else 0.0
        feats = consistency_features(frames, window_s=win, transport=ctx["transport"],
                                     data_source=ctx["data_source"])
        if span < win and feats.get("n_snapshots", 0) < self.cfg.get("consistency_min_snapshots", 20):
            return 0
        f = self.det["consistency"].detect(feats, {**ctx, "window_end": feats["window_start"]})[0]
        store_consistency(self.mldb, f, _iso_now())
        return self._emit(f)

    def _predictions(self, db: TeamDB, session: dict) -> None:
        events = db.events_after(0, limit=100_000, session_id=session["session_id"])
        h = heuristic(self.reference, session["model"], events)
        self.mldb.execute("INSERT OR REPLACE INTO predictions (session_id, kind, target, value, lower, upper, "
                          "model_version, data_source, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                          (session["session_id"], "remaining_time", "", h["remaining_min"], None, None, "heuristic-1",
                           "real", _iso_now()))

    def _suggestions(self, db: TeamDB, anomaly_events: list[dict], sessions: dict) -> int:
        cases = self.mldb.all("SELECT * FROM cases")
        new = 0
        for e in anomaly_events:
            p = json.loads(e["payload"] or "{}")
            s = sessions.get(e["session_id"])
            if not s or not p.get("anomaly_id"):
                continue
            kind = p.get("anomaly_type") or "other"
            sug = self.det["recommender"].suggest(kind, {"type": kind, "phase": e.get("phase"),
                                                         "station": e.get("station")}, cases)
            f = self.det["recommender"].finding({"session_id": s["session_id"], "chassis_id": s["chassis_id"],
                                                 "opened_at": e["timestamp"], "kind": kind}, sug,
                                                self.cfg.get("language", "en"))
            f.extra["anomaly_id"] = p["anomaly_id"]
            new += self._emit(f)
        return new


def finding_dict(f: Finding) -> dict:
    return asdict(f)


def finding_from_row(r: dict) -> Finding:
    return Finding(module=r["module"], kind=r["kind"], session_id=r["session_id"], chassis_id=r["chassis_id"] or "",
                   window_start=r["window_start"], window_end=r["window_end"], score=r["score"], label=r["label"],
                   severity=r["severity"], decided_by=r["decided_by"],
                   shap_top=[tuple(x) for x in json.loads(r["shap_top"] or "[]")], model_version=r["model_version"],
                   data_source=r["data_source"], transport=r["transport"], extra=json.loads(r["extra"] or "{}"))
