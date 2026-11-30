"""ML service on its own port (8001): the /ml page and the JSON API of ARCHITECTURE
"ML service API". Nothing here is called by the team's backend.

The runner loop runs in a background thread every `poll_interval_s`. The team's static
files (theme.css, fonts) are served read-only from backend/static, not copied.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Body, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..config import ML_DIR, ROOT, Config
from ..io.backend_client import BackendClient
from ..io.mldb import MLDB
from ..io.teamdb import TeamDB, TeamDBUnavailable
from ..models.recommender import Recommender, fix_codes, tag_intervention
from ..pipeline import registry
from .publisher import Publisher, TeamDBState
from .runner import Runner, finding_from_row

log = logging.getLogger("ml.app")


def create_app(cfg: Config, start_loop: bool = True, client: BackendClient | None = None) -> FastAPI:
    mldb = MLDB(cfg.resolve("ml_db"))
    team_path = cfg.resolve("team_db")
    client = client or BackendClient(cfg["backend_url"])
    sockets: set[WebSocket] = set()
    state: dict = {"loop": None, "stop": threading.Event()}

    def open_team():
        return TeamDB.open(team_path, attempts=1)

    def broadcast(msg: dict) -> None:
        loop = state["loop"]
        if loop is None or not sockets:
            return
        for ws in list(sockets):
            asyncio.run_coroutine_threadsafe(ws.send_text(json.dumps(msg, default=str)), loop)

    publisher = Publisher(cfg, mldb, client, TeamDBState(open_team), registry.promoted)
    runner = Runner(cfg, mldb, publisher, on_finding=lambda m: broadcast({"type": "finding", "finding": m}))

    def loop_forever() -> None:
        while not state["stop"].is_set():
            try:
                runner.step()
            except Exception:  # the loop must survive a bad pass; the next pass retries
                log.exception("runner pass failed")
                runner.status = "error in last pass (see log)"
            state["stop"].wait(cfg["poll_interval_s"])

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        state["loop"] = asyncio.get_running_loop()
        thread = None
        if start_loop:
            publisher.check_user()
            thread = threading.Thread(target=loop_forever, name="ml-runner", daemon=True)
            thread.start()
        yield
        state["stop"].set()
        if thread:
            thread.join(timeout=10)

    app = FastAPI(title="BAKO ML layer", version=__version__, lifespan=lifespan)
    app.state.cfg, app.state.mldb, app.state.runner, app.state.publisher = cfg, mldb, runner, publisher
    team_static = ROOT / "backend" / "static"
    if team_static.exists():
        app.mount("/static", StaticFiles(directory=team_static), name="team-static")

    def sentences_for(ids: list[int]) -> dict[int, dict]:
        if not ids:
            return {}
        out: dict[int, dict] = {}
        for s in mldb.all(f"SELECT finding_id, lang, text, written_by FROM sentences WHERE finding_id IN "
                          f"({','.join('?' * len(ids))})", ids):
            out.setdefault(s["finding_id"], {})[s["lang"]] = s["text"]
        return out

    def rows_out(rows: list[dict]) -> list[dict]:
        sent = sentences_for([r["id"] for r in rows])
        return [{**r, "shap_top": json.loads(r["shap_top"] or "[]"), "extra": json.loads(r["extra"] or "{}"),
                 "sentence": sent.get(r["id"], {})} for r in rows]

    @app.get("/ml")
    def page():
        return FileResponse(ML_DIR / "static" / "ml.html")

    @app.get("/ml/api/health")
    def health() -> dict:
        team: dict = {"path": str(team_path)}
        try:
            with open_team() as db:
                team.update(readable=True, frames_behind=db.max_frame_id() - mldb.get_watermark("can_frames"),
                            events_behind=db.max_event_id() - mldb.get_watermark("events"))
        except TeamDBUnavailable as e:
            team.update(readable=False, error=str(e))
        return {"status": "ok", "version": __version__, "publish": cfg.publish, "runner": runner.status,
                "last_pass": runner.last_pass, "lag_s": runner.lag_s, "publisher": publisher.status,
                "models": runner.det["promoted"],
                "detectors": {k: type(v).__name__ for k, v in runner.det.items() if k != "promoted"},
                "team_db": team}

    @app.get("/ml/api/sessions/{session_id}/findings")
    def findings(session_id: int) -> list[dict]:
        return rows_out(mldb.all("SELECT * FROM findings WHERE session_id = ? ORDER BY id", (session_id,)))

    @app.get("/ml/api/sessions/{session_id}/predictions")
    def predictions(session_id: int) -> list[dict]:
        rows = mldb.all("SELECT * FROM predictions WHERE session_id = ?", (session_id,))
        return [{**r, "simulated": r["data_source"] == "synthetic"} for r in rows]

    @app.get("/ml/api/sessions/{session_id}/consistency")
    def consistency(session_id: int) -> list[dict]:
        rows = mldb.all("SELECT * FROM consistency WHERE session_id = ?", (session_id,))
        return [{**r, "features": json.loads(r["features"]), "bands": json.loads(r["bands"]),
                 "out_of_band": json.loads(r["out_of_band"] or "[]")} for r in rows]

    @app.get("/ml/api/anomalies/{anomaly_id}/recommendation")
    def recommendation(anomaly_id: int, lang: str = "en") -> dict:
        try:
            with open_team() as db:
                rows = db.all("SELECT a.*, s.chassis_id FROM anomalies a JOIN sessions s USING(session_id) "
                              "WHERE a.id = ?", (anomaly_id,))
        except TeamDBUnavailable as e:
            raise HTTPException(503, str(e)) from e
        if not rows:
            raise HTTPException(404, f"anomaly {anomaly_id} not found")
        a = rows[0]
        rec = Recommender()
        sug = rec.suggest(a["type"], {"type": a["type"], "phase": a["phase"], "station": a["station"]},
                          mldb.all("SELECT * FROM cases"))
        codes = fix_codes()
        return {**sug, "anomaly_id": anomaly_id, "fix_labels": [codes[c][lang] for c in sug["fixes"] if c in codes]}

    @app.post("/ml/api/interventions/{intervention_id}/fix_code")
    def fix_code(intervention_id: int, body: Annotated[dict, Body()]) -> dict:
        try:
            with open_team() as db:
                iv = db.all("SELECT id, anomaly_id FROM interventions WHERE id = ?", (intervention_id,))
        except TeamDBUnavailable as e:
            raise HTTPException(503, str(e)) from e
        if not iv:
            raise HTTPException(404, f"intervention {intervention_id} not found")
        try:
            tag_intervention(mldb, intervention_id, body.get("fix_code", ""), anomaly_id=iv[0]["anomaly_id"],
                             tagged_by=body.get("user"), note=body.get("note"))
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return {"ok": True, "intervention_id": intervention_id, "fix_code": body.get("fix_code")}

    @app.get("/ml/api/fix_codes")
    def list_fix_codes() -> list[dict]:
        return list(fix_codes().values())

    @app.get("/ml/api/simulated")
    def simulated() -> dict:
        """Module C on the synthetic fleet, for the page's "simulated" section. Read from the
        evaluation file; never mixed with real sessions, never posted."""
        path = ML_DIR / "artifacts" / "eval" / "ML-C.json"
        if not path.exists():
            return {"available": False, "simulated": True}
        r = json.loads(path.read_text(encoding="utf-8"))
        return {"available": True, "simulated": True, "label": "Simulated: synthetic fleet, not BAKO data",
                "n_builds": r["n_builds"], "rules": r["rules"], "ML-C1": r["ML-C1"], "ML-C2": r["ML-C2"],
                "evaluated_at": r["evaluated_at"]}

    @app.get("/ml/api/models")
    def models() -> dict:
        return registry.load()

    @app.get("/ml/api/overview")
    def overview() -> dict:
        """Everything the /ml page shows, in one call."""
        open_rows = mldb.all("SELECT * FROM findings WHERE severity IN ('anomaly','advisory') "
                             "ORDER BY id DESC LIMIT 200")
        link = mldb.all("SELECT session_id, chassis_id, kind, label, severity, window_end, extra FROM findings "
                        "WHERE module = 'ML-A1' AND id IN (SELECT MAX(id) FROM findings WHERE module = 'ML-A1' "
                        "GROUP BY session_id)")
        waiting = []
        try:
            with open_team() as db:
                tagged = {t["intervention_id"] for t in mldb.all("SELECT intervention_id FROM fix_tags")}
                waiting = [i for i in db.all("SELECT i.id, i.anomaly_id, i.session_id, i.action, i.recheck_result, "
                                             "i.created_at, a.type FROM interventions i JOIN anomalies a "
                                             "ON a.id = i.anomaly_id ORDER BY i.id DESC LIMIT 50")
                           if i["id"] not in tagged]
        except TeamDBUnavailable:
            pass
        return {"health": health(), "findings": rows_out(open_rows),
                "link": [{**r, "extra": json.loads(r["extra"] or "{}")} for r in link],
                "consistency": [{**r, "out_of_band": json.loads(r["out_of_band"] or "[]")}
                                for r in mldb.all("SELECT * FROM consistency ORDER BY updated_at DESC")],
                "predictions": mldb.all("SELECT * FROM predictions ORDER BY updated_at DESC"),
                "waiting_fix_code": waiting, "fix_codes": list(fix_codes().values())}

    @app.post("/ml/api/replay")
    def replay(body: Annotated[dict | None, Body()] = None) -> dict:
        """Run the detectors over a recorded capture (demo). Tagged 'replay': never stored as a
        session finding and never posted."""
        from ..data.label_real import frames_from_capture, load_labels
        from ..explain.templates import render
        from ..features.battery import cell_points
        from ..features.can_windows import window_features

        body = body or {}
        key = body.get("capture", "iss-capture")
        e = next((x for x in load_labels() if x["key"] == key), None)
        if e is None or not e.get("available"):
            raise HTTPException(404, f"capture {key!r} not available")
        frames = frames_from_capture(ROOT / e["capture"])
        ctx = {"session_id": 0, "chassis_id": f"replay:{key}", "transport": "replay", "data_source": e["data_source"]}
        w = window_features(frames, cfg["window_s"], cfg["step_s"], transport="replay", data_source=e["data_source"])
        found = runner.det["link"].detect(w, ctx) + runner.det["change"].detect(w, ctx)
        found += runner.det["cell"].detect(cell_points(frames, transport="replay"), ctx)
        lang = body.get("lang", cfg.get("language", "en"))
        decisions = [publisher.decide(f) for f in found]
        return {"capture": key, "windows": len(w), "findings": [
            {"kind": f.kind, "severity": f.severity, "transport": f.transport, "sentence": render(f, lang),
             "would_post": d == "post"} for f, d in zip(found, decisions, strict=True)]}

    @app.websocket("/ml/ws")
    async def ws(websocket: WebSocket):
        await websocket.accept()
        sockets.add(websocket)
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            sockets.discard(websocket)

    app.state.load_finding = lambda fid: finding_from_row(mldb.all("SELECT * FROM findings WHERE id = ?", (fid,))[0])
    return app
