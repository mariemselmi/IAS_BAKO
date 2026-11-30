# Module C on the synthetic fleet (simulated)

Evaluated 2026-11-30T16:15:37+00:00. 400 synthetic builds: 240 train, 80 calibration, 80 test. **Simulated data: no figure here is a BAKO result.**

| Check | Model | Baseline / stated rule |
| --- | --- | --- |
| ML-C1 MAE (hours) | 0.502 | 1.99 (sum of remaining target times) |
| ML-C1 80 % interval coverage | 0.83 | 0.80 target |
| R2: B-Van extra minutes at start | 54.1 | 65.0 |
| ML-C2 AUC | 0.638 | 0.5 (base rate) |
| R3: P2-HARNESS-CONT NOT OK after slow route | 0.248 | 0.3 |
| R3: after normal route | 0.073 | 0.08 |

Not promoted: synthetic fleet only: a sanity check, never promoted and never a BAKO result.
