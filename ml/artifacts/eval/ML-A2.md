# Evaluation: ML-A2 change points

Evaluated 2026-11-30T15:38:09+00:00. Sessions {'real': 1, 'augmented': 40}, windows {'real': 59, 'augmented': 2360}, transport {'usb': 2419}.

| | Value | 95 % interval |
| --- | --- | --- |
| CUSUM on capture rate (share of sustained drops to 92% capture detected within 30 s) | 1.0 | [1.0, 1.0] |
| team gap rule (backend, 3 missed periods / 10 s offline) | 0.05 | [0.0, 0.15] |
| Improvement | 0.95 | [0.85, 1.0] |

Detection delay: median 10.4 s, max 13.5 s (20 of 20 detected).
False alarms on the real healthy capture: 0 in 0.0355 h (team rule: 0).
False alarms on augmented healthy sessions: 0 in 0.7101 h (0.0 per hour; team rule 0.0 per hour).
Not promotable: no real session with a logged disturbance (Q13 open): augmented sensitivity only.
All disturbed sessions are augmented: this is a sensitivity result, not a BAKO field result.
