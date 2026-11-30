# Testing the whole system on the real hardware

Goal: the ISS board on the car sends CAN and sensor data over Wi-Fi to the backend on a laptop.
The phone app, the dashboard and the station page all work from that data, and the build record
PDF at the end holds everything. SMS is left on in the firmware but not tested here.

```
car battery CAN --> ISS board (gateway firmware) --Wi-Fi--> laptop: backend
                                                            |-- dashboard  (laptop browser)
                                                            |-- station page (laptop, Chrome or Edge)
                                                            '-- line app   (phone browser)
```

## 1. What you need

| Item | Note |
|---|---|
| ISS board (ESP32 + MCP2515, 8 MHz crystal) | the one used on 2026-11-23 |
| USB cable | powers the board and shows its messages |
| Laptop with the repository | backend, dashboard, station page |
| Phone | line app (Chrome on Android for QR scanning) |
| A **2.4 GHz** Wi-Fi network | a phone hotspot works. The ESP32 cannot join 5 GHz networks, and guest networks often block devices from reaching each other |
| The car, with BAKO staff present | same CAN wiring as on 2026-11-23 |
| Multimeter | to check the board's 12 V reading |

## 2. Prepare the laptop (once)

1. Connect the laptop to the Wi-Fi you will use. In Windows, set that network to **Private**
   (Settings, Network and internet, Wi-Fi, the network, Network profile type).
2. Find the laptop's address: run `ipconfig` and note the **IPv4 Address** of the Wi-Fi adapter,
   for example `192.168.43.120`.
3. In the `bako_can` folder, create the Python environment (skip if `.venv` exists):
   ```
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
4. Start the backend:
   ```
   .venv\Scripts\python -m backend
   ```
   The first time, Windows asks whether Python may use the network: tick **Private networks**
   and allow. Leave this window open for the whole test.
5. Open `http://localhost:8000/dashboard` on the laptop. It should show "No vehicle".

## 3. Prepare and flash the board

1. In the Arduino IDE, install the libraries **OneWire** and **DallasTemperature**
   (Library Manager).
2. Open `firmware/gateway/config.h` and set:
   - `WIFI_SSID` and `WIFI_PASSWORD`: your Wi-Fi. **Do not commit this file with the real
     password.** Put `CHANGE_ME` back before committing.
   - `BACKEND_HOST`: the laptop address from step 2.2.
   - Leave `GATEWAY_ID` as `esp32-bms-001`, port `5000`, crystal `MCP_8MHZ`, speed
     `CAN_250KBPS`, mode `MCP_NORMAL`.
3. Close any Serial Monitor and the station page (they hold the port), open
   `firmware/gateway/gateway.ino`, board **ESP32 Dev Module**, port COM6, **Upload**. If it
   cannot connect, hold the BOOT button while it says "Connecting...".
4. Open the Serial Monitor at **115200**. Expected:
   ```
   # BAKO gateway esp32-bms-001 starting
   # CAN ready, normal mode (acknowledging)
   # probe 0 address {...}            (one line per temperature probe, if fitted)
   # WARNING: cellular module not answering    (expected: no SIM module tested)
   # uplink connected
   # status frames=0 sent=0 can=1 wifi=1 rssi=-55
   ```
   The board LED: **off** = no Wi-Fi, **blinking** = Wi-Fi but no backend, **on** = sending to
   the backend.
5. On the dashboard, the gateways table shows `esp32-bms-001` connected.

Bench check passed: the board reaches the backend before you go near the car.

## 4. On the car

### 4a. Wiring (from the car's wiring diagram and the ISS report, see `DOCS_FINDINGS.md`)

The car's CAN bus has only two members: the battery and the dashboard. The motor controller has
no CAN and there is no OBD-II port on this car.

1. **CAN:** CAN-H and CAN-L from the battery's CAN line to the MCP2515 blue terminal. The battery's
   round CAN connector has four pins: 12VDC, GND, CAN-H, CAN-L (`docs/Communication CAN.pdf`).
2. **Ground, always:** a wire from the car's 12 V ground to the board's GND. Use the **GND pin of
   the battery's round CAN connector**, or the DC-DC's **black 12V− wire**. Without it the
   DC-DC and handbrake readings are meaningless.
3. **Power:** laptop USB is fine for testing. For a permanent install, the board is designed to
   run from the car's 12 V on its **J9** terminal (DC-DC **red-white 12V+** wire, through a fuse).
   Never use the battery pack or any orange cable.

### 4b. Check the CAN termination (car off, 2 minutes)

Meter on ohms, between CAN-H and CAN-L at the board's blue terminal:

| Reading | Meaning | Action |
|---|---|---|
| about 60 ohm | correct, two terminators | nothing |
| about 120 ohm | only one terminator | close the yellow **J1 jumper** on the MCP2515 module |
| very high / open | none | plug the dashboard's small CAN plug back in, and close J1 |

A missing terminator is the likely cause of the 92 % capture (the ISS team saw 95 % and fixed it
the same way). Also check that the dashboard's small white CAN plug is pushed into its socket.

### 4c. Test steps

Run these steps in order and note each result in the table in section 5.

| # | Step | Expected |
|---|---|---|
| 1 | Car on | Serial Monitor: `frames=` rises about 25 per second. Dashboard gateway frames rise, battery values appear (pack voltage, charge, cells) |
| 2 | **Phone:** open `http://<laptop IP>:8000/app`, pick **Manager 1**, type the chassis number, model BAKO-B1, gateway `esp32-bms-001`, **Open build session** | Dashboard shows the car in progress, phase 0 |
| 3 | Pick an operator in the app. For each step of phases 0 to 2: **Start**, then **Finish**, **OK** (enter a value where asked). Manager moves the phase with **Manage** after each phase | Steps turn confirmed on the phone and the dashboard; the 3D car builds up |
| 4 | Record one fault on purpose: on one step choose **Not OK**, open **Faults**, describe it, then record the fix and re-check OK | Fault appears on the dashboard and closes after the fix |
| 5 | Phase 3: start and finish `P3-BATT-MOUNT` and `P3-BMS-CONNECT` | From here a missing battery message counts as a data gap |
| 6 | **Laptop, Chrome or Edge:** open `http://localhost:8000/station`. Header "Build record" shows `session N open`. Press **Connect gateway** (it uses the Wi-Fi gateway), then **Start test** | Verdict PASS or FAIL after 10 s, and "Saved to the build record (session N)" |
| 7 | Battery fault check: if the battery still reports fault level 2, code 27, step 6 gives FAIL with that problem. That is a real result: note it | FAIL is recorded as an attempt |
| 8 | Unplug CAN-H for about 10 s, then plug it back | Dashboard alert "BMS silent", a data gap is flagged. A station test run during the unplug fails on gaps and missing messages; after re-plugging, **Re-test after fix** passes those tests |
| 9 | Charge port: on the station page press **Start** on row 15, then plug the charger in within 60 s | PASS, saved to the build record. While the charger is plugged in, the board also works in listen-only mode (not needed) |
| 10 | Confirm `P3-BATT-CHECK` in the app, then finish phases 4 to 6 the same way | All steps confirmed |
| 11 | Board sensors: measure the DC-DC output (red-white to black) with the multimeter and compare with "12 V out" on the dashboard. Pull and release the handbrake and watch the handbrake value | 12 V within about 0.3 V (else fine-tune `DIV_V12` in `config.h`, now 4.774 from the ISS design). Handbrake must flip with the lever; if it shows engaged when released, set `HANDBRAKE_INVERT` to 1. Ignore "current in/out": they are the solar panel and MPPT currents, not wired |
| 11b | Charge level: compare the station page's two charge figures (battery and cells) with the charge on the car's dashboard | Note which one matches the dashboard |
| 12 | **Manager:** declare the car complete in the app | Build record PDF created: Dashboard, Vehicles, the chassis, Record. Check it lists the steps, the fault and fix, the station page tests, battery and sensor evidence, alerts and gaps |
| 13 | Unplug the board's USB | After about 10 s the dashboard shows the gateway offline |

## 5. Results sheet

| # | Result (OK / problem) | Note |
|---|---|---|
| Bench: board connects to backend | | |
| 1 Frames and battery values | | |
| 2 Session opened from the phone | | |
| 3 Steps and phase moves | | |
| 4 Fault and fix | | |
| 6 Station test saved | | |
| 8 Unplug: alert, gap, re-test | | |
| 9 Charge port | | |
| 11 12 V reading vs multimeter | | |
| 12 PDF complete and correct | | |
| 13 Gateway offline detected | | |

## 6. If something does not work

| Symptom | Check |
|---|---|
| LED off, no `# uplink connected` | Wi-Fi name or password wrong, or the network is 5 GHz only |
| LED blinking, no `# uplink connected` | `BACKEND_HOST` is not the laptop's current IPv4; backend not running; Windows firewall blocked Python (allow it on Private networks); laptop and board on different networks |
| Phone cannot open the app | Phone on another network, or firewall. Use the laptop IP, not `localhost` |
| `can=0` in the status line | MCP2515 not answering: check the module wiring and the 8 MHz crystal setting |
| `frames=0` with the car on | CAN-H and CAN-L swapped or loose, car not on, wrong bus speed |
| Battery repeats one frame, cells never arrive | `CAN_MODE` was changed to listen-only; set `MCP_NORMAL` |
| Station page says "not linked" | It was opened as a file or from `python -m http.server`. Open `http://localhost:8000/station` |
| Station result "Not saved: no open session" | Open the session in the app first, and make sure the chassis on the station page is the same |
