# Software architecture

Nov 30, 2026 · @Hedi · revised after review

The ML layer is one Python package, `ml/`, run as its own FastAPI service beside the team's backend. It reads their SQLite database read-only, keeps its own state in `var/ml.db`, keeps synthetic data apart in `var/ml_synth.db`, and writes back only through `POST /api/events`.

## Design principles

1. **Zero edits to the team's code.** No file outside `ml/` changes. The ML service imports `src/can_decoder.py` as a library and nothing else. Changes it would benefit from are written as requests R1 to R4 (see the proposal) for the team to decide.
2. **Read-only on their database.** The team's SQLite file is opened with `mode=ro`; it runs in WAL mode, so reads never block the backend's writes.
3. **One write path.** Findings reach the build record only through `POST /api/events`, so the backend's own validation applies to them.
4. **Own state, own files.** Features, findings, predictions, cases and sentences live in `var/ml.db`. Synthetic builds live in `var/ml_synth.db`, which the publisher never opens.
5. **Rules before models.** Every model has a rule baseline in `models/rules.py`. A model replaces its rule only after it beats it with a bootstrap interval above zero.
6. **Offline first, data stays in the plant.** Everything runs on the plant laptop without internet. Sentences come from templates; an optional LLM runs locally. An external LLM API is used only with BAKO's written permission (Q17).
7. **Same stack as the team.** Python, FastAPI, SQLite and plain HTML pages, so the team can read and run it.
8. **Every finding is traceable.** Each carries its model version, its data source (real, augmented or synthetic), the transport it was captured over, and its explanation.

## Technology stack

About a dozen libraries, all open source and all running on a laptop CPU. XGBoost is the only boosting library.

| Layer | Choice | Why |
| --- | --- | --- |
| Language | Python 3.10+ | Same as the backend; reuses the team's CAN decoder |
| Tables and features | pandas 2.x, NumPy | Window, cell and trace feature tables |
| Classical ML | scikit-learn (Isolation Forest, kNN, scalers, metrics) | Standard, stable, CPU only |
| Gradient boosting | XGBoost 2.x | Link classifier, rework risk, remaining time with `reg:quantileerror` |
| Intervals | Conformal calibration in NumPy | Calibrated, non-crossing 80 % intervals |
| Change points | ruptures + a small online CUSUM in NumPy | Offline segmentation and live detection |
| Explanations | shap (TreeExplainer), sentence templates | Exact SHAP for trees and Isolation Forest; templates always available |
| Optional LLM | Ollama with a small local model; external API only with BAKO permission | Rewording only; never needed |
| Service | FastAPI + uvicorn, on port 8001 | Same framework as the backend |
| HTTP client | httpx | Posts events to the backend at port 8000 |
| Schemas | pydantic | Typed findings and API payloads |
| Storage | SQLite (`var/ml.db`, `var/ml_synth.db`), joblib model files | No new server to run |
| UI | One HTML page, vanilla JS, the team's `theme.css` | Matches the existing pages, works offline |
| Tests and quality | pytest, ruff | Same runner as the team's tests |

Exact versions are pinned in `ml/requirements.txt` when the environment is first built, and recorded in each model's registry entry.

## Runtime architecture

The service runs one loop every 5 seconds and never trains while running. Models arrive only through the registry, after they beat their baseline offline.

*(Diagram: ML service runtime · online loop and offline training. See the shared doc for the drawing.)*

Each pass reads only rows newer than its watermarks, so a 5 s pass over a live session handles a few hundred CAN frames. CAN features use 10 s windows sliding every 2 s. Module C runs on each new operator event rather than on a timer. Module D runs when a new anomaly appears from any source.

**Timestamps.** Until the gateway sends its own timestamps (R1), CAN timing comes from the backend's arrival time. Window features are limited to counts, repeats, silences of 1 s or more and message types present. Jitter features are switched on per gateway in `ml/config.json` once R1 is in place.

## Repository layout

One new top-level folder. Each module is a file in `models/` with the same interface, so they can be built and tested one at a time.

```
ml/
  __main__.py            python -m ml  -> starts the service on :8001
  config.py              loads ml/config.json (paths, ports, thresholds, cooldowns)
  config.json
  requirements.txt
  io/
    teamdb.py            read-only SQLite access to the team's DB, watermark queries
    mldb.py              var/ml.db: findings, predictions, cases, fix codes, sentences
    synthdb.py           var/ml_synth.db: synthetic fleet only, never read by the publisher
    backend_client.py    httpx client for POST /api/events and GET /api/config
  features/
    can_windows.py       10 s windows sliding every 2 s: rates, repeats, silences, types
    battery.py           per-cell snapshot points, consistency features
    traces.py            trace-prefix encoding for module C
  data/
    label_real.py        labels real windows from session notes and the recording grid
    augment.py           drop / silence / repeat-storm / cell-drift injection, tagged 'augmented'
    synth_fleet.py       synthetic builds from config/reference.json, into ml_synth.db
    fix_codes.json       the controlled list of fix codes
    seed_fixes.json      anomaly family -> usual fixes, from BAKO technicians
    bands.json           consistency tolerance bands per variant, each 'bako' or 'provisional'
  models/
    base.py              Detector protocol, Finding dataclass
    rules.py             rule baselines: link rule classifier, robust z-score, target-time sum
    link_state.py        ML-A1: rules for offline / no-ack, XGBoost for the rest, Isolation Forest novelty
    change_points.py     ML-A2: ruptures (offline) + CUSUM (online)
    cell_outliers.py     ML-B1: Isolation Forest on per-cell points, robust z-score baseline
    consistency.py       ML-B2: tolerance bands per variant
    remaining_time.py    ML-C1: heuristic now; XGBoost quantile + conformal for real builds
    rework_risk.py       ML-C2: XGBoost classifier
    recommender.py       ML-D: seed table, then kNN per anomaly family (Gower distance)
  explain/
    shap_utils.py        TreeExplainer wrappers, top-k features
    templates.py         one sentence per finding kind, en and fr
    narrator.py          optional local LLM rewording, faithfulness check, template fallback
  pipeline/
    train.py             python -m ml.pipeline.train --module ML-A1
    evaluate.py          writes the validation table (JSON + Markdown) with bootstrap intervals
    registry.py          ml/artifacts/registry.json read/write
  service/
    app.py               FastAPI routes and WebSocket
    runner.py            online loop: poll, featurise, detect, explain, publish
    publisher.py         write-back policy: dedupe, cooldown, budget, anomaly vs advisory
  static/
    ml.html              the /ml page
  artifacts/             model files + registry.json (git-ignored except registry)
  tests/
```

## Core interfaces

Every model, and every rule baseline, implements one `Detector` contract and returns `Finding` objects. The runner, the explainer, the publisher and the `/ml` page only know these two types, so a model can replace its rule without touching them.

```python
# ml/models/base.py
from dataclasses import dataclass, field
from typing import Literal, Protocol
import pandas as pd

Source = Literal["real", "augmented", "synthetic"]
Severity = Literal["info", "advisory", "anomaly"]
Transport = Literal["usb", "wifi", "replay", "none"]

@dataclass
class Finding:
    module: str                 # "ML-A1", "ML-A2", "ML-B1", "ML-B2", "ML-C1", "ML-C2", "ML-D"
    kind: str                   # e.g. "ml_can_link_termination", "ml_battery_cell_outlier"
    session_id: int
    chassis_id: str
    window_start: str           # ISO time, from the team's server timestamps
    window_end: str
    score: float                # probability, anomaly score or predicted value
    label: str | None           # class name, cell number, operation code...
    severity: Severity
    decided_by: Literal["rule", "model"] = "model"
    shap_top: list[tuple[str, float, float]] = field(default_factory=list)  # (feature, value, shap)
    model_version: str = ""
    data_source: Source = "real"
    transport: Transport = "none"
    extra: dict = field(default_factory=dict)  # interval bounds, neighbours, change time, bands

class Detector(Protocol):
    module: str
    version: str

    def featurize(self, raw: pd.DataFrame) -> pd.DataFrame: ...
    def fit(self, X: pd.DataFrame, y: pd.Series | None = None) -> None: ...
    def detect(self, X: pd.DataFrame, context: dict) -> list[Finding]: ...
    def explain(self, X: pd.DataFrame, findings: list[Finding]) -> list[Finding]: ...
    def save(self, path: str) -> None: ...
    @classmethod
    def load(cls, path: str) -> "Detector": ...
```

Sentences come from `templates.render(finding, lang="en") -> str`. If the optional LLM is configured, `narrator.reword(finding, sentence, lang)` returns a reworded sentence that has passed the faithfulness check, or the template sentence unchanged.

## Data stores

Three databases, one direction each: the team's is read, ours are written.

| Store | Access | Tables used |
| --- | --- | --- |
| Team's `var/bako.db` (backend) | Read-only (`file:...?mode=ro`) | `sessions`, `events`, `can_frames`, `measurements`, `anomalies`, `interventions`, `gaps` |
| `var/ml.db` (new) | Read and write, ML service only | listed below |
| `var/ml_synth.db` (new) | Written by `synth_fleet.py`, read by training and the C demo only | `synthetic_builds`, `synthetic_events` |

| `ml.db` table | Holds |
| --- | --- |
| `watermarks` | Last `can_frames.id` and `events.event_id` processed, so the runner never reads twice |
| `windows` | One row per CAN window per session: features as JSON, transport, label and source when known |
| `findings` | Every `Finding`, with explanation, severity, model version, source and transport |
| `predictions` | Latest remaining-time and rework-risk values per open session (overwritten on each event) |
| `consistency` | ML-B2 result per chassis: features, bands, band origin (`bako` or `provisional`) |
| `sentences` | The sentence for each finding, whether the template or the LLM wrote it, and the faithfulness result |
| `posts` | Each write-back: finding id, backend response, the anomaly id it created |
| `fix_tags` | Fix code given by a supervisor to each closed intervention |
| `cases` | Resolved, coded anomalies per family, for module D |

The link between the stores is the anomaly id: `posts` records which backend anomaly each finding created, so later interventions, fix tags and re-checks on that anomaly become new cases for module D.

**Opening read-only in WAL mode.** A `mode=ro` connection needs the `-wal` and `-shm` files to exist, which they do while the backend runs. If the backend is stopped and they are gone, the open can fail. The live service then waits and retries. Offline training and replay may open a copy of the file with `immutable=1`, never the live file.

## ML service API

The service on port 8001 serves the `/ml` page and a small JSON API. Nothing here is called by the team's backend; their dashboard can link to `/ml` if they choose.

| Method and path | Returns |
| --- | --- |
| `GET /ml` | The ML page: link health per gateway, battery consistency per chassis, predictions, open findings with their sentences, interventions waiting for a fix code |
| `GET /ml/api/health` | Service status, loaded model versions, watermark lag in seconds |
| `GET /ml/api/sessions/{id}/findings` | All findings for one session, with explanations and sentences |
| `GET /ml/api/sessions/{id}/predictions` | Remaining time with its 80 % interval, rework risk per remaining operation, each marked real or simulated |
| `GET /ml/api/sessions/{id}/consistency` | Consistency features, bands and out-of-band list |
| `GET /ml/api/anomalies/{anomaly_id}/recommendation` | Suggested fixes from module D with their neighbour cases or seed-table source |
| `POST /ml/api/interventions/{id}/fix_code` | Stores a supervisor's fix code for a closed intervention (in `ml.db` only) |
| `GET /ml/api/models` | Registry: version, training data source and size, validation metrics with intervals |
| `POST /ml/api/replay` | Runs the pipeline over a recorded capture (demo mode); results are tagged and never posted |
| `WS /ml/ws` | Live stream of new findings and prediction updates for the page |

## Write-back policy

Only confident, actionable faults become backend anomalies; everything else stays on the `/ml` page as an advisory. A session can only be declared complete with no open anomaly, so every ML anomaly costs an operator an intervention and a re-check.

| Finding | Becomes | Rule |
| --- | --- | --- |
| ML-A1 gateway offline, no acknowledgement | Nothing new | Already covered by the team's rules and station checks; shown on `/ml` only |
| ML-A1 termination or intermittent | Anomaly `ml_can_link_<class>` | Probability ≥ 0.8 sustained for 30 s |
| ML-A1 novelty (no known class) | Advisory | Shown with its SHAP features for a person to judge |
| ML-A2 change point | Advisory, attached to the ML-A1 anomaly when one follows | Gives the time, the signal and the operation in progress |
| ML-B1 cell outlier | Anomaly `ml_battery_cell_outlier` | Same cell flagged in 3 consecutive snapshots |
| ML-B2 out of a BAKO-validated band | Anomaly `ml_battery_inconsistent` | Bands with origin `bako` only |
| ML-B2 out of a provisional band | Advisory | Never posted as an anomaly |
| ML-B2 result | `manual_check` event with `source: ml` | Only if R3 confirms the backend keeps the fields; otherwise `/ml` only |
| ML-C1, ML-C2 | Advisory only | Predictions, not faults; never block completion |
| ML-D suggestion | Advisory on the anomaly | The operator chooses the fix |

**How a post is made.** `POST /api/events` with `type: anomaly`, the session, `anomaly_type` as above, `user: ml-service`, and `description` set to the sentence plus the finding id and model version. The backend accepts any anomaly type. If it checks users against the config, `ml-service` must be added first (R2); the service checks this at start-up and refuses to publish if the user is unknown.

**Safety rules**

- Only findings from promoted models, or from rule baselines, are posted.
- At most one open ML anomaly per session, kind and label; after it is closed, the same finding waits 10 minutes before it can be raised again.
- **False-positive budget:** if more than one ML anomaly per build is closed with the note or code "no fault found", that module drops to advisory-only until it is re-evaluated.
- Synthetic, augmented and replay findings are never posted. The publisher has no connection to `ml_synth.db`.
- A `409` (session complete) or a backend outage is recorded in `posts`; outages are retried with back-off, completed sessions are not.
- `publish: false` in `ml/config.json` turns all write-back off, leaving the `/ml` page only. This is the default until the team agrees to switch it on.

## Training, evaluation and model registry

Training is offline and run by hand from the command line; the service only loads trained models. Each run is reproducible from a fixed seed and a hash of its training data.

1. **Build the datasets.** `python -m ml.data.label_real` slices the real captures into labelled windows with their transport; `python -m ml.data.augment` adds tagged augmented data; `python -m ml.data.synth_fleet --n 400 --seed 42` fills `ml_synth.db`.
2. **Train a module.** `python -m ml.pipeline.train --module ML-A1` fits the model and its SHAP explainer and saves `ml/artifacts/ML-A1-<version>.joblib`. A learned class missing from either transport is refused with a "confounded" message.
3. **Evaluate.** `python -m ml.pipeline.evaluate --module ML-A1` runs the session-level split, compares the model with its rule baseline, and computes bootstrap 95 % intervals on the metric and on the improvement.
4. **Register.** The registry entry records the version, date, seed, data hash, sample counts by source and transport, session count, the gateways and firmware versions it saw, its metrics with intervals, and whether it beat its baseline.
5. **Promote.** The service loads only models marked `promoted: true`. A model is promoted only if the lower bound of its improvement interval is above zero; otherwise the rule baseline stays in service.

```json
{
  "ML-A1": {
    "version": "0.3.0",
    "trained_at": "2026-12-04T16:20:00+01:00",
    "seed": 42,
    "data_hash": "sha256:...",
    "sessions": {"real": 0},
    "samples": {"real": 0, "augmented": 0, "synthetic": 0},
    "transport": {"usb": 0, "wifi": 0},
    "gateways": [],
    "firmware": [],
    "metrics": {"macro_f1": null, "macro_f1_ci95": [null, null]},
    "baseline": {"name": "rules.link_rule_classifier", "macro_f1": null},
    "improvement_ci95": [null, null],
    "beats_baseline": null,
    "promoted": false
  }
}
```

The example shows the shape only; every value is filled by the pipeline, never typed by hand.

**Drift.** The `/ml` page compares each live session's window features with the training distribution, per gateway. A shift beyond the configured limit, or a gateway or firmware version the registry has not seen, shows as an advisory and marks the module's findings "outside training data". It does not retrain anything by itself.

## Running, configuration and testing

Three terminals reproduce the full demo without the car: the team's backend, their gateway simulator, and the ML service.

```bash
.venv/bin/python -m backend                                  # team backend on :8000, gateway TCP on :5000
.venv/bin/python tools/gateway_sim.py --fault-at 30          # team simulator, replays the real capture
.venv/bin/pip install -r ml/requirements.txt
.venv/bin/python -m ml --team-db var/bako.db --port 8001     # ML service; open http://<pc-ip>:8001/ml
```

**Configuration** (`ml/config.json`): team database path, backend URL, polling interval (5 s), window length (10 s) and step (2 s), per-module thresholds, cooldown (10 min), false-positive budget, `publish` (default `false`), jitter features per gateway (default off), LLM provider (`none` by default, or `ollama`; `external` only with BAKO permission) and language (`en` or `fr`). API keys come from environment variables, never from the file.

**Tests** (`ml/tests`, run with `pytest ml/tests`):

- **Features:** window features on the real capture match hand-computed values for a few known windows.
- **Augmentation:** an injected 5 s silence, repeat storm or cell drift produces the expected feature change.
- **Confound guard:** training a class present over only one transport is refused.
- **Models and rules:** each module and its rule baseline train on a small fixture and return well-formed findings; promoted models beat their baseline with an interval above zero on the stored test split.
- **Privacy:** no module C feature identifies a group of fewer than 3 operators; `user` never appears as a feature.
- **Sentences:** every finding kind has an English and a French template. A reworded sentence that names a feature, number, cause or component not allowed by its input fails the check and falls back to the template; an unreachable LLM falls back too.
- **Publisher:** dedupe, cooldown, false-positive budget, `publish: false`, provisional bands never posted, unknown `ml-service` user blocks publishing, and "synthetic is never posted", each against a stub backend.
- **Read-only access:** the service starts, waits and recovers when the backend is stopped and restarted.
- **End to end:** the team's backend + simulator + ML service; an injected fault produces exactly one ML anomaly on the session, and the team's 19 backend tests still pass unchanged.
