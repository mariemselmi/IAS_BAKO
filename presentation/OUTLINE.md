# Phase 2 Technical Presentation: Outline

Team Sanfour Ghadhben, IEEE TSYP14 IAS Challenge, BAKO Motors.

- Length: 7 minutes of talk, Q&A separate. Planned run time about 6:20, leaving about 40 s spare.
- Scored as part of Phase 2 (Technical Presentation, 15 pts). The guide's evaluation path for Phase 2 is Methodology, Solution, PoC, Technical Presentation, and the talk must show the progression from AS-IS to TO-BE.
- PoC shown as a short recorded video. ML layer gets about 1 minute.
- Every number below comes from the Phase 2 report (`report/main.tex`, `report/figures/plotdata/values.tex`).

## Slides (22, one idea each)

The deck is `presentation/IASBAKOPRESENTATION.html`. Planned run time about 6:20, leaving about 40 s spare.

| # | Time | Slide | On screen |
|---|---|---|---|
| 1 | 0:00 | Title | "Unrecorded to provable", 3D car assembling, team name |
| 2 | 0:10 | Hook | "Can BAKO prove how this vehicle was built? Today, no." |
| 3 | 0:20 | No link | Events, checks, CAN data each fail to reach the chassis |
| 4 | 0:35 | Cannot | PROVE, MEASURE, COMPARE struck out; about 300 vehicles a year; 1 to 2 h per history (estimate) |
| 5 | 0:50 | AS-IS line | 7 stations, states A, B, C; nothing joined to the chassis |
| 6 | 1:10 | Bottlenecks | B1 to B5 |
| 7 | 1:25 | CAN finding | Only battery and dashboard on CAN |
| 8 | 1:37 | Method | The 8 challenge steps, Phase 1 and Phase 2 |
| 9 | 1:49 | Comparison | 4.50 vs 3.80, 3.75, 3.50; first until cost + ease above 45.5 % |
| 10 | 2:04 | Event log | case = chassis, activity, timestamp, resource, phase; 4 standards |
| 11 | 2:16 | TO-BE | 6 steps, each B tag flies to the step that answers it |
| 12 | 2:36 | Hybrid | People lane from phase 0, CAN lane from P3-BMS-CONNECT |
| 13 | 2:48 | Architecture | Battery, gateway, backend, 4 outputs |
| 14 | 3:03 | Gateway | About 240 TND; listen-only vs acknowledge |
| 15 | 3:18 | PoC video | `demo.mp4`, 70 s, 6 beats |
| 16 | 4:28 | Capture | About 100 % USB, 92.1 % Wi-Fi, 76 % simulator, target 95 % |
| 17 | 4:43 | Results | 3,197 frames, 17/17 operations, 4/4 faults, about 10 s gap; V1 to V5 status |
| 18 | 4:58 | ML chart | 8 % loss, ML alarm after 10 s, team gap rule silent (augmented) |
| 19 | 5:18 | ML gate | 20/20, 10 mV vs 30 mV, 0 promoted (augmented) |
| 20 | 5:38 | Impact | 1 record per chassis (measured), 300 to 600 h a year (estimate), under 6 W |
| 21 | 5:58 | Next | 5 steps toward Phase 3 |
| 22 | 6:10 | Close | "Good but unrecorded to provable", thank you |

## Design choices

- AS-IS to TO-BE is shown twice. Slides 3 and 5 use the same B1 to B5 tags, so each bottleneck is seen being answered.
- Phase 1 material (research, comparison) is compressed to about 1 minute. It was scored in Phase 1, and Phase 2 judges method, solution and PoC.
- The video carries the PoC. Script it to 70 s with captions. If it fails, slide 8 still proves the PoC with numbers.
- The 92.1 % is stated openly with its known cause, which is stronger in Q&A than having the jury find it.
- Augmented results, estimates and pending steps are labelled on the slides, not only in speech.

## To provide

- Photo of the vehicle and photo of the PCB.
- The video recording (a shot list with the `gateway_sim.py --fault-at` commands and the click order can be written).

## Next

- Speaker script per slide, at about 130 words per minute.
