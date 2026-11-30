"""Labelled link-state sessions for training and evaluation while real recording-grid
sessions do not exist (Q13 open).

Real: every available capture in sessions.json, windowed and labelled per session.
Augmented: new sessions made from a real capture by physical augmentation, one label per session:

- ok:           0 to 1 % random frame loss
- termination:  steady random loss of 5 to 15 % over the whole session
- intermittent: 3 to 6 bursts, each a silence of 2 to 5 s, at random times
- no_ack:       one long repeat storm (the listen-only pattern)
- offline:      one silence of 15 to 25 s

Every augmented row is tagged 'augmented' and keeps the transport of its source capture,
so the confound guard can see that every learned class comes from one transport only.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import ROOT
from ..features.can_windows import window_features
from . import augment
from .label_real import frames_from_capture, load_labels

LABELS = ("ok", "termination", "intermittent", "no_ack", "offline")


def _augmented_session(frames: pd.DataFrame, label: str, rng: np.random.Generator, seed: int) -> pd.DataFrame:
    span = float(frames["t"].iloc[-1] - frames["t"].iloc[0])
    if label == "ok":
        return augment.drop_frames(frames, float(rng.uniform(0, 0.01)), seed=seed)
    if label == "termination":
        return augment.drop_frames(frames, float(rng.uniform(0.05, 0.15)), seed=seed)
    if label == "intermittent":
        out = frames
        for at in np.sort(rng.uniform(5, span - 10, size=int(rng.integers(3, 7)))):
            out = augment.insert_silence(out, float(at), float(rng.uniform(2, 5)))
        return out
    if label == "no_ack":
        return augment.repeat_storm(frames, at_s=float(rng.uniform(5, 20)), duration_s=span - 30, period_ms=5)
    if label == "offline":
        return augment.insert_silence(frames, float(rng.uniform(20, span - 40)), float(rng.uniform(15, 25)))
    raise ValueError(label)


def link_sessions(per_label: int = 6, seed: int = 42, capture_key: str = "iss-capture",
                  window_s: float = 10, step_s: float = 2) -> pd.DataFrame:
    """Windows for the real capture plus `per_label` augmented sessions of each label.

    Windows of the no_ack and offline sessions are labelled by the time they fall in the
    disturbance; others keep their session label.
    """
    e = next(x for x in load_labels() if x["key"] == capture_key)
    base = frames_from_capture(ROOT / e["capture"], session_id=0, gateway_id="esp32-bms-001")
    rng = np.random.default_rng(seed)
    parts = [window_features(base, window_s, step_s, transport=e["transport"], data_source="real",
                             label=e["label"]).assign(session_key=capture_key)]
    sid = 1
    for label in LABELS:
        for _ in range(per_label):
            f = _augmented_session(base.assign(session_id=sid), label, rng, seed=seed + sid)
            w = window_features(f.reset_index(drop=True), window_s, step_s, transport=e["transport"], label=label)
            if label in ("no_ack", "offline"):
                w["label"] = _label_by_rule_time(w, label)
            parts.append(w.assign(session_key=f"aug-{label}-{sid}"))
            sid += 1
    return pd.concat(parts, ignore_index=True)


def _label_by_rule_time(w: pd.DataFrame, label: str) -> pd.Series:
    """For definitional classes the window label follows the definition. Windows untouched by the
    disturbance are 'ok'; windows that only partly overlap it get no label (None) and are left out."""
    if label == "offline":
        hit, touched = w["longest_silence_s"] >= 10, w["longest_silence_s"] >= 1
    else:
        hit = (w["repeat_ratio"] >= 0.5) & (w["rate_cells"] <= 0.25)
        touched = w["repeat_ratio"] > 0
    out = np.where(hit, label, np.where(touched, None, "ok"))
    return pd.Series(out, index=w.index, dtype=object)
