# Phase 2 Presentation: Speaker Script

About 130 words a minute. Times are slide starts; the total is about 6:20, leaving about 40 s spare.
Advance with the right arrow. Wait for the animation where the script says so.
Every number comes from the Phase 2 report. Say "estimate" and "augmented" out loud where marked.

---

**1. Title (0:00, 10 s)**
> Good morning. We are Team Sanfour Ghadhben. Our project is a hybrid digital build record for BAKO Motors.

**2. Hook (0:10, 10 s)**
> Here is the question: can BAKO prove how this vehicle was built? *(wait for the red line)* Today, no.

**3. No link (0:20, 15 s)**
> The evidence exists, but in three places. Production events live in operators' memory. Checks are on paper. Battery data sits in CAN log files. None of it is joined to the chassis.

**4. Cannot (0:35, 15 s)**
> So BAKO cannot prove each vehicle matches its approved type, cannot measure rework or time, and cannot compare one build with the next. That matters at about 300 vehicles a year. Rebuilding one vehicle's history takes an estimated one to two hours.

**5. AS-IS line (0:50, 20 s)**
> We mapped the line on site. A vehicle goes through seven phases and three states: a bare chassis, then rolling and wired, then powered up, when the battery starts talking on CAN. At every station, what is kept is a paper note or a memory.

**6. Bottlenecks (1:10, 15 s)**
> That gives five bottlenecks: the history lives in memory, the first phases leave no evidence, CAN data is not linked to a chassis, rework is fixed and forgotten, and there is no time data.

**7. CAN finding (1:25, 12 s)**
> Work on the car taught us more. Only the battery and the dashboard are on the CAN bus. There was no electrical documentation, so we decoded the battery messages from our own captures.

**8. Method (1:37, 12 s)**
> We followed the challenge method end to end. Phase 1 chose the solution. Phase 2, today, builds it and proves it.

**9. Comparison (1:49, 15 s)**
> We scored four approaches on seven weighted criteria. The hybrid record scores 4.50, ahead of a commercial MES at 3.80. *(wait for the slider)* It stays first unless cost and ease of implementation weigh more than 45.5 percent.

**10. Event log (2:04, 12 s)**
> Our design rule comes from process mining: the build record is an event log, and the case is the chassis. Tracking follows IEC 62264, indicators ISO 22400-2, and the export IEEE 1849.

**11. TO-BE (2:16, 20 s)**
> The assembly work does not change. Each step now leaves a record. Opening a session answers B1. Confirming each operation answers B2 and B5. Fault, fix and re-check answers B4. Connecting the battery and the test station answer B3. Completion produces the PDF build record.

**12. Hybrid (2:36, 12 s)**
> This is why we call it CAN-centred, not CAN-only. People record from a phone from the first phase. Once the battery is connected, the car records itself.

**13. Architecture (2:48, 15 s)**
> The gateway reads the CAN bus and sends it over Wi-Fi to the backend. The backend timestamps every line, binds it to the chassis, flags gaps, raises alerts, computes 11 indicators, and serves the line app, the dashboard and the test station.

**14. Gateway (3:03, 15 s)**
> The gateway is a PCB we designed and built, for about 240 dinars. The car changed one decision. In listen-only mode, the battery repeated one frame without end. So the gateway acknowledges frames, but never sends a message of its own.

**15. PoC video (3:18, 70 s)**
> Here is one full build, with the simulator replaying our real capture.
> *(beat 1)* The manager opens a session and scans the chassis.
> *(beat 2)* Operators confirm each operation. This one is not OK: it is fixed and checked again, and all of it is recorded.
> *(beat 3)* We inject four faults: a battery fault, a silent battery, a motor at 88 degrees, and the DC-DC at 10.4 volts. Each one raises a critical alert.
> *(beat 4)* We stop the gateway. About 10 seconds later, the gap is flagged.
> *(beat 5)* The test station runs 14 checks on the battery and its link in 10 seconds.
> *(beat 6)* At completion, the backend produces the PDF build record and the XES log. It is marked incomplete, because the gateway stopped.

**16. Capture (4:28, 15 s)**
> On the real car, over USB, we captured about 100 percent of frames. Over Wi-Fi, 92.1 percent, below our 95 percent target. We know why: the bus terminator sits in the dashboard, and its CAN plug was found unplugged. The 76 percent is the simulator run where we stopped the gateway.

**17. Results (4:43, 15 s)**
> 3,197 frames decoded with no unknown identifier. 17 of 17 operations confirmed on the car. Four of four injected faults alerted. Steps V1 to V3 are done or partial; the sensor cross-check and multi-vehicle tests are next.

**18. ML chart (4:58, 20 s)**
> On top of the record, we added a machine learning layer. This is augmented data: our real capture with 8 percent of frames removed. *(wait for the alarm)* A change-point detector raises an alarm 10 seconds later. The team's gap rule stays silent, because no single message goes missing for long enough.

**19. ML gate (5:18, 20 s)**
> On augmented sessions, it caught 20 of 20 losses, with a median of 10.4 seconds. For cell drift, a simple z-score rule found 10 millivolts, the Isolation Forest only 30, so the rule ships. Our rule is strict: a model replaces a rule only if it beats it on real faults. None is promoted yet.

**20. Impact (5:38, 20 s)**
> The impact. Technical, measured: one record per chassis, joined to its CAN evidence. Economic, estimated: up to 300 to 600 hours a year of history rebuilding saved, with a gateway at about 240 dinars and no licence fees. Environmental: paperless records, and a gateway under 6 watts.

**21. Next (5:58, 12 s)**
> For Phase 3: fit the terminator to reach above 99 percent capture, buffer data on the gateway, cross-check every sensor, record real faults for the ML, and pilot on one chassis, then several.

**22. Close (6:10, 8 s)**
> BAKO's quality is good, but unrecorded. We make it provable. Thank you.

---

## Q&A crib (likely questions)

- **Why not listen-only?** With only the battery and dashboard on the bus, frames were not acknowledged; the battery repeated one frame and the cell and temperature messages never came.
- **Why 92.1 % over Wi-Fi?** The terminator is in the dashboard and its CAN plug was found unplugged; the ISS project went from 95 % to over 99 % with a 120 Ω terminator.
- **Is the ML result real?** No. The detection numbers are on augmented copies of the real capture. They show sensitivity, not field performance. No model is promoted until a supervised session with real faults exists.
- **Privacy?** The user is recorded for traceability only. Indicators are by station and phase, never by person.
- **What happens with no network?** The gateway does not buffer yet; that is on the Phase 3 list.
- **Fault code 27?** Seen on the car at level 2, not in the battery documentation; still unknown.
