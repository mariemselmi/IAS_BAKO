# Evaluation: ML-B1 cell outliers (sensitivity)

Evaluated 2026-11-30T15:42:30+00:00. Real: 51 snapshots, 969 cell points (1 session). Augmented drift cases: 98.

Operating point: z threshold 3.0, forest cut 0.7004. False positives on untouched real points: forest 0.93%, z 0.10% (z > 3 alone: 0.10%).

| Drift (mV) | Cases | Forest detected | z detected | Forest median delay (s) | z median delay (s) |
| --- | --- | --- | --- | --- | --- |
| 5 | 14 | 50% | 86% | 4.8 | 47.3 |
| 10 | 14 | 57% | 100% | 6.1 | 27.3 |
| 15 | 14 | 57% | 100% | 6.1 | 19.8 |
| 20 | 14 | 64% | 100% | 7.3 | 14.8 |
| 30 | 14 | 93% | 100% | 7.3 | 9.8 |
| 40 | 14 | 100% | 100% | 7.3 | 9.8 |
| 50 | 14 | 100% | 100% | 7.3 | 7.3 |

Smallest drift detected: forest 30 mV, z-score 10 mV.

Sensitivity on one capture at rest (ISS bus, charging), drifts injected: not field performance. Calibration and false-positive rate use the same real capture (in-sample).
