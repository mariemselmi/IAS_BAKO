"""ML service app. M0 stub: health endpoint only. Routes from ARCHITECTURE "ML service API" come in M7."""

from __future__ import annotations

from fastapi import FastAPI

from .. import __version__
from ..config import Config
from ..io.mldb import MLDB
from ..io.teamdb import TeamDB, TeamDBUnavailable


def create_app(cfg: Config) -> FastAPI:
    app = FastAPI(title="BAKO ML layer", version=__version__)
    mldb = MLDB(cfg.resolve("ml_db"))
    app.state.cfg = cfg
    app.state.mldb = mldb

    @app.get("/ml/api/health")
    def health() -> dict:
        team: dict = {"path": str(cfg.resolve("team_db"))}
        try:
            with TeamDB.open(cfg.resolve("team_db"), attempts=1) as db:
                frames, events = db.max_frame_id(), db.max_event_id()
            team.update(readable=True,
                        frames_behind=frames - mldb.get_watermark("can_frames"),
                        events_behind=events - mldb.get_watermark("events"))
        except TeamDBUnavailable as e:
            team.update(readable=False, error=str(e))
        return {"status": "ok", "version": __version__, "publish": cfg.publish, "models": {}, "team_db": team}

    return app
