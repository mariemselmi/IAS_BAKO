# Evaluation: ML-A1

Evaluated 2026-11-30T16:14:14+00:00. Leave one session out, 1 folds. Test sources: ['real'].

Test data: sessions {'real': 1}, windows {'real': 59}, transport {'usb': 59}. Classes present in the test set: ['ok'].

| | Value | 95 % interval |
| --- | --- | --- |
| XGBoost + rules (ML-A1) (macro_f1 over ['ok', 'termination', 'intermittent']) | 1.0 | [1.0, 1.0] |
| rules.link_rule_classifier | 1.0 | [1.0, 1.0] |
| Improvement | 0.0 | [0.0, 0.0] |

Bootstrap: 1000 resamples by window.
Beats baseline (interval above 0): no, the baseline stays in service.
Confounded with transport: {'ok': ['usb'], 'termination': ['usb'], 'intermittent': ['usb']}. This result cannot be promoted.
