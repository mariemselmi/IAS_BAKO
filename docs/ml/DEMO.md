# ML layer demo

Two parts: a replay of the real capture (no hardware, nothing posted), then the full
simulator run with the team's backend. Commands are shown for Linux and macOS; on Windows
use `.venv\Scripts\python` instead of `.venv/bin/python`.

## 1. Replay mode (real capture)

```bash
.venv/bin/python -m ml.demo --local            # or --ml-url http://127.0.0.1:8001 with the service running
```

The ML detectors run over the ISS capture. Every finding is tagged `replay` and is never
posted. On this healthy capture, expect almost no finding: that is the result.

## 2. Simulator run (three terminals)

```bash
# terminal 1: team backend
.venv/bin/python -m backend

# terminal 2: ML service, page at http://<pc-ip>:8001/ml
.venv/bin/python -m ml --team-db var/bako.db --port 8001

# terminal 3: open a session for gateway esp32-bms-001 in the line app (/app), run P3-BMS-CONNECT,
# then start the team's simulator
.venv/bin/python tools/gateway_sim.py --fault-at 30
```

What to show on `/ml`:

- Link health per session, battery consistency (provisional bands), the remaining-time heuristic.
- `--fault-at 30` raises the team's `bms_fault` alert. It is not an ML finding.
- Write-back is off (`publish: false`): findings stay on the page.

### Showing one ML anomaly (optional)

The simulator replays a log as it is. To show a link that loses frames, replay an augmented
log with 8 % of frames dropped (written to a temp folder; the simulator is unchanged). This is
what `ml/tests/test_end_to_end.py` does. With `publish: true` in a test copy of
`ml/config.json`, and user `ml-service` added through `PUT /api/config` (request R2), the
session receives exactly one `ml_can_link_termination` anomaly after the loss has held for
30 s. Augmented data: a demonstration, not a BAKO result.

## 3. Simulated Module C

```bash
.venv/bin/python -m ml.data.synth_fleet --n 400 --seed 42
.venv/bin/python -m ml.pipeline.train --module ML-C1
```

The `/ml` page then shows the "Module C demo" section, marked simulated.

## 4. Numbers for the report

```bash
.venv/bin/python -m ml.pipeline.report --run
```

Writes `docs/ml/VALIDATION.md`, `docs/ml/REPORT.md` and the measured block in `PROPOSAL.md`,
from the evaluation outputs only.
