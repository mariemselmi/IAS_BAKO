# Findings from the new documents (2026-11-29)

Five new files in `docs/`. Read in full; the ISS report and the wiring diagram were analysed
in depth.

| File | What it is | Value |
|---|---|---|
| `main.pdf` | ISS team's senior project report (178 pages) on the exact board we use | **Very high** |
| `ev wirring diagram.pdf` | The car's full electrical schematic | **Very high** |
| `bat72230Ah.pdf` | Battery spec (72 V 230 Ah, 24-cell pack) with the car's **CAN network protocol** | **High** |
| `Communication CAN.pdf` | Pinout of the battery's round CAN connector | Medium, practical |
| `2_EM701.102.V01-motor PDF.pdf` | Motor drawing (60 V, 3 kW, 3000 rpm) | Low |

---

## 1. The CAN network: who is on it

From `bat72230Ah.pdf` (protocol section, same message IDs as our car) and the wiring diagram.

| Node | Address | On our car's CAN? |
|---|---|---|
| Battery (BMS) | 0xF4 | **Yes** |
| Dashboard (instrument display, "DPLY") | 0x28 | **Yes**: the only other node |
| Motor controller (MCU) | 0xEF | **No**: in the wiring diagram it uses plain wires (forward, reverse, brake, speed), no CAN |
| On-board charger (CCS) | 0xE5 | Not in the diagram (charging is a plain 60 V socket) |
| Multimedia (MMC) | 0x38 | Not fitted |

- In every battery ID, the `28` is the dashboard's address: `0x18FF28F4` = from the battery (F4)
  to the dashboard (28). The battery talks to the dashboard.
- The wiring diagram draws the CAN pair (yellow and teal) from the **dashboard** to a "CAN wires"
  box: the bus is battery and dashboard only.
- The spec puts a **120 ohm terminator in the dashboard** (and one in the MCU, absent here).
- Speed **250 kbit/s**, Intel byte order: confirmed.
- **The "OBD-II port with the motor controller" from report1.pdf does not apply to this car.**
  There is no OBD port and no motor-controller CAN in the diagram. Do not plan on CAN-M.

**What this explains.** On 2026-11-23 nothing acknowledged the battery's messages (repeat storm
in listen-only mode), and today's capture is 92 %. In the dashboard photo, the dashboard's small
CAN plug sits next to its socket, unplugged. If the dashboard is off the bus, the bus has **no
receiver and likely no terminator**. The ISS report found the same symptom: 95 % capture, caused
by a missing 120 ohm terminator, fixed to over 99 % by adding one.

**Self-test (car off, meter on ohms):** measure between CAN-H and CAN-L.

| Reading | Meaning | Action |
|---|---|---|
| about 60 ohm | two terminators, correct | nothing |
| about 120 ohm | one terminator | close the yellow **J1 jumper** on our MCP2515 module (adds 120 ohm) |
| open / very high | none | plug the dashboard back in, and/or close J1 |

## 2. The lights are not on CAN, but every light has a wire at the dashboard

The wiring diagram shows each light and switch as a separate wire into the dashboard connector:

| Dashboard pin | Wire colour code | Signal |
|---|---|---|
| D5 | RB (red-black) | Handbrake |
| D1 | YB | Forward gear |
| D2 | Br | Reverse gear |
| D8 (label hard to read) | W | Brake |
| 18 | L (blue) | High beam |
| 17 | W (white) | Low beam |
| Z3 | O (orange) | Left turn |
| Z4 | BL | Right turn |
| 21 | YB | Fog lights |
| 19 | Br | Side (small) lights |
| T1 | YR | Speed |
| 2 | RO | +12 V |
| GND | | Ground |
| D10 | R | 60 V+ (high voltage, do not touch) |

Colour codes: B black, W white, R red, G green, Y yellow, Br brown, L blue, Gr grey, O orange,
P powder (pink), V purple. Two letters = main colour + stripe.

**Consequence:** "CAN data from the lights" does not exist on this car. The real, better source
is these dashboard wires: each one is 12 V when its light is on. Reading them needs one input
per signal on our board (voltage divider to a free ESP32 pin; the ISS board has a 4-pad
expansion connector J3), or a small multi-channel input module.

## 3. The ISS board, from its own report

| Item | Fact | Impact on us |
|---|---|---|
| Power | Designed to run from the **car's 12 V** on connector **J9** | Powering it from J9 gives the shared ground it is missing today |
| Installation | Under the **driver seat**, next to the MPPT, short wires to the battery CAN connector and the 12 V rail | Best place for our board too |
| CAN | Connector J1 wired to the battery; 250 kbit/s; 95 % until a 120 ohm terminator was added | Matches our 92 % |
| Divider ratios | 12 V inputs: 2.65k / (10k + 2.65k) → **×4.77**; 72 V inputs: 1.2k / (47k + 1.2k) → **×40.2** | Our `config.h` uses 5.70 and 30.0: wrong |
| Current sensors | Two ACS712-**30A** (66 mV/A, centred 1.65 V) on J11, J16; they measure **solar panel and MPPT output current**, not the DC-DC | Our dashboard label "current in/out" is misleading; readings are meaningless without solar wiring |
| Handbrake | J4, digital input through an **NPN stage** with pull-up (logic may be inverted) | Our 6 V analog threshold is a guess; check the logic on the car |
| MPPT voltage | J2, up to 50 V | Not connected now: ignore |
| LEDs | GPIO **25 and 26** | Our `config.h` uses 2 and 4; GPIO 4 is the MCP2515 **interrupt** line on this board: conflict |
| Probes | 3 DS18B20 on J6, J7, J8: motor, MPPT heatsink, DC-DC | We found 2 |
| SIM800L | Needs a 2200 µF capacitor (fitted in their Rev. RECTIFICATION_2) | SMS later |

**Battery charge level.** The ISS team found the battery's own SOC byte drifts. They calibrated
a voltage-based SOC against the car's dashboard: `SOC = (avg cell mV - 2500) / (3387 - 2500)`.
Our 2026-11-23 reading of **12 %** with cells around 3,197 mV is suspicious: their formula gives
about 79 %. These are LiFePO4 cells (3.2 V nominal), whose voltage is flat over most of the
charge range, so neither number is certain. **Check the dashboard's charge display** to know
which is right. The 12 % warning on the station page may be false.

## 4. Battery protocol corrections

| Item | We had | Official spec |
|---|---|---|
| Status flag 0x04 | "discharging" | **"battery depleted" (亏电)** |
| Fault level | 0 none, else fault | 0 none, **1 = severe: stop the vehicle immediately** (codes 1-20) |
| Fault codes | unknown | 01 over-temperature, 02 pack voltage high, 03 pack voltage low, 04 discharge over-current, 05 cell high, 06 cell low. **Level 2, code 27 is not in the document**: still unknown, but level 2 is less severe than level 1 |
| Temperature frame | 4 probes | up to 8 probes per frame (0xFF = absent): our decoding is compatible |
| Charger feedback | not decoded | `0x18FF50E5`, sent by a CAN charger: output V and A, fault bits. Not expected on this car |

## 5. Ground and 12 V on this car (answers the open question)

- Wiring diagram, DC converter outputs: **12V+ = RW (red-white)**, **12V− = B (black)**;
  "Constant electricity" = W (white, always-on 12 V); 60V+ = O (orange), 60V− = B.
- The diagram draws 12V− and 60V− on the same ground line: the car has **one common ground**.
  Still connect to the **12 V side only** (DC-DC 12V− black wire or the dashboard GND).
- The battery's round CAN connector (`Communication CAN.pdf`) has four pins:
  **12VDC, GND, CAN-H, CAN-L**. Its GND is a clean ground right at the CAN tap.

## 6. What changes in our plan

1. Board wiring: CAN-H, CAN-L **and GND** from the battery CAN connector. Board power from the
   car 12 V (DC-DC RW wire through a fuse) on J9, or stay on laptop USB but keep the GND wire.
2. Measure the CAN termination (section 1) and fix it. Expected result: capture over 99 %.
3. Ask nobody, check yourself: does the dashboard show the charge level when its CAN plug is in?
4. Firmware `config.h`: dividers ×4.77 and ×40.2, LEDs 25/26, label current inputs as solar/MPPT,
   handbrake logic checked on the car.
5. Station page and decoder: flag 0x04 = "battery depleted"; fault level 1 = stop vehicle;
   charge-level check uses the voltage-based SOC or is marked "to confirm against the dashboard".
6. Lights: drop "CAN from the lights". Read the dashboard light wires as inputs instead. That is
   the basis of the live car map (wow feature W9): switch a light on, it lights up on screen.
7. Remove CAN-M (motor controller over OBD-II) from the plan for this car.
