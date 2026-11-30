# ML layer milestones

Build one milestone at a time, in order. Each one ends with its "Done when" checks passing,
`pytest ml/tests` green, the team's tests still green, and a commit. Update the Status column
when a milestone starts or ends.

Deadline: final submission 12 Dec 2026. Spec: `PROPOSAL.md` (what) and `ARCHITECTURE.md` (how).

| ID | Milestone | Target | Status |
| --- | --- | --- | --- |
| M0 | Foundation: package, config, read-only DB access | 1 Dec | done |
| M1 | Data: CAN windows, battery snapshots, labels, augmentation | 1 to 2 Dec | done |
| M2 | Rule baselines and the evaluation harness | 2 Dec | done |
| M3 | Module A: link state (ML-A1) and change points (ML-A2) | 2 to 4 Dec | todo |
| M4 | Module B: cell outliers (ML-B1) and consistency (ML-B2) | 4 to 6 Dec | todo |
| M5 | Explanations: SHAP and sentence templates | 5 to 6 Dec | todo |
| M6 | Module D fix suggestions and the ML-C1 heuristic | 6 to 7 Dec | todo |
| M7 | Service: runner, publisher, `/ml` page, end to end | 7 to 8 Dec | todo |
| M8 | Stretch: synthetic fleet, Module C demo, local LLM rewording | 8 to 9 Dec | todo |
| M9 | Validation numbers and report material | 10 to 11 Dec | todo |

Requests to the team (R1 to R4) and questions to BAKO (Q13 to Q17) are in `PROPOSAL.md`.
No milestone waits on them: each says what to do while they are open.

---

## M0 Foundation

**Build**
- `ml/` package: `__init__.py`, `__main__.py` (stub service, `--team-db`, `--port 8001`), `config.py` + `config.json` (all keys from ARCHITECTURE "Configuration", `publish: false`).
- `ml/requirements.txt` already lists the libraries; pin exact versions after the first install.
- `ml/io/teamdb.py`: opens `file:var/bako.db?mode=ro`, waits and retries if WAL files are missing; watermark queries over `can_frames` and `events`.
- `ml/io/mldb.py`: creates `var/ml.db` with the tables in ARCHITECTURE "Data stores".
- `ml/models/base.py`: `Finding` and `Detector` exactly as in ARCHITECTURE "Core interfaces".
- `ml/tests/conftest.py`: fixture that builds a team DB by running the team's backend code on the real capture (via `tools/gateway_sim.py` or the backend's own ingest), never by hand-written SQL.

**Done when**
- `python -m ml --help` works; `pytest ml/tests` passes.
- A test proves writes to the team DB fail (read-only) and `var/ml.db` is created.
- `python -m pytest tests` (team tests) still passes, unchanged.

## M1 Data

**Build**
- `ml/features/can_windows.py`: 10 s windows sliding every 2 s, per session: capture rate overall, per 100 ms and 500 ms message, cell frames pooled; repeat ratio; longest silence (resolution 1 s or more); message types present out of 9; phase; transport. No jitter features (gated by config until R1).
- `ml/features/battery.py`: per-cell snapshot points (deviation from median, robust z, rank, change, drift slope) once all 5 cell frames of a 2.5 s cycle arrived; ML-B2 consistency features.
- `ml/data/label_real.py`: labels windows per session from a small labels file (`ml/data/sessions.json`: session, transport, label, notes). Wi-Fi session = "degraded, cause unconfirmed".
- `ml/data/augment.py`: frame drops, silences, repeat storms, cell drifts; every output tagged `augmented`.

**Done when**
- Features on the real capture match hand-computed values for at least 3 known windows (tests).
- Each augmentation produces the expected feature change (tests).
- Every row carries `data_source` and `transport`.

**If R4 is open:** work on the ISS capture and the simulator; mark `live.db` and Wi-Fi tests as skipped with a reason.

## M2 Rule baselines and evaluation harness

**Build**
- `ml/models/rules.py`: link rule classifier (gateway offline, no-ack, then thresholds on capture rate and silence pattern, fitted on training sessions); robust z-score > 3 cell rule; remaining target-time sum.
- `ml/pipeline/evaluate.py`: leave-one-session-out splits, metrics from the PROPOSAL validation table, bootstrap 95 % intervals on the metric and on the improvement over the baseline, output JSON + Markdown.
- `ml/pipeline/registry.py`: `ml/artifacts/registry.json` in the shape shown in ARCHITECTURE; `promoted` only if the improvement interval's lower bound is above 0.
- Confound guard: training a learned class seen over one transport only is refused.

**Done when**
- Rules return well-formed `Finding`s with `decided_by="rule"`.
- The harness evaluates a rule end to end and writes a registry entry; the confound guard has a test.

## M3 Module A: link health

**Build**
- `ml/models/link_state.py` (ML-A1): offline and no-ack stay rules; XGBoost for OK / termination / intermittent; Isolation Forest novelty on healthy windows.
- `ml/models/change_points.py` (ML-A2): online CUSUM on the 2 s capture-rate and repeat-ratio series; `ruptures` PELT (RBF) for finished sessions; each change point reported with the operation in progress (co-occurrence, not cause).
- `python -m ml.pipeline.train --module ML-A1` and `--module ML-A2`.

**Done when**
- A sustained drop to 92 % capture (augmented) is detected within 30 s; under 1 false alarm per hour on healthy captures.
- ML-A1 is evaluated against the rule classifier with intervals. If it does not win, the rule ships and the result is recorded, not hidden.
- Every result states its session, window and sample counts.

**If Q13 (recording session) is open:** train on augmented data, test on real windows only, report the transport confound.

## M4 Module B: battery

**Build**
- `ml/models/cell_outliers.py` (ML-B1): Isolation Forest over per-cell points; robust z baseline.
- `ml/models/consistency.py` (ML-B2): bands from `ml/data/bands.json`, each `bako` or `provisional`; result = count in band and the out-of-band list.

**Done when**
- Injected drifts of 5 to 50 mV: smallest detected drift and delay reported at 1 % false positives or less on untouched real snapshots, model vs z-score.
- No false out-of-band flag on reference sessions. Provisional bands never produce an anomaly.

## M5 Explanations

**Build**
- `ml/explain/shap_utils.py`: TreeExplainer for XGBoost and Isolation Forest, top-k features into `Finding.shap_top`.
- `ml/explain/templates.py`: one English and one French sentence per finding kind; describes what the model saw, never a physical cause.

**Done when**
- Every finding kind renders in en and fr (test enumerates all kinds).
- Each sentence's numbers come from the finding (test).

## M6 Module D and the ML-C1 heuristic

**Build**
- `ml/data/fix_codes.json` (the 8 codes in PROPOSAL D1), `ml/data/seed_fixes.json` (anomaly family to usual fixes; placeholders marked until Q16).
- `ml/models/recommender.py`: seed table now; kNN (k = 5, Gower) per family once it has 10 real coded cases.
- `ml/models/remaining_time.py`: ML-C1 heuristic (remaining target times x observed delay ratio).

**Done when**
- Every anomaly family returns a suggestion with its source ("from BAKO technicians" or "N of 5 similar cases").
- The heuristic runs on the real simulator session.

## M7 Service, publisher, `/ml` page

**Build**
- `ml/service/runner.py`: 5 s loop, watermarks, features, detectors, explanations, findings into `ml.db`.
- `ml/service/publisher.py`: write-back table and safety rules from ARCHITECTURE "Write-back policy"; checks user `ml-service` at start (R2) and refuses to publish if unknown.
- `ml/service/app.py`: endpoints in ARCHITECTURE "ML service API"; `ml/static/ml.html` using the team's `theme.css` and ISA-101 rules.

**Done when**
- End to end: team backend + `tools/gateway_sim.py --fault-at 30` + `python -m ml` with `publish: true` in a test config gives exactly one ML anomaly for one injected link fault.
- Publisher tests: dedupe, cooldown, false-positive budget, `publish: false`, provisional bands, unknown user, synthetic never posted.
- Service recovers when the backend restarts. Team tests still pass.

## M8 Stretch (only if M0 to M7 are done)

- `ml/data/synth_fleet.py` into `var/ml_synth.db` (300 to 500 builds, written rules, no CAN spliced in).
- ML-C1 learned model (XGBoost quantile + conformal) and ML-C2 rework risk, shown as "simulated" on `/ml`.
- `ml/explain/narrator.py`: local Ollama rewording with the faithfulness check and template fallback.

**Done when:** the synthetic models recover the generator's stated rules; no synthetic value can reach the publisher (test).

## M9 Validation and report

- Run every evaluation; fill the PROPOSAL validation table with measured values, intervals and counts.
- Demo script: replay mode (`POST /ml/api/replay`) on the real capture, plus the simulator run.
- One page for the report: what was measured, on how much data, and what was not shown.

**Done when:** every number in the report comes from `evaluate.py` output, and nothing simulated is presented as a BAKO result.
