# Evaluation: ML-A1-sensitivity

Evaluated 2026-11-30T15:37:37+00:00. Leave one session out, 31 folds. Test sources: all.

Test data: sessions {'augmented': 30, 'real': 1}, windows {'augmented': 1676, 'real': 59}, transport {'usb': 1735}. Classes present in the test set: ['ok', 'termination', 'intermittent'].

| | Value | 95 % interval |
| --- | --- | --- |
| XGBoost + rules (ML-A1) (macro_f1 over ['ok', 'termination', 'intermittent']) | 0.8144 | [0.7571, 0.8601] |
| rules.link_rule_classifier | 0.7987 | [0.7325, 0.8478] |
| Improvement | 0.0157 | [0.001, 0.0391] |

Bootstrap: 1000 resamples by session.
Beats baseline (interval above 0): yes.
Confounded with transport: {'ok': ['usb'], 'termination': ['usb'], 'intermittent': ['usb']}. This result cannot be promoted.
The test set includes augmented or synthetic windows: this is a sensitivity result, not a BAKO field result.
