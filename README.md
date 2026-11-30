# BAKO hybrid digital build record

**From unrecorded to provable quality.** IEEE TSYP14 IAS Challenge, Phase 2. Industrial partner: BAKO Motors, Ben Arous, Tunisia.
Team Sanfour Ghadhben: Mohamed Hedi Ben Jemaa, Ibrahim Fourati, Mariem Selmi, Salmen Kotti.

BAKO builds solar-assisted electric utility vehicles and is preparing to scale to about 300 a year. Today it cannot prove,
measure or compare how each vehicle was built: production events, manual checks and CAN data are not joined to the chassis.
This repository holds the solution, a **hybrid digital build record**: operators record every operation, fault and fix from a
phone before the vehicle is powered, and a gateway on a PCB built by the team adds the battery's CAN messages once the bus is
alive. A backend joins both into one event log per chassis, flags gaps, raises alerts, computes indicators and produces a PDF
build record and an IEEE 1849 XES export. A machine learning layer (`ml/`) runs on top, read-only.

| Read | Where |
|---|---|
| Phase 2 report (5 pages, IEEEtran) | [`report/main.pdf`](report/main.pdf), source in [`report/`](report/) |
| Presentation (22 animated slides) | [`presentation/IASBAKOPRESENTATION.html`](presentation/IASBAKOPRESENTATION.html), script in [`presentation/SCRIPT.md`](presentation/SCRIPT.md) |
| ML layer | [`docs/ml/`](docs/ml/) and [`ml/`](ml/) |
| Software specification | `BAKO_Software_Specification.pdf` (draft v0.1) |

## Contents

1. [The industrial problem](#1-the-industrial-problem)
2. [AS-IS process](#2-as-is-process)
3. [State of the art and comparison](#3-state-of-the-art-and-comparison)
4. [TO-BE process](#4-to-be-process)
5. [Architecture](#5-architecture)
6. [Proof of concept and validation](#6-proof-of-concept-and-validation)
7. [Machine learning layer](#7-machine-learning-layer)
8. [Impact and roadmap](#8-impact-and-roadmap)
9. [Repository layout](#9-repository-layout)
10. [Running it](#10-running-it)
11. [Hardware](#11-hardware)
12. [Status](#12-status)

---

## 1. The industrial problem

![BAKO in numbers](docs/img/key_numbers.png)

> BAKO cannot currently prove, measure or compare how each vehicle was built. Production events, manual checks and CAN data
> are not joined to chassis identity, so the cost of quality is unmeasurable.

After ECE homologation, every series vehicle must be shown to match the approved type (conformity of production). Today the
build history is spread across operators' memory, a few paper notes and CAN log files linked to no chassis. Rebuilding one
vehicle's history is estimated at one to two hours.

## 2. AS-IS process

A vehicle passes through seven phases and three states that decide what evidence can exist.

![Build states observed at BAKO](docs/img/build_states.png)

*State A, bare chassis. State B, rolling and wired. State C, after a safe power-up, when the battery talks on the CAN bus.*

![AS-IS swimlane](docs/img/asis_swimlane.png)

*AS-IS swimlane from site observation and BAKO documents. Red markers show where information is lost.*

<table><tr>
<td width="50%"><img src="docs/img/bottlenecks.png" alt="Five bottlenecks"></td>
<td width="50%"><img src="docs/img/constraints.png" alt="Constraints and design implications"></td>
</tr><tr>
<td><em>Five bottlenecks, B1 to B5.</em></td>
<td><em>Constraints and their design implication (Phase 1). The listen-only line was later replaced: see <a href="#5-architecture">design decisions</a>.</em></td>
</tr></table>

Work on the car in Phase 2 added three facts: no electrical documentation was available, so the CAN messages were decoded from
captures; the CAN bus links only the battery and the dashboard; and the battery's own state of charge can drift from the
dashboard value.

## 3. State of the art and comparison

The design follows process mining: the build record is an **event log whose case is the chassis** (case, activity, timestamp,
resource). Tracking follows IEC 62264, indicators ISO 22400-2, the export IEEE 1849 (XES), the battery messages SAE J1939.

<table><tr>
<td width="45%"><img src="docs/img/research_gap.png" alt="Research gap"></td>
<td width="55%"><img src="docs/img/patents.png" alt="Patent landscape"></td>
</tr><tr>
<td><em>Patents and practice cover production context or bus evidence, not both.</em></td>
<td><em>Patent landscape and what each leaves uncovered for BAKO.</em></td>
</tr></table>

Four approaches were scored on seven weighted criteria (scores 1 to 5): (A) a digital traveller, (B) CAN logging only,
(C) the hybrid record, (D) a commercial MES with a logger.

<table><tr>
<td width="50%"><img src="docs/img/decision_matrix.png" alt="Decision matrix"></td>
<td width="50%"><img src="docs/img/sensitivity.png" alt="Sensitivity"></td>
</tr><tr>
<td><em>The hybrid record scores 4.50, against 3.80, 3.75 and 3.50.</em></td>
<td><em>C stays first until cost and implementation ease weigh more than 45.5 % (25 % in the baseline).</em></td>
</tr></table>

## 4. TO-BE process

The assembly work does not change; each step now leaves a record joined to the chassis when it happens. Each step answers one
of the bottlenecks. Steps 4 and 5 need the CAN bus.

![TO-BE flow](docs/img/tobe_flow.png)

```mermaid
flowchart LR
  subgraph People["People, from phase 0 (phone)"]
    S1[1 Open session<br/>scan chassis] --> S2[2 Start, finish,<br/>confirm] --> S3[3 Fault, fix,<br/>re-check]
  end
  subgraph Car["Car, after P3-BMS-CONNECT"]
    S4[4 CAN frames and<br/>sensors stored] --> S5[5 Test station<br/>14 checks in 10 s]
  end
  S3 --> S4
  S5 --> S6[6 Completion<br/>PDF + XES]
```

<table><tr>
<td width="50%"><img src="docs/img/asis_to_tobe.png" alt="AS-IS gap to TO-BE mechanism"></td>
<td width="50%"><img src="docs/img/design_choices.png" alt="Pilot design choices"></td>
</tr><tr>
<td><em>From each AS-IS gap to the TO-BE mechanism.</em></td>
<td><em>Pilot design choices. Local buffering on the gateway is planned, not built yet.</em></td>
</tr></table>

## 5. Architecture

![TO-BE architecture](docs/img/tobe_architecture.png)

```mermaid
flowchart LR
  BMS["Battery BMS<br/>J1939, 250 kbit/s"] -- CAN --> GW["Gateway PCB<br/>ESP32 + MCP2515"]
  GW -- "Wi-Fi, TCP" --> BE["Backend<br/>FastAPI + SQLite"]
  BE --> APP["Line app (phone)"]
  BE --> DASH["Dashboard"]
  BE --> ST["Test station"]
  BE --> OUT["PDF build record<br/>XES, CSV"]
  BE -. "SMS requests, config, time" .-> GW
  BE -- "read-only" --> ML["ML layer (ml/)"]
  ML -- "POST /api/events<br/>(off by default)" --> BE
```

**The gateway** is a two-layer PCB designed in KiCad and assembled by the team: an ESP32, an MCP2515 CAN controller with a
TJA1051T transceiver (up to three CAN buses), three DS18B20 probe inputs, two ACS712 current inputs, dividers for the 12 V
(x4.77) and the 72 V and solar lines (x40.2), a handbrake input and an expansion connector, powered from the vehicle's 12 V with
reverse-polarity protection, fuses and Zener clamps. Components cost about 240 TND. The firmware streams every CAN frame, and
the sensors every 2 s, over TCP.

**Design decisions backed by evidence:**

| Decision | Evidence |
|---|---|
| CAN at 250 kbit/s | live capture on the car, later confirmed by the battery protocol |
| Gateway acknowledges frames | in listen-only mode the battery repeated one frame without end and the other messages never came; in normal mode every message type arrived at its nominal rate. The gateway never sends a message of its own |
| Fixed CAN driver | the stock library crashed the ESP32 when a frame's length field read above 8; a bound check removed the crash |
| Check CAN termination | 92.1 % capture over Wi-Fi; the ISS project went from 95 % to over 99 % with a 120 ohm terminator |
| Two charge figures | the battery's figure can drift; a voltage-based estimate is shown next to it |
| Gaps only after power-up | before `P3-BMS-CONNECT` silence is normal |

<details><summary>Phase 1 poster versions of the architecture and flow (superseded)</summary>

![Phase 1 architecture](docs/img/phase1_architecture.png)
![Phase 1 TO-BE flow](docs/img/phase1_tobe_flow.png)

*Phase 1 planned a listen-only gateway; the car test changed that (see the table above).*
</details>

## 6. Proof of concept and validation

The proof of concept covers the whole chain. The gateway was fitted to a BAKO vehicle with two firmware versions: one printing
frames over USB, and the full gateway joining Wi-Fi (a phone hotspot was enough). A simulator replays the real capture over TCP
in place of the gateway and injects faults, so the same backend code is tested without the car.

![CAN capture per run](docs/img/can_capture.png)

*CAN capture per run against the Phase 1 target of 95 % (all measured). The simulator run ended with the gateway stopped, so the
record was correctly held incomplete.*

| Step or target | Result (measured) | State |
|---|---|---|
| V1 Log replay | 3,197 frames to 21,557 events, no unknown ID; decoder 8/8, backend 19/19 tests | done |
| V2 Bench test | bus speed confirmed; gateway loss detected; no buffering yet | partial |
| V3 One chassis | Wi-Fi session from a phone, 17 of 17 operations, one fault, one alert | partial |
| V4 Cross-check | sensor inputs against a multimeter | pending |
| V5 Multi-chassis | several vehicles and gateways | pending |
| Gaps flagged, target 100 % | 100 % of injected gaps and silences | met |
| Traceability, target 95 to 100 % | 17 of 17 operations confirmed | met |
| Lead time, rework | computed from the events, by station and phase | met |
| Gateway cost, target 150 to 250 TND | about 240 TND | met |

**Full build with fault injection (simulator).** One operation was confirmed not OK, then fixed and re-checked. Four injected
faults (battery fault, silent battery, motor at 88 °C, DC-DC at 10.4 V) each raised a critical alert; stopping the gateway
flagged a gap about 10 s later. The backend produced a three-page PDF and an XES log of one trace and 52 events, marked
incomplete because capture fell to 76 %.

![Validation ladder](docs/img/validation_ladder.png)

## 7. Machine learning layer

The rules catch what is already known. The ML layer targets what they cannot see: a link that runs but loses frames, a cell
drifting below any limit, and the fix that worked last time. It runs as its own service (`python -m ml`), reads the team
database read-only and writes back only through `POST /api/events`, off by default. Every model has a rule baseline and replaces
it only if a bootstrap 95 % interval of its improvement lies above zero. Every row is labelled real, augmented or synthetic.

<table><tr>
<td width="45%"><img src="docs/img/ml_architecture.png" alt="ML architecture"></td>
<td width="55%"><img src="docs/img/ml_results.png" alt="ML results"></td>
</tr><tr>
<td><em>Read-only on the team database, one write path, rules until a model beats them.</em></td>
<td><em>Augmented data. Top: 8 % frame loss from 40 s; the CUSUM alarms 10 s later, the team gap rule does not fire. Bottom: share of injected cell drifts detected at about 1 % false positives.</em></td>
</tr></table>

| Module | Result (data) | Ships |
|---|---|---|
| ML-A1 link state | macro F1 1.0 vs rule 1.0 (real, healthy windows only) | rule |
| ML-A2 change points | 20 of 20 sustained drops caught in 30 s, median 10.4 s, vs 5 % for the team gap rule; 0 false alarms in 0.75 h (augmented) | advisory |
| ML-B1 cell outliers | smallest drift detected 10 mV (z-score) vs 30 mV (Isolation Forest) (augmented) | z-score rule |
| ML-B2 consistency | 0 false flags on the reference capture (real) | advisory |
| ML-C1, C2 | MAE 0.502 h vs 1.99 h; AUC 0.638 (400 synthetic builds) | simulated only |
| ML-D fixes | 0 real coded cases; seed table | seed table |

No model is promoted yet, because no real degraded session exists. Details: [`docs/ml/REPORT.md`](docs/ml/REPORT.md),
[`docs/ml/VALIDATION.md`](docs/ml/VALIDATION.md), [`docs/ml/DEMO.md`](docs/ml/DEMO.md).

## 8. Impact and roadmap

Measured values come from validation; the others are estimates from the Phase 1 baseline, to be measured in the Phase 3 pilot.

- **Technical (measured):** one record per chassis joined to its CAN evidence; every injected gap flagged; battery and link
  checked in 10 s; rework, first-pass rate and time to fix visible by station and phase.
- **Economic (estimate):** rebuilding one vehicle's history (one to two hours) becomes an export of seconds, an upper bound of
  300 to 600 hours a year at 300 vehicles; the gateway costs about 240 TND and moves to the next vehicle; no licence fees.
- **Environmental (expected):** paperless records, less repeated work and scrap, a gateway under 6 W.

![Pilot KPI targets](docs/img/kpi_targets.png)

*Pilot KPIs with their proposed acceptance targets. These are targets, not measured results.*

![Roadmap](docs/img/roadmap.png)

**Next, for the Phase 3 MVP:** fit the terminator and aim above 99 % capture; buffer on the gateway during a network loss;
cross-check every sensor (V4); read the light and switch wires on the expansion inputs; record a supervised session with real
faults so the ML can be judged; pilot on one chassis, then several (V5).

---

## 9. Repository layout

```
IAS_BAKO/
  backend/               production monitoring backend (FastAPI + SQLite)
    main.py              REST API + WebSocket, serves the app and the dashboard
    ingest.py            gateway TCP ingest: timestamps every line, binds it to chassis/session
    records.py           sessions, gateway binding, operator/manager events
    alerts.py            alert rules, escalation, SMS requests to the gateway
    gaps.py              gap detection: missing BMS frames, gateway offline, unconfirmed operations
    kpi.py               KPI engine and analytics views
    reports.py           vehicle build record PDF, shift report, weekly PDF
    export.py            CSV and IEEE 1849 XES export
    static/app.html      operator / manager phone app (/app)
    static/dashboard.html  dashboard (/dashboard)
    static/twin.js       3D digital twin driven by real phase, operation, anomaly and alert data
    static/theme.css     shared design tokens: colour for state only (pass, running, fault)
    static/vendor/       three.js r128 (MIT) and the fonts (SIL OFL), served locally so it works offline
  config/reference.json  route, expected CAN messages, thresholds, contacts, stations, shifts, users, gateways
  firmware/
    gateway/             gateway PCB firmware: CAN + sensors + Wi-Fi uplink + local alerts/SMS + LEDs
    receiver/            ESP32 receiver, prints frames over USB
    receiver_mcp2515/    same, for the MCP2515 board (8 MHz crystal), with a fixed mcp_can library
    sender/              ESP32 bench sender, replays the recorded log onto a bench bus
  src/
    can_decoder.py       decoder for the 22-frame BAKO CAN protocol
    replay.py            parser for the log format, emits one event per signal
    event_store.py       SQLite event store, one table for machine and human events
    ingest.py            recorded log -> decode -> store
    serial_ingest.py     live ESP32 serial -> decode -> store
  tools/
    gateway_sim.py       gateway simulator over TCP (replays the recording, injects faults)
    make_sender_frames.py  builds firmware/sender/frames.h from the recorded log
  ui/connectivity_check.html  station page: live battery checks, record and export
  ml/                    ML layer on top (own service, read-only on the team database)
  tests/                 decoder and end-to-end backend tests
  docs/                  plan, connectivity checks, hardware test, system test, ml/ docs, img/ figures
  report/                Phase 2 report (LaTeX source, figures, scripts, main.pdf)
  presentation/          Phase 2 slides (index.html), outline and speaker script
  data/raw/bms_log_car_Bako.txt  real capture from a BAKO battery, 3,197 frames
```

## 10. Running it

Requires Python 3.10 or newer.

### Decoder and recorded log, no extra packages

```bash
python tests/test_decoder.py
python src/ingest.py data/raw/bms_log_car_Bako.txt --chassis BK26-0146 --db events.db
python src/replay.py data/raw/bms_log_car_Bako.txt --chassis BK26-0146 --stats
python src/serial_ingest.py --file data/raw/bms_log_car_Bako.txt --chassis BK26-0146 --realtime
```

### Backend, app and dashboard, no hardware

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m backend                     # HTTP on :8000, gateway TCP on :5000
```

On Windows use `.venv\Scripts\python`. On macOS port 5000 is taken by the AirPlay receiver; use `--tcp-port 5050` (and
`--port 5050` for the simulator).

In a second terminal, start a simulated gateway (replays the real BAKO recording, plus board sensors):

```bash
.venv/bin/python tools/gateway_sim.py --fault-at 30 --overheat-at 60
```

- Phone app: `http://192.168.1.20:8000/app` from a phone on the same network (use the backend laptop's address; on the laptop
  itself, `http://localhost:8000/app`). Pick a user at the top (manager to open sessions), scan or type the chassis ID
  `BK26-0146`, open the session with gateway `esp32-bms-001`, then start, finish and confirm operations.
- Dashboard: `http://localhost:8000/dashboard`.
- Station page through the backend: `http://localhost:8000/station`.
- API docs: `http://localhost:8000/docs`.
- Tests: `.venv/bin/python -m pytest tests`.

Data lives in `var/` (database, build record PDFs, reports, anomaly photos).

### ML layer

```bash
.venv/bin/pip install -r ml/requirements.txt
.venv/bin/python -m ml --team-db var/bako.db --port 8001   # ML service and the /ml page
.venv/bin/python -m pytest ml/tests                         # 195 passed, 2 skipped
.venv/bin/python -m ml.pipeline.report --run                # regenerate every evaluation and the docs
```

### Report and slides

```bash
.venv/bin/python report/figures/scripts/make_ml_data.py    # ML numbers and plot data for the report
cd report && latexmk -pdf main.tex                          # report/main.pdf
```

Open `presentation/IASBAKOPRESENTATION.html` in Chrome or Edge (arrow keys to move, F for full screen). It needs an internet connection for
the fonts and the animation library, and it loads the 3D car from `backend/static/twin.js`.

### What the backend does

| Part | Implemented as |
|---|---|
| Ingest | TCP server; `HELLO`, `Extended ID: ...` frames (and the older `[ms] ID:` format), `SENSOR_JSON:`; every line timestamped on arrival |
| Binding | `gateway_bindings` (gateway, session, from, to); frames and measurements stored against the session the gateway is bound to at arrival time; a gateway moved to another car is re-bound from the app |
| Event log | `events` table, case = chassis, activity, timestamp, resource = station or gateway; operator ID kept separately |
| Gap detection | missing BMS message (3 x its period, min 2 s, only after `P3-BMS-CONNECT`), gateway offline (10 s), operation ended without confirmation (15 min), operations never confirmed at completion. A full gateway outage is one gap, not one per message |
| KPI engine | all 11 KPIs, `GET /api/kpi?from=2026-11-28&to=2026-11-30&group_by=station` (never by individual) |
| Alerts | rules with hysteresis; escalation SMS when a critical alert is not acknowledged within 10 min |
| Reports | build record PDF at completion, shift report (web page + SMS summary) at the end of each shift, weekly PDF on Monday, CSV and XES on demand |
| Backend to gateway | `SMS 12 +21600000000 BAKO ALERT S3 BK26-0146 ...` (SMS request: request number, phone, text), `TIME 1795996800` (clock, Unix seconds), `CONFIG {"phones":["+21600000000"],"dcdc_min_v":11.0,"dcdc_max_v":14.5,...}` (thresholds and phone numbers) |

Additions to the line protocol, both sent by the gateway: `ALERT:{"rule":"bms_fault","sms":true}` when it raised an alert
locally (marks the alert `sms_sent`), and `SMS_RESULT 12 OK` (or `SMS_RESULT 12 ERR`) after an SMS request.

### Decisions to review

- **Who sends alert SMS.** The gateway evaluates the SMS rules and sends the SMS itself, so alerts still work when the backend is
  down. The backend evaluates the same rules for the dashboard, and only asks the gateway to send SMS for escalations and shift
  reports. Set `contacts.sms_mode` to `"backend"` to have the backend request every alert SMS instead.
- **CAN mode: normal, not listen-only.** See the [design decisions](#5-architecture). Switch `CAN_MODE` to `MCP_LISTENONLY` in
  `firmware/gateway/config.h` only on a line where another node acknowledges.
- **Provisional thresholds** in `config/reference.json`: cell spread 50 mV, session idle 60 min, escalation 10 min,
  unconfirmed operation 15 min.
- **Complete record** (traceability coverage) means: every route operation confirmed, no open anomaly, and CAN capture at least 95 %.
- **Roles.** Opening a session and declaring completion need a user with the manager role. There is no login yet: users pick
  their ID in the app (pilot on the plant network only).
- **Route.** `config/reference.json` holds a draft 7-phase route for model `BAKO-B1`; replace it with BAKO's real phases,
  operations, stations and target times. `PUT /api/config` edits it.

## 11. Hardware

### Flash the gateway (gateway PCB)

1. Edit `firmware/gateway/config.h`: `GATEWAY_ID` (`esp32-bms-001`), Wi-Fi name and password, backend PC address
   (`192.168.1.20`) and TCP port (`5000`), and the board items: ADC divider ratios, ACS712 variant, LED pins, SIM pins.
   Do not commit real Wi-Fi passwords.
2. `cd firmware/gateway && pio run -t upload` (or Arduino IDE: open `gateway.ino`, board "ESP32 Dev Module", install OneWire and
   DallasTemperature).
3. Open the serial monitor at 115200 baud: copy the printed DS18B20 addresses into `PROBES` in `config.h` and flash again.
4. In the dashboard, Gateways should show the board as connected. `POST /api/gateways/esp32-bms-001/config` pushes the
   thresholds and the supervisor phone number to it.

### Bench test (no car)

| Qty | Part | Use |
|---|---|---|
| 2 | ESP32 dev board (ESP32-DevKitC) | one receiver, one bench sender |
| 2 | 3.3 V CAN transceiver, SN65HVD230 or TJA1051T/3 | one per ESP32 |
| 2 | 120 ohm resistor | bus termination, one at each end of the bench bus |
| 2 | USB cable | power and data |
| | jumper wire, a short twisted pair | bus and signal wiring |

The ESP32's built-in CAN controller (TWAI) is used, so no MCP2515 is needed. Wiring, same on both boards:

| ESP32 | Transceiver |
|---|---|
| GPIO 5 | TX (CTX / D) |
| GPIO 4 | RX (CRX / R) |
| 3V3 | VCC |
| GND | GND |

Join CAN-H to CAN-H and CAN-L to CAN-L between the two transceivers, put one 120 ohm resistor across CAN-H and CAN-L at each
end, and share GND.

1. Set the bus speed in both sketches to `CAN_BITRATE_250K` (250 kbit/s, confirmed on the car on 2026-11-23).
2. Generate the sender's frame table: `python tools/make_sender_frames.py`
3. Flash `firmware/sender` to one board and `firmware/receiver` to the other (Arduino IDE or arduino-cli, board "ESP32 Dev Module").
4. Install pyserial: `pip install -r requirements.txt`
5. Start live ingest on the receiver's port: `python src/serial_ingest.py --port COM5 --chassis BK26-0146`

On a real vehicle, only the receiver is used. Do not add a 120 ohm resistor there. Never connect the bench sender to a vehicle.

### MCP2515 board

The board carries an ESP32 and an MCP2515 CAN module (HW-184), so it uses `firmware/receiver_mcp2515`.

- The module's crystal reads **8.000**, so the sketch uses `MCP_8MHZ`. A 16 MHz module needs `MCP_16MHZ`.
- CAN-H and CAN-L come out on the module's **blue screw terminal** (H and L). The green CAN1/CAN2 terminals on the main board
  are not connected to it.
- The sketch bundles a fixed copy of the `mcp_can` 1.5.1 library in `src/mcp_can`. The stock library crashes the ESP32 when a
  frame's length field reads above 8 (it overruns an 8-byte buffer and corrupts its SPI pointer).
- The sketch prints at 115200 baud: `python src/serial_ingest.py --port COM6 --baud 115200 --chassis BK26-0146 --db live.db`

### Connectivity check page

`ui/connectivity_check.html` is the station screen. It decodes the battery messages and runs 14 automatic checks plus a manual
charge-port step: battery talking, messages acknowledged (no repeats), all 9 message types arriving, no data gaps, 19 of 19
cells, 4 of 4 temperature sensors, pack voltage, every cell, balance and temperature in range, pack voltage equal to the sum of
the cells, no battery fault, main contactor closed, charge level for release. It follows operator-screen practice (ISA-101):
grey base, colour only for results, one primary action, a test-step table and a status bar (`ui/UI_REVIEW.md`).

- **With the backend (recommended):** start `python -m backend` and open `http://localhost:8000/station`. The page reads the
  Wi-Fi gateway's frames through the backend and saves every result to the vehicle's build record. Replays are never saved.
  Full hardware procedure: `docs/HARDWARE_TEST.md`.
- **Standalone, board on USB:** close the Arduino Serial Monitor, run `python -m http.server 8000` in the repository folder,
  open `http://localhost:8000/ui/connectivity_check.html` in Chrome or Edge, **Connect gateway**, pick the board's port
  (`COM6`), keep 115200 baud. Without the car, **Demo recording** replays the recorded capture.

Tested on 2026-11-23: the recorded capture passes all 14 checks; the car's real frames raise the battery fault (level 2, code 27)
and a 12 % charge warning; a repeat storm and a mid-check loss of the cell messages are both detected. Spread, temperature and
charge limits are provisional until BAKO confirms them.

### Tested on the BAKO car (2026-11-23)

| Finding | Detail |
|---|---|
| Bus speed | **250 kbit/s** confirmed |
| Bus mode | **Normal mode needed.** In listen-only mode the battery repeated one frame without end and the cell and temperature frames never arrived: nothing on this line acknowledges when the charger is unplugged |
| USB capture | 74 s, 1,852 frames, 25.0 frames/s, 0 unknown IDs, 0 receive errors, 12,491 events stored; every frame type at its nominal rate |
| Wi-Fi session | phone session, 17 of 17 route operations, one fault, one acknowledged alert; capture 92.1 % (2,679 of 2,907 expected frames) |
| What is on this line | battery (BMS) and dashboard only; handbrake, DC-DC, MPPT, GPS, motor controller and lights are not CAN devices on today's car |
| Battery at the time | 60.7 V, 12 % charge, cells 3,192 to 3,202 mV, 24 to 25 °C, fault level 2, error code 27 (meaning unknown, to ask BAKO) |

## 12. Status

| Part | State |
|---|---|
| Decoder, all 22 frames | working, 8/8 tests pass on real frames |
| Recorded log ingest | working, 3,197 frames -> 21,557 events, 0 unknown |
| Live serial ingest | working on the car, about 100 % capture over USB |
| Gateway firmware (`firmware/gateway`) | flashed and run on the car over Wi-Fi (92.1 % capture); sensor ratios corrected, cross-check against a multimeter (V4) next; no buffering yet |
| MCP2515 receiver firmware | flashed and tested on the car |
| Plain ESP32 receiver and bench sender | compile cleanly, not yet flashed (needs the two-board bench kit) |
| Connectivity check page | working on recordings and test scenarios; not yet run live on the car |
| Backend (ingest, binding, event log, alerts, gaps, KPIs, reports, API, WebSocket) | working, 19/19 tests pass; run end to end with the simulator replaying the real recording |
| Phone app (`/app`) | working; QR scan needs a browser with BarcodeDetector (Chrome on Android), otherwise type the chassis ID |
| Dashboard (`/dashboard`) | working: live view, vehicle history, analytics, alerts, reports, exports |
| XES export (IEEE 1849) | working (`/api/export/xes`) |
| ML layer (`ml/`) | milestones M0 to M9 done, 195 tests pass; rules ship, no model promoted yet |
| Stop and state tagging (A, B, C) | not started |

## Data note

`data/raw/bms_log_car_Bako.txt` is a capture from a BAKO battery. Check with BAKO before pushing this repository anywhere public.
