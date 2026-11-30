"""Demo: replay mode on the real capture (POST /ml/api/replay). Replay findings are tagged
"replay" and never posted.

    python -m ml.demo --ml-url http://127.0.0.1:8001     # against a running ML service
    python -m ml.demo --local                            # no server: runs the ML app in process
    python -m ml.demo --local --capture iss-capture --lang fr

For the full simulator run (team backend + gateway simulator + ML service), see docs/ml/DEMO.md.
"""

from __future__ import annotations

import argparse


def replay(ml_url: str | None = None, capture: str = "iss-capture", lang: str = "en") -> dict:
    body = {"capture": capture, "lang": lang}
    if ml_url:
        import httpx

        r = httpx.post(f"{ml_url.rstrip('/')}/ml/api/replay", json=body, timeout=120)
        r.raise_for_status()
        return r.json()
    from fastapi.testclient import TestClient

    from . import config
    from .service.app import create_app

    cfg = config.load()
    cfg.data["publish"] = False
    with TestClient(create_app(cfg, start_loop=False)) as c:
        r = c.post("/ml/api/replay", json=body)
        r.raise_for_status()
        return r.json()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m ml.demo", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ml-url")
    ap.add_argument("--local", action="store_true")
    ap.add_argument("--capture", default="iss-capture")
    ap.add_argument("--lang", default="en", choices=["en", "fr"])
    args = ap.parse_args(argv)
    if not args.ml_url and not args.local:
        ap.error("give --ml-url or --local")
    out = replay(None if args.local else args.ml_url, args.capture, args.lang)
    print(f"Replay of {out['capture']}: {out['windows']} windows, {len(out['findings'])} findings "
          "(tagged replay, never posted)")
    for f in out["findings"]:
        print(f"- [{f['severity']}] {f['sentence']}")


if __name__ == "__main__":
    main()
