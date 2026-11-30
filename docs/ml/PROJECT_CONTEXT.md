# BAKO Build Record: Project Context

Nov 30, 2026 · @Hedi

## At a glance

Team Sanfour Ghadhben is building a hybrid digital build record for BAKO Motors for the IEEE TSYP14 IAS Challenge: one chronological record per chassis, filled by operator events before power-up and by a CAN gateway after it. The Phase 2 proof of concept works end to end on a real BAKO vehicle and on recorded data; the final submission deadline is 12 December 2026.

| Item | Value |
| --- | --- |
| Industrial partner | BAKO Motors, Ben Arous, Tunisia: solar-assisted electric utility vehicles |
| Problem in one line | BAKO cannot prove, measure or compare how each vehicle was built |
| Selected approach | C, hybrid digital build record (weighted score 4.50 of 5) |
| Tagline | "CAN-centred, not CAN-only" |
| Closing line | "From quality that is good but unrecorded to quality that is provable" |
| Stack | ESP32 + MCP2515 gateway on a team-built PCB; Python FastAPI + SQLite backend; three web pages |
| Repository | [mariemselmi/IAS\_BAKO](https://github.com/mariemselmi/IAS_BAKO) (private; contains BAKO data) |
| Phase 2 report | "From Unrecorded to Provable Quality" (`main.pdf`, 7 pages) |
| Status | Backend 19/19 tests, decoder 8/8, full build run with the simulator, one session on the real car over Wi-Fi |
| Next layer | ML intelligence layer (separate proposal), built on top without changing this code |

## Industrial problem and AS-IS process

BAKO obtained ECE homologation in June 2026 and is scaling to about 300 vehicles a year (about 1.2 per working day). Conformity of production requires proof that every series vehicle matches the approved type, but today a vehicle's build history lives in operators' memory, a few paper notes and CAN logs on a laptop that are not linked to any chassis.

**Problem statement (Phase 1):** BAKO cannot currently prove, measure or compare how each vehicle was built. Production events, manual checks and CAN data are not joined to chassis identity, so the cost of quality is unmeasurable.

**Phases and vehicle states.** A vehicle passes through seven phases, mapped from a site visit and BAKO documents. The state decides what evidence can exist:

| Phase | Work | Vehicle state | Evidence today |
| --- | --- | --- | --- |
| 0 Start | Manager brings the chassis in, starts the build verbally | A, bare chassis | None |
| 1 Mechanical | Suspension, steering, wheels | A to B | Memory only |
| 2 Wiring and distribution | Harness, connectors, fuse and relay box | B, rolling and wired | Memory or paper (estimated) |
| 3 Power electronics | Controllers, BMS, HV cabling | C, electrical integration | Paper serials, not linked to chassis |
| 4 Power-up and CAN | Technician's safe activation; the battery starts talking | C, CAN bus live | CAN log on a laptop, not linked to chassis or phase |
| 5 Remaining work and checks | Remaining work, checks, rework of 10 to 20 min each | Near complete | Rework and causes not logged |
| 6 Completion | Manager declares "ready for verification" | Ready for verification | Verbal, no record |

**Bottlenecks**

- **B1, information:** build history lives in people's memory.
- **B2, evidence gap before CAN:** phases 0 to 3 leave no machine-readable evidence.
- **B3, context gap after CAN:** CAN data is not linked to a chassis or a phase.
- **B4, invisible rework:** faults are fixed and forgotten, so causes cannot be found.
- **B5, no time data:** cycle, waiting and lead time cannot be calculated.

**Baseline indicators (Phase 1):** about 300 vehicles a year, 10 to 20 minutes per unlogged connector rework, an estimated 1 to 2 hours to rebuild one vehicle's history, no consolidated build record.

**Facts added in Phase 2:** no electrical documentation was available on the line, so CAN messages were decoded from captures; the vehicle's CAN bus links only the battery and the dashboard (motor controller, lights and switches use plain wires); and the battery's own state of charge can drift from the dashboard value.

## Solution and TO-BE process

The assembly work does not change; what changes is that every step leaves a record, joined to the chassis, at the moment it happens. The record is an event log in the shape process mining expects (case = chassis, activity, timestamp, resource).

**Approaches compared (Phase 1, scores 1 to 5)**

| Criterion | Weight | A Digital traveller | B CAN only | C Hybrid record | D Commercial MES |
| --- | --- | --- | --- | --- | --- |
| Process coverage | 20 % | 5 | 2 | 5 | 5 |
| Automatic evidence | 15 % | 1 | 5 | 5 | 4 |
| Traceability | 20 % | 4 | 3 | 5 | 5 |
| Cost (CAPEX, licences) | 15 % | 5 | 4 | 3 | 1 |
| Implementation ease | 10 % | 5 | 5 | 3 | 2 |
| Analytics | 15 % | 3 | 3 | 5 | 4 |
| Scalability | 5 % | 2 | 4 | 5 | 5 |
| **Weighted score** |  | 3.75 | 3.50 | **4.50** | 3.80 |

C stays first while cost and implementation ease together weigh less than 45.5 % (25 % in the baseline); D never overtakes it. B is blind to phases 0 to 3; D is too costly for about 1.2 vehicles a day.

**TO-BE process**

1. The manager opens a build session in the line app by scanning or typing the chassis number, choosing the model and the gateway that will be fitted.
2. For each route operation, the operator taps Start, then Finish, and confirms OK or not OK, with a value where one is measured (torque, continuity, frame tolerance). This is the evidence for phases 0 to 3.
3. A fault is recorded as an anomaly, then closed by an intervention (what was done) and a re-check.
4. After `P3-BMS-CONNECT`, the gateway's CAN frames and sensor readings are stored against the same session; from then on a missing battery message is a data gap.
5. The connectivity test station runs 14 checks on the battery and its CAN link and saves every result into the session.
6. The manager declares "production complete, ready for verification"; the backend writes the PDF build record.

| AS-IS bottleneck | TO-BE answer |
| --- | --- |
| B1 history in memory | One session per chassis, every event stored with time, station and user |
| B2 no evidence before CAN | Operator start, finish and confirmation events with measured values |
| B3 CAN not linked | Gateway bound to the session; every frame stored with the chassis |
| B4 invisible rework | Anomaly, intervention and re-check events; rework ratio and time to fix |
| B5 no time data | Lead, operation and waiting time computed from the events |

## System architecture

The system has four layers: the vehicle, the team's gateway, the backend, and the pages and outputs people use. Operator events enter at the bottom layer through the line app; CAN evidence enters at the top through the gateway; both meet in the same event log.

*(Diagram: TO-BE system architecture · 4 layers. See the shared doc for the drawing.)*

Every event carries chassis, activity, timestamp, resource, phase and user. The gateway never sends a message on the vehicle bus; it only acknowledges frames so the battery keeps transmitting.

## Vehicle and CAN facts

The car's CAN bus is 250 kbit/s, SAE J1939 style with 29-bit identifiers and Intel byte order, and carries only two nodes: the battery (BMS, address `0xF4`) and the dashboard (address `0x28`). Everything below was measured on the car or checked against BAKO's battery protocol document.

**Nodes**

| Node | Address | On this car's CAN? |
| --- | --- | --- |
| Battery (BMS) | `0xF4` | Yes |
| Dashboard (instrument display) | `0x28` | Yes, the only other node; holds the bus terminator |
| Motor controller (MCU) | `0xEF` | No: plain wires in the wiring diagram; no OBD port on this car |
| On-board charger | `0xE5` | Not in the diagram |
| Multimedia | `0x38` | Not fitted |

In every battery ID the `28` is the dashboard's address: `0x18FF28F4` is battery (`F4`) to dashboard (`28`). Priority bits are masked off, so `0x98FF28F4` decodes as `0x18FF28F4`.

**Battery messages** (from `config/reference.json`; decoder in `src/can_decoder.py`)

| CAN ID | Content | Nominal period |
| --- | --- | --- |
| `0x18FF28F4` | Pack summary: pack voltage, current, SOC, status flags, fault level and code | 100 ms |
| `0x18FE28F4` | Cell extremes (min and max cell) | 100 ms |
| `0x18C828F4` to `0x18CC28F4` | Cell voltages, 4 per frame (19 cells), big-endian, 1 mV/bit | 2,500 ms each |
| `0x18B428F4` | Four battery temperatures | 500 ms |
| `0x18FFE5F4` | Charge request | 1,000 ms |

The decoder also handles 12 auxiliary frames `0x18D001AA` to `0x18DB01AA` (handbrake, DC-DC, MPPT, GPS). On this car those were produced by the ISS board from its own analog inputs, not by vehicle nodes. The BAKO v2 protocol document is wrong for the battery frame layouts and right for the auxiliary frames.

**Measured on the car (23 Nov 2026, USB, 74 s)**

- 1,852 frames at 25.0 frames/s, every message type at its nominal rate (about 100 %), 0 unknown IDs, 0 receive errors.
- Pack 60.7 V, SOC 12 %, cells 3,192 to 3,202 mV, 24 to 25 °C.
- Fault level 2, error code 27: meaning unknown, not in the battery documentation.
- Status flag `0x04` = battery depleted.

**Bus mode.** Listen-only failed: with no node acknowledging (charger unplugged, dashboard plug found unplugged), the battery repeated one frame without end and the cell and temperature frames never arrived. The gateway therefore runs the MCP2515 in normal mode: it acknowledges frames but never transmits a message of its own.

**Vehicle variants:** BAKO Bee (about 60 V system) and B-Van (76.8 V). Battery spec document: 72 V, 230 Ah, 24-cell pack; the car tested reports 19 cells.

## Gateway hardware and firmware

The gateway is a custom two-layer PCB designed in KiCad and assembled by the team (from the ISS senior project board), costing about 240 TND in components and drawing under 6 W from the vehicle's 12 V.

**Board**

- ESP32 microcontroller; MCP2515 CAN controller (8 MHz crystal) with a TJA1051T transceiver; three SPI headers allow up to three CAN buses.
- Inputs: three DS18B20 temperature probes, two ACS712 current sensors, voltage dividers for the 12 V lines (×4.77) and the 72 V and solar lines (×40.2), a handbrake input, an expansion connector.
- Powered from 12 V (terminal J9) through a buck regulator, with reverse-polarity protection, fuses and Zener clamps. Status LEDs on GPIO 25 and 26.
- CAN wires on the module's blue screw terminal (H, L); the green CAN1/CAN2 terminals are not connected to it. Termination jumper J1: off on an already terminated line.
- Ground: use the 12 V negative only, never the HV battery negative.

**Firmware folders**

| Folder | Purpose | State |
| --- | --- | --- |
| `firmware/receiver_mcp2515` | Minimal receiver for the ISS board, prints every frame over USB at 115200 baud | Flashed and tested on the car |
| `firmware/gateway` | Full gateway: CAN + sensors every 2 s + status every 10 s over Wi-Fi TCP, local alert rules, LEDs, SMS via SIM800L | Compiles (PlatformIO, 71 % flash); run on the car over Wi-Fi |
| `firmware/receiver` | Plain ESP32 with built-in TWAI controller | Compiles, not flashed |
| `firmware/sender` | Bench sender replaying the recorded log onto a bench bus (never on a vehicle) | Compiles, not flashed |

Both MCP2515 firmwares carry a fixed copy of the `mcp_can` 1.5.1 library: the stock one crashes the ESP32 when a frame's length field reads above 8. Network name, backend address, bus speed, bus mode, divider ratios and LED pins sit in `firmware/gateway/config.h`.

**Line protocol (gateway to backend, text over TCP port 5000)**

- `HELLO <gateway_id>`, first line; nothing is accepted before it.
- `Extended ID: ...` frame lines (the older `[ms] ID: ...` format is also accepted).
- `SENSOR_JSON:{...}` board readings, e.g. `v12_dc_out`.
- `ALERT:{"rule":...,"sms":true}` when the gateway raised an alert locally; `SMS_RESULT <id> OK|ERR`.
- Backend to gateway: `TIME <unix>`, `CONFIG {json}`, `SMS <id> <phone> <text>`.

The backend timestamps every line on arrival, so the gateway needs no clock of its own.

## Backend

A FastAPI service with an SQLite database, run on a laptop on the plant network: HTTP on port 8000, gateway TCP on port 5000, data in `var/` (`var/bako.db`, PDFs, reports, photos). The database runs in WAL mode.

**Modules (`backend/`)**

| File | Role |
| --- | --- |
| `main.py` | REST API + WebSocket; serves `/app`, `/dashboard`, `/station` |
| `ingest.py` | Gateway TCP ingest: timestamps every line, binds it to chassis and session, buffers measurements |
| `records.py` | Sessions, gateway binding, operator and manager events, validation |
| `alerts.py` | Alert rules with hysteresis, acknowledgement, escalation SMS |
| `gaps.py` | Missing BMS frames, gateway offline, unconfirmed and missing operations |
| `kpi.py` | The 11 KPIs and analytics views |
| `reports.py` | Build record PDF at completion, shift report, weekly PDF |
| `export.py` | CSV and IEEE 1849 XES export |
| `config.py`, `runtime.py`, `db.py`, `hub.py`, `clock.py` | Config loading, shared runtime, database, WebSocket hub, time |

The older pipeline in `src/` (decoder, replay, event store, file and serial ingest) still runs standalone and is what the backend imports for decoding.

**Database tables:** `chassis`, `sessions` (open or complete, current phase and station, PDF path), `gateway_bindings` (gateway, session, from, to), `events` (the event log), `can_frames` (raw frames with server time), `measurements` (decoded and sensor values), `anomalies`, `interventions`, `alerts`, `gaps`, `sms_outbox`, `reports`.

**Event model.** Every event has a case (chassis), an activity, a server timestamp, a resource (station or gateway), a phase and a user. A gateway is bound to a session for a time interval; each frame is stored against the session the gateway is bound to when it arrives. The user is kept for traceability only: indicators are computed by station or phase, never by person (Tunisian law 2004-63).

**App event types** (`POST /api/events`): `open_session`, `bind_gateway`, `phase_change`, `operation_start`, `operation_end`, `confirmation`, `manual_check`, `anomaly`, `intervention`, `alert_ack`, `completion`, `station_check`. Opening a session and declaring completion need a user with the manager role; operations must be in the model's route; a completed session accepts no further events; an `anomaly` needs only `anomaly_type` and a session.

**Rules**

- **Gap detection:** a battery message silent for more than 3 periods (at least 2 s, only after `P3-BMS-CONNECT`); a gateway silent for 10 s (one gap, not one per message); an operation finished but not confirmed within 15 min; operations never confirmed at completion.
- **Alerts:** `bms_fault`, `bms_silent`, `dcdc_out_of_range` (outside 11 to 14.5 V), `temp_critical` (85 °C) are critical and send SMS; `temp_warning` (70 °C), `cell_imbalance` (50 mV spread), `session_idle` (60 min) are warnings. Escalation SMS if a critical alert is not acknowledged within 10 min.
- **Complete record:** every route operation confirmed, no open anomaly, CAN capture at least 95 %.

**KPIs** (`GET /api/kpi?from&to&group_by`): traceability coverage, CAN capture rate, data gaps flagged, lead time, operation time (against target), waiting time, rework ratio, first-pass rate, mean time to fix, alert response time, work in progress. Grouping by day, week, chassis, operation, station, phase or type; never by individual.

**Main endpoints**

| Path | Purpose |
| --- | --- |
| `GET/PUT /api/config` | Reference data, including the route |
| `POST /api/sessions`, `GET /api/sessions[/{id}]`, `POST /api/sessions/{id}/complete` | Sessions |
| `POST /api/events` | All operator and manager events |
| `GET /api/anomalies`, `GET /api/alerts`, `POST /api/alerts/{id}/ack` | Faults and alerts |
| `GET /api/vehicles`, `/api/vehicles/{chassis}/history`, `/record.pdf` | Vehicle history and build record |
| `GET /api/kpi`, `/api/analytics/{view}`, `/api/reports[/{type}]` | Indicators and reports |
| `GET /api/export/csv`, `/xes`, `/frames.csv` | Exports |
| `GET /api/live`, `/api/gateways`, `POST /api/gateways/{id}/config`, `GET /api/sms` | Live state and gateways |
| `WS /ws`, `WS /ws/frames` | Live updates; raw frames for the station page |

API docs are served at `/docs`.

## Route and reference config

`config/reference.json` holds a **draft** 7-phase route of 17 operations for model `BAKO-B1`; phases, operations, stations and target times are placeholders until BAKO sends its real route. It can be edited live through `PUT /api/config`.

| Phase | Operation code | Station | Target (min) | Measured check |
| --- | --- | --- | --- | --- |
| 0 Chassis intake | `P0-CHASSIS-SCAN` | S0 Intake | 10 |  |
| 0 | `P0-FRAME-CHECK` | S0 | 20 | −2 to 2 mm |
| 1 Suspension and axles | `P1-AXLE-MOUNT` | S1 Suspension | 60 |  |
| 1 | `P1-AXLE-TORQUE` | S1 | 15 | 85 to 95 Nm |
| 1 | `P1-BRAKES` | S1 | 45 |  |
| 2 Wiring harness | `P2-HARNESS-ROUTE` | S2 Harness | 90 |  |
| 2 | `P2-HARNESS-CONT` | S2 | 20 | 0 to 1 Ω |
| 3 Battery and BMS | `P3-BATT-MOUNT` | S3 Battery | 40 |  |
| 3 | `P3-BMS-CONNECT` (starts CAN) | S3 | 15 |  |
| 3 | `P3-BATT-CHECK` (station page) | S3 | 10 |  |
| 4 Power electronics | `P4-DCDC` | S4 Power electronics | 30 |  |
| 4 | `P4-MPPT` | S4 | 60 |  |
| 4 | `P4-MOTOR` | S4 | 60 |  |
| 5 Body and trim | `P5-BODY` | S5 Body | 120 |  |
| 5 | `P5-LIGHTS` | S5 | 30 |  |
| 6 Final test | `P6-FUNCTION-TEST` | S6 Final test | 45 |  |
| 6 | `P6-SOLAR-TEST` | S6 | 20 | 0.3 to 30 A |

**Other reference data**

- **CAN:** gap rule active in phases 3 to 6 from `P3-BMS-CONNECT`, gap factor 3, minimum 2 s; the 9 battery messages and their periods (see Vehicle and CAN facts).
- **Thresholds:** BMS silent 5 s; DC-DC 11 to 14.5 V; temperature warning 70 °C, critical 85 °C; gateway offline 10 s; complete record at 95 % capture. Provisional: cell spread 50 mV, session idle 60 min, escalation 10 min, unconfirmed operation 15 min.
- **Shifts:** A 06:00 to 14:00, B 14:00 to 22:00, C 22:00 to 06:00; workdays Monday to Saturday; timezone Africa/Tunis.
- **Users (placeholder):** `mgr-01` manager, `sup-01` supervisor, `op-01`, `op-02`, `op-07` operators. No login yet: users pick their ID in the app.
- **Gateways:** `esp32-bms-001`, `esp32-bms-002`.
- **Anomaly types offered in the app:** missing part, wrong part, damage, torque out of spec, wiring fault, battery fault, test failed, other.
- **Contacts:** supervisor and escalation phone numbers are placeholders.

## User pages

Three web pages are served by the backend; all assets (three.js r128, IBM Plex and Barlow Condensed fonts) are local, so they work offline at the plant.

| Page | Path | Users | What it does |
| --- | --- | --- | --- |
| Line app | `/app` (`static/app.html`) | Manager, operators, on a phone | Pick a user; scan (BarcodeDetector, Chrome on Android) or type the chassis; open a session with a gateway; start, finish and confirm operations; record faults with an optional photo, interventions and re-checks; declare completion |
| Production dashboard | `/dashboard` (`static/dashboard.html`) | Manager | Vehicles in progress, live battery values, alerts, gateways, vehicle history, analytics, reports, exports; a 3D model of the car (`twin.js`) that fills in as phases complete |
| Connectivity test station | `/station` (`ui/connectivity_check.html`) | Technician at the battery | 14 checks in 10 s plus a guided charge-port test; saves each locked result to the session as a `station_check` event |

**Station page checks:** battery talking, frames acknowledged (no repeats), all 9 message types arriving, no gaps, 19 of 19 cells, 4 of 4 temperature sensors, pack voltage, every cell, balance and temperature in range, pack voltage equal to the sum of the cells, no battery fault, main contactor closed, charge level for release.

**Design rules (ISA-101 operator-screen practice):** grey base, colour only for results (pass, running, fault), one primary action, a test-step table, a status bar. Shared tokens in `static/theme.css`; the checklist of generic patterns to avoid is in `ui/UI_REVIEW.md`. The station page also runs standalone over Web Serial (Chrome or Edge) with the board on USB; replays are never saved.

## Running and testing

The whole system runs without hardware: the simulator replays the real BAKO capture over TCP in place of the gateway. Python 3.10 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt        # fastapi, uvicorn, fpdf2, pyserial, pytest, httpx
.venv/bin/python -m backend                       # HTTP :8000, gateway TCP :5000 (--db, --tcp-port)
.venv/bin/python tools/gateway_sim.py --fault-at 30 --overheat-at 60
# open http://<pc-ip>:8000/app, /dashboard, /station, /docs
.venv/bin/python -m pytest tests                  # backend end-to-end tests
python tests/test_decoder.py                      # decoder tests on real frames
```

On macOS port 5000 is taken by AirPlay: use `--tcp-port 5050` and the same port for the simulator.

**Simulator options** (`tools/gateway_sim.py`): `--host`, `--port`, `--gateway` (default `esp32-bms-001`), `--log` (default the real capture), `--speed`, `--duration`, `--no-bms`; fault injection `--fault-at` (battery fault level 2, code 27), `--silent-at` (battery silent for 10 s), `--overheat-at` (motor probe 88 °C), `--dcdc-low-at` (DC-DC output 10.4 V), each from t seconds.

**Standalone pipeline (`src/`)**

```bash
python src/ingest.py data/raw/bms_log_car_Bako.txt --chassis BK26-0146 --db events.db
python src/replay.py data/raw/bms_log_car_Bako.txt --chassis BK26-0146 --stats
python src/serial_ingest.py --port COM6 --baud 115200 --chassis BK26-0146 --db live.db
```

**Test status**

| Part | Result |
| --- | --- |
| Decoder (`tests/test_decoder.py`) | 8 of 8 on real frames |
| Backend (`tests/test_backend.py`) | 19 of 19: ingest, binding, events, alerts, gaps, KPIs, reports, exports, station link |
| Recorded log ingest | 3,197 frames to 21,557 events, 0 unknown IDs |
| System test, 28 Nov | Full route with the simulator, faults, PDF, XES, KPIs all pass |
| Not yet tested | SMS on the SIM800L, phone app on a real phone, shift and weekly reports, multimeter cross-check of the board inputs |

## Validation results against Phase 1 targets

The PoC meets every Phase 1 target except CAN capture over Wi-Fi (92.1 % against 95 %), whose likely cause is the missing bus terminator.

| Indicator | Target | Result |
| --- | --- | --- |
| CAN capture rate | 95 to 100 % | About 100 % over USB; 92.1 % over Wi-Fi (2,679 of 2,907 expected frames) |
| Data gaps flagged | 100 % | 100 % of injected gaps and silences |
| Traceability coverage | 95 to 100 % | 17 of 17 operations confirmed; record held incomplete until capture reaches 95 % |
| Lead time per vehicle | Computed | Computed automatically from the events |
| Rework ratio | Measured | Measured for the first time, by station and phase |
| Gateway cost | 150 to 250 TND | About 240 TND |

| Validation step | What was done | State |
| --- | --- | --- |
| V1 Log replay | Real 3,197-frame capture through the full pipeline | Done |
| V2 Bench test | Bus speed confirmed; gateway loss detected; buffering not built | Partial |
| V3 One-chassis pilot | One session on the vehicle over Wi-Fi, all 17 operations confirmed, one fault, one acknowledged alert | Partial |
| V4 Cross-check | Board sensor readings against a multimeter | Pending |
| V5 Multi-chassis pilot | Several vehicles and gateways at once | Pending |

**Full build with fault injection (simulator):** one operation confirmed not OK, a fault opened, closed by an intervention and re-checked OK; four injected faults (battery fault, silent battery, motor at 88 °C, DC-DC at 10.4 V) each raised a critical alert; stopping the gateway flagged a gap about 10 s later. On completion the backend produced a 3-page PDF and an XES log of 1 trace and 52 events, correctly marked incomplete because capture had fallen to 76 %.

**Impact (preliminary):** rebuilding one vehicle's history drops from an estimated 1 to 2 hours to seconds, an upper bound of 300 to 600 hours a year at 300 vehicles (estimate). The main value is conformity of production: proof per vehicle lowers the risk of a failed audit. Records are paperless; the gateway draws under 6 W.

## Known limitations, gaps and open questions

**Limitations (from the report)**

- CAN capture over Wi-Fi is 92.1 %, below target. The terminator sits in the dashboard, whose CAN plug was found unplugged; the ISS project fixed the same symptom with a 120 Ω terminator (95 % to over 99 %).
- The gateway does not buffer during a network loss, so a Wi-Fi outage shows as a gap instead of being filled.
- Board sensor inputs are not yet cross-checked against a multimeter; first readings were invalid (no common ground, wrong divider ratios, since fixed in config).
- Lights and switches are not on CAN, so they are not yet recorded electronically.
- Battery fault code 27 is unknown; the battery's SOC can drift from the dashboard value.
- The route is a draft; users pick their identity without a login; only one vehicle has been tested.

**Gaps between the poster and reality**

| ID | Poster said | Reality |
| --- | --- | --- |
| G1 | Listen-only gateway | Normal mode needed on this car (acknowledges, never transmits) |
| G3 | CAN covers the vehicle | Only the battery and dashboard are on CAN |
| G4 | Mobile gateway over a network | Done over Wi-Fi TCP; a phone hotspot was enough |

**Open questions for BAKO**

- Q1: What does fault level 2, error code 27 mean?
- Q2: Is there a second battery CAN line separate from the charger line?
- Q3: The real list of stations, operations and target times.
- Q4: Permission and a slot for the one-chassis pilot.
- Q5: Pinout of the battery CAN connector for a clean, documented tap.
- Q6: Source of the "about 300 vehicles a year" figure.
- Q7 to Q12: final-test checklist, 12 V loads and currents, component list per variant, critical connectors (see `docs/CONNECTIVITY_CHECKS.md`).

**Next steps toward the Phase 3 MVP:** fit the terminator and target over 99 % capture; gateway buffering; multimeter cross-check (V4); read the light and switch wires on the expansion inputs; a real pilot on one chassis from start to finish (V3), then several at once (V5).

## Conventions and working rules

Anyone building on this project, including the ML layer and Claude Code sessions, follows these rules.

**Code and data**

- Do not modify the team's code (`backend/`, `src/`, `firmware/`, `ui/`, `tools/`, `tests/`, `config/`). New work goes in its own folder and integrates through the public API.
- Read the team's database read-only; write to the build record only through `POST /api/events`.
- Keep raw CAN frames next to decoded values so any decoding can be re-checked.
- Never present simulated or synthetic data as BAKO results; label it everywhere.
- Never rank or report by individual operator; group by station, phase, shift or time.
- The repository contains a real BAKO capture: check with BAKO before anything is pushed public. No real Wi-Fi passwords in `config.h`.
- Commit only when asked.

**Safety on the vehicle**

- Connect the gateway only in state C, after a safe power-up by a BAKO technician.
- Do not touch HV (orange) cables; ground to the 12 V negative only.
- Never connect the bench sender to a vehicle; do not add a terminator on an already terminated bus.

**Writing (reports and docs)**

- Plain, simple language; explanatory report prose; no em dashes.
- Measured values and estimates are marked as such; targets are never stated as results.
- IDs are stable: work packages A1, B2, C4; validation V1 to V5; gaps G1 to G4; questions Q1 to Q12; wow features W1 to W9 (see `docs/IAS_PLAN.md`).

**Working style:** design together first, then build; plain language; visual aids help; "how do I X" means give steps, not run X on the user's machine.

## Sources

- Phase 2 technical report: "From Unrecorded to Provable Quality: A Hybrid Digital Build Record for Low-Volume Electric Vehicle Assembly at BAKO Motors," Team Sanfour Ghadhben (`main.pdf`).
- Repository [mariemselmi/IAS\_BAKO](https://github.com/mariemselmi/IAS_BAKO), commit `11a7648` ("Link test station to backend, apply BAKO document fixes, add test docs"): `README.md`, `config/reference.json`, `backend/`, `src/can_decoder.py`, `tools/gateway_sim.py`.
- Repository docs: `docs/IAS_PLAN.md` (plan, verified facts, decisions, gotchas), `docs/DOCS_FINDINGS.md` (battery spec, wiring diagram, CAN network), `docs/SYSTEM_TEST_2026-11-28.md`, `docs/HARDWARE_TEST.md`, `docs/CONNECTIVITY_CHECKS.md`.
- Phase 1 poster content: BAKO End-to-End Production Monitoring and Analytics.
- Challenge brief: IAS Challenge, TSYP14 Technical Challenge.
