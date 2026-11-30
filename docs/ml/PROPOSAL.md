# BAKO Intelligence Layer: ML Proposal

Nov 30, 2026 · @Hedi · revised after review

## Summary

We propose a machine-learning layer that sits on top of the team's hybrid digital build record and turns its evidence into diagnoses and suggested actions, without changing a line of the existing code. It is grounded where real data exists and honest where it does not.

- **Module A, CAN link health,** and **Module B, battery cell outliers and consistency,** run on real captures from the BAKO vehicle. They carry the layer's claims.
- **Module C, remaining time and rework risk,** is a pipeline ready for real builds. Until they exist it is shown on a labelled synthetic fleet and makes no performance claim.
- **Module D, fix suggestions,** starts as a coded fault-to-fix table seeded by BAKO technicians and switches to case-based retrieval as real cases accumulate.

Every module is compared with a hand-written rule baseline. Where the rule does as well as the model, the rule ships and we say so. Explanations come from SHAP and from fixed sentence templates; an optional local LLM may reword a template sentence but never adds a claim. Confident faults flow back into the build record as ordinary `anomaly` events, so they go through the team's own intervention and re-check loop and appear in the PDF. Everything else stays on a separate `/ml` page.

## Context and starting point

The Phase 2 proof of concept already records one event log per chassis: operator events before power-up, the battery's CAN frames after it, gaps, alerts, 11 KPIs, a PDF build record and an IEEE 1849 XES export. Every alert and check today is a fixed rule: temperatures above 70 and 85 °C, DC-DC outside 11 to 14.5 V, a message silent for more than 3 periods, 14 station checks.

Those rules catch what we already know to look for. The ML layer targets what they cannot: a link that runs but loses frames, the moment it started to degrade, a cell drifting from its neighbours below any limit, and what fix worked last time.

**Real data available today**

| Source | Size | Transport and timestamps | Use | Caveat |
| --- | --- | --- | --- | --- |
| ISS capture, recorded while charging | 3,197 frames, 21,557 decoded events | ISS board log | Battery baseline | Charger on the bus and 12 auxiliary IDs from the ISS board: a different bus from the car, kept separate |
| First live capture on the car (`live.db`) | 74 s, 1,852 frames, about 100 % capture; about 7 windows of 10 s and 30 cell samples | USB serial through `src/serial_ingest.py`, not through the backend | Healthy link, battery at rest | Pack depleted (flag `0x04`); fault level 2, code 27 present |
| Live session over Wi-Fi | 2,679 of 2,907 expected frames (92.1 %), about 2 min | Wi-Fi TCP to the backend, server arrival timestamps, no gateway buffering | Degraded link | Cause unconfirmed: missing terminator or Wi-Fi loss, which today's data cannot separate |
| Listen-only test | Repeat storm, cell frames never arrive | Serial | No-acknowledgement link state | Short; decided by rule |
| Station page test with mid-test loss | Only if the capture was kept | Web Serial | Intermittent link | The station page does not save replays; to be checked |
| Simulator build with fault injection | 17 operations, 52 XES events, 4 injected faults | Simulator | Process and alert examples, gateway offline | Not real data |

**Two limits shape every module**

1. **Timestamps.** The gateway has no clock and the backend stamps each line when it arrives. Over Wi-Fi, arrival times mostly reflect the network, not the bus. Fine timing features (inter-arrival jitter) are therefore not used until the gateway sends its own timestamps (request R1). Frame counts, repeats, silences of 1 s or more and message types present are robust to this and are used now.
2. **One vehicle, a few minutes.** All real data comes from one car, mostly at rest, with a depleted pack. Every result states how many sessions, windows and samples it rests on.

**Rule we keep:** nothing the team built changes. The layer is a new `ml/` folder and a separate service that reads the SQLite database read-only and writes back only through the existing `POST /api/events` endpoint. Changes it would benefit from are written as requests to the team, who decide.

**Requests to the team**

| ID | Request | Why |
| --- | --- | --- |
| R1 | In `firmware/gateway`, prefix each frame line with the gateway's `micros()`, and add the MCP2515 error counters (TEC, REC), the EFLG register and the RX overflow flags to the 10 s status line | Gives bus-side timing and the physical ground truth for termination faults; separates bus loss from transport loss |
| R2 | If `records.py` checks users against the config, add user `ml-service` through `PUT /api/config` | Otherwise every ML post is rejected |
| R3 | Confirm whether a `manual_check` event keeps extra fields (`source`, `score`) and whether it appears in the PDF | Decides how the battery consistency result reaches the build record |
| R4 | Put `live.db` and the Wi-Fi session capture into the repository | Real training and test data |

**New questions for BAKO** (continuing Q1 to Q12)

| ID | Question |
| --- | --- |
| Q13 | Permission and a slot for one supervised recording session on the car (see the recording grid under Data strategy) |
| Q14 | Battery chemistry (LFP?) and cell count for each variant (Bee, B-Van) |
| Q15 | Tolerances for cell spread, temperature spread and pack voltage, and access to a charged, fault-free reference vehicle per variant |
| Q16 | The usual fix for each common fault (for example the loose communication connector), to seed Module D |
| Q17 | Written permission before any BAKO data is sent to an external LLM service |

## Module A: CAN link health

Module A classifies the state of the CAN link and finds the moment it changed. BAKO's most common fault is a loose communication connector, fixed in 10 to 20 minutes and never logged; this module makes that fault visible.

**ML-A1. Link-state classifier.** Features are computed over 10 s windows sliding every 2 s:

- capture rate over all battery messages against their nominal rates; per message for the 100 ms and 500 ms messages; the five cell frames pooled, since each alone has only 4 expected arrivals per window
- repeat ratio (same payload back to back)
- longest silence, at a resolution of 1 s or more
- number of the 9 battery message types present
- build phase
- once R1 is in place: inter-arrival jitter from gateway timestamps, error-counter changes and RX overflows

The transport (USB or Wi-Fi) is recorded with every window but is never a model input. A learned class is trained only if it appears over both transports; otherwise the result is reported as confounded with the transport.

| Class | Decided by | Evidence |
| --- | --- | --- |
| Gateway offline | Rule: no line from the gateway for 10 s (the team's existing rule) | Simulator |
| No acknowledgement | Rule: one message repeated, cell frames absent | Listen-only test |
| OK | Model | USB capture; recording grid sessions |
| Termination problem | Model | Wi-Fi session (cause unconfirmed); recording grid sessions; error frames as physical ground truth once R1 is in place |
| Intermittent / loose connector | Model | Supervised loosening in the recording session; station page test if kept |

The two definitional classes stay rules, because a model would only relearn their definition. The model works where rules overlap: telling a degraded but running link from a healthy one, and steady loss (termination) from bursts of loss (connector).

**Baseline.** A hand-written rule classifier with thresholds on capture rate and on the pattern of silences, its thresholds fitted on the training sessions. If XGBoost does not beat it, the rule classifier ships under the same output names.

**Novelty.** An Isolation Forest trained on healthy windows flags link behaviour that matches none of the known classes. It is shown as an advisory with its SHAP features for a person to judge.

**ML-A2. Change-point detection.** An online CUSUM runs on the 2 s series of overall capture rate and repeat ratio; `ruptures` (PELT, RBF cost) segments a finished session for the build record. Each change point is reported with the operation in progress at that time, as co-occurrence, not cause: "capture fell from 99 % to 91 % at 10:42, while P4-DCDC was in progress". This catches partial loss that no current rule sees: the gap rule needs one message silent for 3 periods, and the offline rule needs total silence.

**Output:** an `ml_can_link_<class>` anomaly when a model-decided class other than OK holds with probability ≥ 0.8 for 30 s, with the SHAP top features and the change-point time. Change points alone are advisories.

**Supporting research**

The timing papers below come from intrusion detection, where the question is whether an attacker injected frames. We reuse their features and detectors for a different question, physical link faults, and only the features that survive arrival-time stamping until R1 is in place.

- Timing of periodic CAN messages as a detection signal: [Song, Kim & Kim, ICOIN 2016](https://pure.korea.ac.kr/en/publications/intrusion-detection-system-based-on-the-analysis-of-time-interval/) and the [CAN IDS survey, 2025](https://arxiv.org/pdf/2505.17274).
- [Cho & Shin, CIDS, USENIX Security 2016](https://www.usenix.org/conference/usenixsecurity16/technical-sessions/presentation/cho) fingerprint ECUs from message intervals measured at the receiver and use CUSUM to detect shifts; ML-A2 follows the CUSUM part.
- [Olufowobi et al., ACM AutoSec 2019](https://rcl.ece.iastate.edu/node/120) apply CUSUM change-point detection to the CAN bus.
- [Truong, Oudre & Vayatis, Signal Processing 2020](https://arxiv.org/abs/1801.00718) review offline change-point methods and ship the `ruptures` package.
- [A reproducible comparison of timing-based CAN detectors (2023)](https://arxiv.org/pdf/2307.04561) gives detector baselines.
- [Mode-transition study (NSF PAR)](https://par.nsf.gov/servlets/purl/10094275) shows intervals shift during transitions, which is why ML-A1 takes the build phase as a feature.
- [Vector application note AN-ANI-1-115](https://cdn.vector.com/cms/content/know-how/_application-notes/AN-ANI-1-115_HS_Physical_Layer_Problems.pdf) ties incorrect termination to error frames: the physical ground truth for the termination class, read through the error counters requested in R1.

## Module B: battery cell outliers and consistency

Module B answers two questions from the decoded battery frames: is any cell behaving unlike its neighbours, and is this pack consistent with the reference for its variant at power-up?

**Limits we state up front**

- The tested pack reads 60.7 V over 19 cells, about 3.19 V per cell, which points to LFP chemistry (to confirm, Q14). LFP has a flat voltage curve, so cell differences are small in the middle of the charge range and clearer near its ends.
- Real data is about 30 cell samples from the car plus the ISS capture, at rest. Rest voltage shows charge imbalance between cells, not capacity or resistance faults, which need the pack under load.
- The cited papers use months of driving data from many vehicles. They are methodological precedents, not like-for-like comparisons.

**ML-B1. Cell outliers.** A snapshot is the latest value of each of the 19 cells, taken once the five cell frames of one 2.5 s cycle have arrived. Each cell in each snapshot is one point, with: deviation from the pack median, robust z-score (median and MAD), rank, change since the last snapshot, and the slope of its deviation over the last snapshots.

- **Baseline:** robust z-score above 3 for that cell, which already names the cell.
- **Model:** an Isolation Forest over the per-cell points, aimed at slow drifts that the slope feature shows before the z-score crosses 3.
- The team's existing 50 mV spread alert is shown for reference only.

**ML-B2. Consistency check.** In the first minutes after P3-BMS-CONNECT, the layer records per vehicle: cell count, cell spread, temperature spread, pack voltage minus the sum of the cells, fault level and code, and status flags. Each is compared with a tolerance band for the vehicle's variant:

- from BAKO's tolerances where they are given (Q15);
- otherwise from the measured reference widened by measurement resolution, marked **provisional**.

The result is the number of features inside their band and the list of features outside it with their values. That list is the explanation.

- **Left out:** frame rates (they belong to Module A) and the gap between the battery's SOC and a voltage-based SOC, which says little on an LFP plateau. It returns only if the chemistry is not LFP.
- **Deferred:** a statistical score (Isolation Forest or Mahalanobis distance) waits until at least 20 conforming vehicles of a variant exist, since the spread between vehicles cannot be estimated from one car.
- **Reference caveat:** the only car measured was depleted and reported fault level 2, code 27. It cannot serve as a healthy reference for fault flags until Q1 is answered. A charged, fault-free vehicle per variant is requested (Q15).
- **Positioning:** this is a consistency check that can support conformity-of-production records once BAKO has validated the tolerance bands. It is not conformity evidence on its own.

**Output:**

- `ml_battery_cell_outlier` anomaly, with the cell number.
- `ml_battery_inconsistent` anomaly only when a feature falls outside a BAKO-validated band. Outside a provisional band, it is an advisory.
- The consistency result is posted as a `manual_check` event with `source: ml` if R3 confirms that this works; otherwise it stays on the `/ml` page.

**Supporting research**

- [Zhao et al., Applied Energy 2017](https://ideas.repec.org/a/eee/appene/v207y2017icp354-362.html): 3-sigma screening plus outlier detection on real EV cell voltages from months of operation; precedent for the robust z-score baseline.
- [Isolation Forest fault diagnosis for EV batteries, J. Energy Storage 2022](https://www.sciencedirect.com/science/article/abs/pii/S2352152X22002109): Isolation Forest on real vehicle cell-voltage data with early warning of gradual faults.
- [Kurtosis + Isolation Forest, Int. J. Green Energy 2024](https://www.tandfonline.com/doi/full/10.1080/15435075.2024.2422463) and [pack inconsistency evaluation with Isolation Forest, Energy 2025](https://www.sciencedirect.com/science/article/abs/pii/S0360544225005213): Isolation Forest on cell inconsistency from operating data.
- [Piecewise reduction and outlier identification, ASME J. Electrochem. Energy Conv. Storage](https://asmedigitalcollection.asme.org/electrochemical/article/20/1/011016/1141433/An-Inconsistency-Fault-Diagnosis-Method-for): cell inconsistency diagnosis from terminal voltage alone, which is all the CAN frames give us.
- [Synthetic data for AI-informed end-of-line testing, World Electric Vehicle Journal 2025](https://doi.org/10.3390/wevj16020075): anomaly detection at end of line; closest precedent for ML-B2 and for labelling synthetic data.

## Module C: remaining time and rework risk (pipeline demo)

BAKO has one real build session. At about 1.2 vehicles per working day a manager can see which chassis is late, so a learned remaining-time model adds little at today's volume. Module C is therefore built as a pipeline ready for real builds and shown on a labelled synthetic fleet, without performance claims.

**ML-C1. Remaining time.**

- **Now, on real data:** the sum of remaining target times, multiplied by the delay ratio observed so far on this chassis (actual over target time for completed operations). This can be computed from the one real session.
- **Ready for real builds:** XGBoost on trace-prefix features (operations done, current phase, elapsed and waiting time, open anomalies, time of day, model). The 80 % interval comes from conformalized quantile regression, so the bounds never cross and coverage is calibrated.

**ML-C2. Rework risk.** For every operation not yet done, an XGBoost classifier predicts the probability of a NOT OK confirmation from the same prefix features plus the operation's own history.

**Feature rules**

- No CAN features until real builds exist: on synthetic data, any link between the process and the CAN bus would be the generator's invention.
- No user. Shift and station are used only when each group covers at least 3 operators (Law 2004-63); with today's three operators, shift is dropped.

**What the synthetic fleet can and cannot show.** It shows that the pipeline runs end to end and that the models recover the generator's stated rules, which is a sanity check. It cannot show prediction quality at BAKO, and no figure from it is reported as one.

**Output:** advisories on the `/ml` page only, marked "simulated" when they come from synthetic data. They never open an anomaly or block completion.

**Supporting research**

- [Verenich et al., ACM TIST 2019](https://arxiv.org/pdf/1805.02896): survey and benchmark of remaining-time methods; defines the prefix encoding.
- [Teinemaa et al., ACM TKDD 2019](https://arxiv.org/abs/1707.06766): outcome prediction review; tree ensembles on aggregated prefixes are strong baselines.
- [Roider et al., 2024](https://cris.fau.de/publications/328671158): newer remaining-time benchmark.
- [Lead time prediction in automotive production (arXiv 2501.07317)](https://arxiv.org/html/2501.07317v1): tree models on MES data in BEV and ICE lines; the closest industrial match, and a reminder that it used real production data.
- [Simulated logs for training predictive process monitoring (arXiv 2505.22316)](https://arxiv.org/html/2505.22316v1): why models trained on simulated logs must be judged against real ones before any claim.
- Romano, Patterson & Candès, *Conformalized Quantile Regression* (NeurIPS 2019): the interval method.

## Module D: fix suggestions

Module D turns a new anomaly into a suggested action. It starts as a table and becomes case-based retrieval as real cases accumulate.

**D1. Fix codes.** Fixes need a controlled list before they can be counted:

- reseat connector
- replace connector or pin
- fit or remove terminator
- re-crimp or repair wire
- re-torque
- replace part
- adjust or re-align
- other, with a note

Interventions are free text today. On the `/ml` page a supervisor tags each closed intervention with a code, and the tag is stored in the ML database, so no team code changes.

**D2. Seed table.** For each anomaly family, a list of usual fixes from BAKO technicians (Q16) and from the faults the team has recorded. For example, `ml_can_link_intermittent` maps to "reseat the battery CAN connector". Suggestions from the table are labelled "from BAKO technicians".

**D3. Retrieval.** One case base per anomaly family (link, cell, process, other), because their features do not compare. Within a family, kNN (k = 5) over a Gower distance returns the nearest resolved cases. The suggestion is the fix code most often followed by a re-check of OK, with its count ("4 of 5 similar faults were fixed by reseating the connector"). Retrieval switches on for a family once it has at least 10 real, resolved and coded cases; until then the seed table answers. Synthetic cases are used in tests only and are never shown to operators.

**Output:** an advisory on the anomaly on the `/ml` page. The operator still decides; whether the suggestion was followed and worked is stored, so its hit rate can be measured on real cases.

**Supporting research**

- [Knowledge-intensive diagnostics with case-based reasoning and synthetic case generation, IEEE 2022](https://ieeexplore.ieee.org/document/9951157/): CBR and a repair recommender for high-mix, low-volume production.
- [CBR for aero-engine fault diagnosis, Expert Systems with Applications 2022](https://www.sciencedirect.com/science/article/abs/pii/S0957417422007047): kNN retrieval over 143 resolved cases, a reminder of the case count CBR needs.
- [Olsson, survey of case-based diagnostic systems for machines](https://pdfs.semanticscholar.org/e331/d7ca573cd6f27ab1615ceae888044cc6d64b.pdf): kNN over repair logs as the standard retrieval step.
- [XAI techniques for fault detection (arXiv 2404.11597)](https://arxiv.org/pdf/2404.11597v2): a similar past case as an explanation an operator can check.
- Gower, *A general coefficient of similarity and some of its properties* (Biometrics 1971): the distance for mixed numeric and categorical features.

## Explainability: SHAP and templates first, LLM optional

Every finding ships with its explanation. SHAP and the rules decide what the explanation says. A sentence describes what the model saw, never what physically caused it: SHAP explains the model, not the vehicle.

| Finding | Explanation |
| --- | --- |
| ML-A1 classifier, ML-C1, ML-C2 (tree ensembles) | TreeSHAP, exact and fast |
| ML-A1 novelty, ML-B1 (Isolation Forest) | TreeSHAP on the forest's path lengths |
| ML-B1 baseline | The cell's robust z-score itself |
| ML-A2 change points | The change time, the signal that changed, and the operation in progress |
| ML-B2 consistency | The list of out-of-band features with their values and bands |
| ML-D | The neighbouring cases, or the seed-table entry |

**Templates are the deliverable.** Each finding kind has a fixed sentence in English and French, filled from the finding: "Flagged because cell 7 is 38 mV below the pack median, 4.1 robust deviations." An Arabic version for operators is planned.

**Optional LLM rewording**

1. Runs on a local model (Ollama) on the plant laptop by default. An external API is used only with BAKO's written permission (Q17), because the data is BAKO's.
2. The prompt contains only the template sentence, the prediction, the top 3 to 5 SHAP features with their values, and a glossary. No raw data.
3. The LLM never changes a score, a class or a decision.
4. Faithfulness check: every number and feature in the sentence must appear in the input, and the sentence may name no cause or component beyond those the glossary allows for that class. Otherwise the template is used.
5. The sentence used, and whether it came from the template or the LLM, is stored with the event.

**Supporting research**

- Lundberg & Lee, *A Unified Approach to Interpreting Model Predictions* (NeurIPS 2017), and Lundberg et al., *From local explanations to global understanding with explainable AI for trees* (Nature Machine Intelligence 2020): SHAP and TreeSHAP.
- [Martens et al., Tell Me a Story! Narrative-Driven XAI with LLMs (SHAPstories)](https://repository.uantwerpen.be/docman/irua/03c312motoM77): LLM narratives built from SHAP values.
- [Explingo (arXiv 2412.05145)](https://arxiv.org/html/2412.05145): an LLM narrator for SHAP explanations and how to grade it.
- [Quantitative metrics for LLM-generated XAI narratives (arXiv 2412.10220)](https://arxiv.org/pdf/2412.10220): checks a narrative against its SHAP input and flags added assumptions; the basis for check 4.
- [GradientSHAP + LLM narratives for process control operators (arXiv 2607.14970)](https://arxiv.org/html/2607.14970): the same pattern in an industrial plant.

## Architecture and technology stack

The ML service runs beside the backend on the same plant laptop. It reads the team's SQLite database read-only and has one write path: anomaly events (and, if R3 allows, the consistency `manual_check`) posted through the existing API. The team's own intervention and re-check loop then handles them.

*(Diagram: ML layer architecture · 4 modules, 1 read path, 1 write path. See the shared doc for the drawing.)*

Modules A and B feed their results to D. They feed C only once real builds exist. Every finding gets its template sentence before it is posted.

| Layer | Choice | Why |
| --- | --- | --- |
| Language | Python 3.10+ | Same as the backend; reuses `src/can_decoder.py` as a library |
| Data | pandas, NumPy | Window, cell and trace feature tables |
| Models | scikit-learn (Isolation Forest, kNN), XGBoost | Small, fast on a laptop, TreeSHAP-compatible |
| Rules and baselines | Plain Python | Every model is compared with one |
| Change points | ruptures + an online CUSUM | Reference implementation from Truong et al. |
| Intervals | Conformal calibration in NumPy | Calibrated, non-crossing bounds |
| Explanations | shap, templates; optional local LLM | SHAP and rules decide, templates word it |
| Service | FastAPI on port 8001 with a small `/ml` page | No edits to `backend/main.py` |
| Model files | joblib, versioned in `ml/artifacts/` | Each event records the model version that raised it |
| Tests | pytest | Same runner as the team's 19 backend tests |

Full software architecture, folder layout, interfaces, write-back policy and test plan: Software architecture

## Data strategy: real where we can, synthetic where we must, always labelled

**Real data (Modules A and B)**

- Slice every capture into 10 s windows sliding every 2 s, and label each window from what is known about its session. The Wi-Fi session is labelled "degraded, cause unconfirmed" until the recording grid confirms termination.
- Record the supervised session on the car (Q13). It is done by a BAKO technician in state C, following the project's safety rules, with each cell at least 5 minutes long:

| | USB | Wi-Fi |
| --- | --- | --- |
| Terminator fitted | OK | OK on the bus; any loss is transport loss |
| Terminator missing | Termination | Termination plus transport loss |

  Plus one controlled loosening of the battery CAN connector, with its start and end times logged. This grid separates bus loss from transport loss and gives every learned class both transports. With R1 in place, the error counters add the physical ground truth.
- Augment healthy captures physically: drop frames at controlled rates, insert silences and repeat storms, and inject cell drifts. Augmented windows and samples are tagged `augmented` and used for training and sensitivity curves, never as the only test data.

**Synthetic fleet (Module C demo and tests)**

- 300 to 500 builds generated from the draft 17-operation route in `config/reference.json`, with written rules for times and rework so anyone can see what the models can and cannot learn.
- No CAN data is spliced into synthetic builds.
- Kept in its own database file, so it can never be posted by mistake.

**Honesty rules**

1. Every record, chart and PDF line from synthetic or augmented data is marked "simulated" or "augmented".
2. No synthetic or augmented metric is reported as a BAKO result.
3. Every result states its number of sessions, windows or samples, and its source.
4. Models are retrained on real builds as soon as the pilot produces them.

## Validation: how each module is judged

Each module is compared with a rule baseline. A model is promoted only if the bootstrap 95 % interval of its improvement over the baseline lies above zero; otherwise the rule ships, and we report that. Splits are always by session or build, never by random window. Targets below are proposed, not measured.

| Module | Test data | Metric | Baseline to beat | Proposed target |
| --- | --- | --- | --- | --- |
| ML-A1 link state | Real recording-grid sessions, leave one session out; session and window counts reported | Macro F1 over the 3 model-decided classes with bootstrap interval; full 5-class table alongside | Rule classifier with fitted thresholds | Interval of improvement above zero; otherwise the rule ships |
| ML-A2 change points | Real sessions with logged disturbance times, plus augmented frame drops | Detection delay; false alarms per hour on healthy captures | None for partial loss (rules catch only 3 missed periods or total silence) | A sustained drop to 92 % capture detected within 30 s; under 1 false alarm per hour |
| ML-B1 cell outliers | Real snapshots, plus injected drifts of 5 to 50 mV (augmented) | Smallest drift detected and delay, at ≤ 1 % false positives on untouched real snapshots | Robust z-score above 3 | Smaller or earlier detection than the z-score; reported as sensitivity, not field performance |
| ML-B2 consistency | Reference captures | False out-of-band flags on reference sessions | None today | No false flags on reference sessions; bands validated by BAKO before any anomaly is posted |
| ML-C1 remaining time | Real session (heuristic); synthetic fleet (learned model, sanity check) | Mean absolute error in hours; interval coverage | Sum of remaining target times | Reported only; no target on synthetic data |
| ML-C2 rework risk | Synthetic fleet, sanity check | AUC | Base rework rate | Reported only: shows the generator's rules are recovered |
| ML-D suggestions | Leave one out over real coded cases, once a family has 10 or more | Correct fix in the top 3 | Seed table; most frequent fix | Case count reported; no target before 10 cases |
| Sentences | All sentences generated | Share passing the faithfulness check | Template | 100 % (failures fall back to the template) |

<!-- measured:start (generated by python -m ml.pipeline.report) -->

**Measured** (see VALIDATION.md):

| Module | Data | Measured | Decision |
| --- | --- | --- | --- |
| ML-A1 link state | real test: 1 real session, 59 real windows; classes present: ok | macro F1 model 1.0 [1.0, 1.0] vs rule 1.0 [1.0, 1.0]; improvement 0.0 [0.0, 0.0] | rule ships: no improvement on real windows, and confounded with transport (USB only) |
| ML-A1 sensitivity (augmented) | 30 augmented, 1 real sessions, 1676 augmented, 59 real windows | macro F1 model 0.8144 [0.7571, 0.8601] vs rule 0.7987 [0.7325, 0.8478]; improvement [0.001, 0.0391] | sensitivity only, not a field result; confounded, never promoted |
| ML-A2 change points | 1 real, 40 augmented sessions, 59 real, 2360 augmented windows | drops to 92 % detected within 30 s: CUSUM 1.0 [1.0, 1.0], team gap rule 0.05 [0.0, 0.15]; delay median 10.4 s, max 13.5 s; false alarms 0 in 0.0355 h real, 0 in 0.7101 h augmented | advisories only; not promotable until a real disturbed session exists (Q13) |
| ML-B1 cell outliers | 51 real snapshots (969 cell points), 98 injected drift cases | smallest drift detected: forest 30 mV, z-score 10 mV; false positives forest 0.0093, z 0.001 | z-score ships (detects smaller drifts); sensitivity, not field performance |
| ML-B2 consistency | 1 reference session; 6 bands (6 provisional, 0 BAKO) | false out-of-band flags on reference sessions: 0 | advisories only until BAKO validates the bands (Q15) |
| ML-C1 remaining time (simulated) | 400 synthetic builds (80 test) | MAE 0.502 h vs 1.99 h for the target-time sum; 80 % interval coverage 0.83 | simulated, never a BAKO result; the heuristic runs on real sessions |
| ML-C2 rework risk (simulated) | 400 synthetic builds | AUC 0.638 vs 0.5; rule R3 recovered 0.248 vs stated 0.3 | simulated, never a BAKO result |
| ML-D suggestions | real coded cases per family: 0 link, 0 cell, 0 process, 0 other | families with retrieval on: 0 (needs 10 cases) | seed table answers (3 entries from team records, 9 placeholders until Q16) |
| Sentences | 131 findings, 262 sentences (en and fr) | template 262, LLM 0 (provider none); LLM rejected 0 | templates are the deliverable; the LLM check was not exercised on a live model |

<!-- measured:end -->

**Operating budget.** Each ML anomaly costs an operator an intervention and a re-check, and an open anomaly blocks completion. Target: at most one false ML anomaly per vehicle build, measured on real sessions. A module that exceeds it goes back to advisory-only.

**Impact measure.** Mean time to fix for connector faults (an existing KPI), compared on real builds before and after suggestions are shown. Reported only from real pilot builds.

## Research gap and contribution

We found no work that joins CAN-level machine learning and predictive process monitoring in one build record for low-volume vehicle assembly. This layer is designed to make that join. By 12 December it demonstrates the CAN and battery half on real data, and the process half as a pipeline ready for real builds.

| Research stream | What it does | What it leaves open |
| --- | --- | --- |
| CAN timing analysis | Detects intrusions from message intervals | Not used to diagnose physical link faults (termination, loose connectors) during assembly |
| EV battery fault diagnosis | Finds abnormal cells in vehicles on the road, from long operating histories | Not used as a per-vehicle consistency check at production power-up |
| Predictive process monitoring | Predicts remaining time and outcomes | Benchmarked mostly on business logs, rarely on vehicle assembly; we found none that adds CAN features, which this layer is built to do once real builds exist |
| Case-based repair recommendation | Suggests fixes from similar past faults | Not linked to machine evidence and SHAP explanations in the same record |

The contribution is the combination: one chassis-level event log in which a CAN link model and a battery model explain their findings, and those findings feed the same anomaly, intervention and re-check loop as every other fault.

## Plan to the 12 December submission, and risks

Data comes first, then the modules with real data, then the rest. The last two days are kept for validation and writing.

1. **1 Dec:** send R1 to R4 to the team and Q13 to Q17 to BAKO; `ml/` skeleton, read-only database access, window features (counts, repeats, silences), the Module A rule baseline.
2. **2 to 4 Dec:** recording session on the car if BAKO allows (Q13); label windows; ML-A1 classifier, novelty detector and ML-A2 change points with SHAP.
3. **4 to 6 Dec:** ML-B1 cell outliers, ML-B2 consistency bands, sentence templates.
4. **6 to 7 Dec:** Module D fix codes, seed table and tagging on the `/ml` page; ML-C1 heuristic.
5. **7 to 8 Dec:** write-back through `POST /api/events`, `/ml` page, pytest suite, end-to-end run with the gateway simulator.
6. **8 to 9 Dec (stretch):** synthetic fleet and the Module C demo; local LLM rewording.
7. **10 to 11 Dec:** validation table filled with measured results and intervals, report section, demo recording.
8. **12 Dec:** submission.

**Risks**

| Risk | Effect | Fallback |
| --- | --- | --- |
| No recording session on the car before 12 Dec | Module A classes rest on one session each and stay confounded with the transport | Train on augmented data, test on the real windows available, report the confound and the counts openly |
| R1 not done in time | No bus-side timing, no error counters | Use only arrival-robust features; state that the termination label is unconfirmed |
| The rule baseline matches the model | No measured gain for ML-A1 | Ship the rule; the ML value is in novelty detection and change points, which no rule covers |
| No healthy reference vehicle | ML-B2 bands stay provisional | Advisories only; no ML-B2 anomaly is posted |
| ML anomalies rejected or confusing for operators | Write-back fails or adds noise | `publish: false` (the default) keeps results on the `/ml` page |
| No LLM on the plant network | No reworded sentences | None needed: templates are the deliverable |
| Synthetic data seen as fake results | Credibility with the jury | Module C framed as a pipeline demo with no performance claim; honesty rules above |
| Time | Modules C and D slip | Ship A and B complete, D as the seed table, C as a slide |

## References

Venue and year were checked online for every linked entry. The unlinked method papers are standard references that were not re-checked here.

**CAN timing and change points**

1. H. M. Song, H. R. Kim, H. K. Kim, "Intrusion detection system based on the analysis of time intervals of CAN messages for in-vehicle network," ICOIN 2016, pp. 63–68. [link](https://researchr.org/publication/SongKK16)
2. K.-T. Cho, K. G. Shin, "Fingerprinting Electronic Control Units for Vehicle Intrusion Detection," USENIX Security 2016. [link](https://www.usenix.org/conference/usenixsecurity16/technical-sessions/presentation/cho)
3. H. Olufowobi et al., "Anomaly Detection Approach Using Adaptive Cumulative Sum Algorithm for Controller Area Network," ACM AutoSec 2019, doi 10.1145/3309171.3309178. [link](https://rcl.ece.iastate.edu/node/120)
4. C. Truong, L. Oudre, N. Vayatis, "Selective review of offline change point detection methods," Signal Processing, vol. 167, 107299, 2020. [link](https://arxiv.org/abs/1801.00718)
5. "Performance comparison of timing-based anomaly detectors for Controller Area Network: a reproducible study," arXiv 2307.04561. [link](https://arxiv.org/pdf/2307.04561)
6. "Vehicular Intrusion Detection System for Controller Area Network: A Comprehensive Survey and Evaluation," arXiv 2505.17274. [link](https://arxiv.org/pdf/2505.17274)
7. Study of CAN message frequencies during driving-mode transitions, NSF PAR 10094275. [link](https://par.nsf.gov/servlets/purl/10094275)
8. Vector Informatik, "Common High Speed Physical Layer Problems," AN-ANI-1-115. [link](https://cdn.vector.com/cms/content/know-how/_application-notes/AN-ANI-1-115_HS_Physical_Layer_Problems.pdf)

**Battery anomaly and end-of-line testing**

9. Y. Zhao, P. Liu, Z. Wang, L. Zhang, J. Hong, "Fault and defect diagnosis of battery for electric vehicles based on big data analysis methods," Applied Energy, vol. 207, pp. 354–362, 2017. [link](https://ideas.repec.org/a/eee/appene/v207y2017icp354-362.html)
10. "Fault diagnosis method for lithium-ion batteries in electric vehicles based on isolated forest algorithm," Journal of Energy Storage, 2022. [link](https://www.sciencedirect.com/science/article/abs/pii/S2352152X22002109)
11. "Fault detection method for electric vehicle battery pack based on improved kurtosis and isolation forest," Int. J. Green Energy, vol. 22, no. 3, 2024. [link](https://www.tandfonline.com/doi/full/10.1080/15435075.2024.2422463)
12. "Evaluation and prediction of lithium-ion battery pack inconsistency in electric vehicles based on actual operating data," Energy, 2025. [link](https://www.sciencedirect.com/science/article/abs/pii/S0360544225005213)
13. "An Inconsistency Fault Diagnosis Method for Lithium-Ion Cells in the Battery Pack Based on Piecewise Dimensionality Reduction and Outlier Identification," ASME J. Electrochem. Energy Conv. Storage, vol. 20, no. 1. [link](https://asmedigitalcollection.asme.org/electrochemical/article/20/1/011016/1141433/An-Inconsistency-Fault-Diagnosis-Method-for)
14. "Synthetic Data Generation for AI-Informed End-of-Line Testing for Lithium-Ion Battery Production," World Electric Vehicle Journal, 16(2):75, 2025. [link](https://doi.org/10.3390/wevj16020075)

**Predictive process monitoring**

15. I. Verenich, M. Dumas, M. La Rosa, F. M. Maggi, I. Teinemaa, "Survey and Cross-benchmark Comparison of Remaining Time Prediction Methods in Business Process Monitoring," ACM TIST 10(4):34, 2019. [link](https://arxiv.org/pdf/1805.02896)
16. I. Teinemaa, M. Dumas, M. La Rosa, F. M. Maggi, "Outcome-Oriented Predictive Process Monitoring: Review and Benchmark," ACM TKDD 13(2):17, 2019, doi 10.1145/3301300. [link](https://arxiv.org/abs/1707.06766)
17. J. Roider, A. Nguyen, D. Zanca, B. Eskofier, "Assessing the Performance of Remaining Time Prediction Methods for Business Processes," 2024. [link](https://cris.fau.de/publications/328671158)
18. "Evaluation of Artificial Intelligence Methods for Lead Time Prediction in Non-Cycled Areas of Automotive Production," arXiv 2501.07317. [link](https://arxiv.org/html/2501.07317v1)
19. Evaluating business process simulation by training predictive monitoring models on simulated logs, arXiv 2505.22316. [link](https://arxiv.org/html/2505.22316v1)

**Case-based fix recommendation**

20. "Knowledge-Intensive Diagnostics Using Case-Based Reasoning and Synthetic Case Generation," IEEE, 2022. [link](https://ieeexplore.ieee.org/document/9951157/)
21. "Case-based reasoning system for fault diagnosis of aero-engines," Expert Systems with Applications, 2022. [link](https://www.sciencedirect.com/science/article/abs/pii/S0957417422007047)
22. E. Olsson, "A Survey of Case-Based Diagnostic Systems for Machines." [link](https://pdfs.semanticscholar.org/e331/d7ca573cd6f27ab1615ceae888044cc6d64b.pdf)
23. "Explainable Artificial Intelligence Techniques for Accurate Fault Detection," arXiv 2404.11597. [link](https://arxiv.org/pdf/2404.11597v2)

**Explainability**

24. D. Martens et al., "Tell Me a Story! Narrative-Driven XAI with Large Language Models." [link](https://repository.uantwerpen.be/docman/irua/03c312motoM77)
25. "Explingo: Explaining AI Predictions using Large Language Models," arXiv 2412.05145. [link](https://arxiv.org/html/2412.05145)
26. T. Ichmoukhamedov et al., "How good is my story? Towards quantitative metrics for evaluating LLM-generated XAI narratives," arXiv 2412.10220. [link](https://arxiv.org/pdf/2412.10220)
27. "Explaining Process Control Optimisation Recommendations via GradientSHAP and Implicit Differentiation," arXiv 2607.14970. [link](https://arxiv.org/html/2607.14970)

**Method papers (standard, not re-checked here)**

28. F. T. Liu, K. M. Ting, Z.-H. Zhou, "Isolation Forest," ICDM 2008.
29. S. M. Lundberg, S.-I. Lee, "A Unified Approach to Interpreting Model Predictions," NeurIPS 2017.
30. S. M. Lundberg et al., "From local explanations to global understanding with explainable AI for trees," Nature Machine Intelligence, 2020.
31. T. Chen, C. Guestrin, "XGBoost: A Scalable Tree Boosting System," KDD 2016.
32. E. S. Page, "Continuous Inspection Schemes," Biometrika, 1954.
33. Y. Romano, E. Patterson, E. Candès, "Conformalized Quantile Regression," NeurIPS 2019.
34. J. C. Gower, "A General Coefficient of Similarity and Some of Its Properties," Biometrics, 1971.
