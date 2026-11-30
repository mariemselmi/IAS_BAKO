"""Run the ML service: python -m ml [--team-db var/bako.db] [--port 8001] [--config ml/config.json]"""

from __future__ import annotations

import argparse
import logging


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m ml", description="BAKO ML layer service (serves /ml on its own port)")
    ap.add_argument("--team-db", help="team database, opened read-only (default from config: var/bako.db)")
    ap.add_argument("--ml-db", help="ML database (default from config: var/ml.db)")
    ap.add_argument("--port", type=int, help="HTTP port (default from config: 8001)")
    ap.add_argument("--host", default="0.0.0.0", help="HTTP host")
    ap.add_argument("--config", help="config file (default ml/config.json)")
    args = ap.parse_args(argv)

    from . import config
    cfg = config.load(args.config, team_db=args.team_db, ml_db=args.ml_db, port=args.port)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    import uvicorn

    from .service.app import create_app
    uvicorn.run(create_app(cfg), host=args.host, port=cfg["port"], log_level="info")


if __name__ == "__main__":
    main()
