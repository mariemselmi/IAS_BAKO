# System test, 2026-11-28

Whole repository at commit `668872e` (backend, dashboard, phone app and gateway firmware
added). Tested on Windows 11, Python 3.12, without hardware: the gateway simulator stood in
for the ISS board and replayed the real BAKO capture.

## Results

| Part | Test | Result |
|---|---|---|
| Decoder | `python tests/test_decoder.py` | PASS, 8/8 |
| Backend | `python -m pytest tests` | PASS, 17/17 |
| Recorded log ingest | `src/ingest.py` on the BAKO capture | PASS, 3,197 frames, 21,557 events, 0 unknown |
| Serial ingest (file mode) | `src/serial_ingest.py --file` | PASS, same counts |
| Firmware `receiver` | compile, ESP32 | PASS, 22 % flash |
| Firmware `sender` | compile | PASS, 27 % flash |
| Firmware `receiver_mcp2515` | compile | PASS, 23 % flash |
| Firmware `gateway` | compile | PASS, 71 % flash, after installing the **OneWire** library |
| Gateway sim to backend | TCP uplink, real capture replayed | PASS, 0 invalid lines, 0 unknown IDs |
| Phone app | open a session as manager, bind gateway `esp32-bms-001` | PASS |
| Phone app | start, finish and confirm an operation | PASS |
| Route | all 17 operations, one NOT OK, fault raised, intervention, re-check OK | PASS |
| Alerts | injected BMS fault, BMS silent, motor 88 °C, DC-DC 10.4 V | PASS, 4 critical alerts raised |
| Alerts | acknowledge from the dashboard | PASS |
| Gap detection | gateway stopped | PASS, `gateway_offline` gap flagged about 10 s later |
| Dashboard | live view, 3D twin builds up phase by phase, battery, alerts | PASS |
| Completion | declare complete | PASS, record marked **incomplete** because CAN capture was 76 % (gateway was offline at the end); correct |
| Build record PDF | 3 pages: route, anomaly and intervention, battery and board evidence, alerts, gaps, event log | PASS |
| Exports | XES (1 trace, 52 events), CSV (53 rows), KPIs | PASS |

## Observations to discuss

1. **Phase does not advance by itself.** Confirming every operation of a phase leaves the vehicle
   in the old phase until a manager moves it in the app. The dashboard showed "Phase 0" while work
   was at station S3. Option: advance automatically, or prompt the manager, when a phase's
   operations are all confirmed.
2. **Station page and backend were separate. Fixed the same day.** The station page is now served
   by the backend at `/station`, reads the gateway's frames over the backend (`/ws/frames`, needed
   because the gateway firmware sends over Wi-Fi, not USB), and saves every locked result as a
   `station_check` event. The build record PDF has a "Connectivity checks (station page)" section
   with each attempt and every test of the last one. Tests: 19/19 pass; checked in the browser with
   the simulator.
3. **No SMS in the simulation.** Every alert shows "SMS: no". By design the gateway sends alert SMS
   itself, so this can only be tested on the board with the SIM800L.
4. **Output folder.** `--db` moves the database only; build record PDFs still go to `var/` in the
   repository (ignored by git, so harmless).
5. **Gateway firmware needs OneWire** (and DallasTemperature) installed in the Arduino IDE.

## Not tested yet

- Gateway firmware on the ISS board (Wi-Fi uplink, board sensors, LEDs, SIM800L SMS)
- Phone app on a real phone (QR scan needs Chrome on Android)
- Shift and weekly reports (they trigger on the shift calendar)
- Station page live on the car
