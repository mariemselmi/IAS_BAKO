"""CAN link window features (ML-A1, ML-A2): 10 s windows sliding every 2 s, per session.

Timing comes from the backend's arrival time (no gateway timestamps until R1), so only
features that survive arrival-time stamping are computed:

- capture rate over all 9 battery messages, against their nominal rates
- capture rate per 100 ms message, per 500 ms message, and for the 5 cell frames pooled
- repeat ratio: frames identical (id and payload) to the frame just before them
- longest silence, in whole seconds (resolution 1 s)
- number of the 9 battery message types present
- build phase at the end of the window

Jitter features are only added when `jitter_features` is on for the gateway (off until R1).
Windows are anchored at the session's first frame and only full windows are produced.
Transport and data source are recorded on every row but are not model inputs.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .frames import CELL_IDS, EXTREMES, PACK, TEMPS, from_epoch, nominal_periods_ms, source_of

FEATURES = ["capture_rate", "rate_pack", "rate_extremes", "rate_temps", "rate_cells", "repeat_ratio",
            "longest_silence_s", "types_present", "phase"]
ID_COLUMNS = ["session_id", "gateway_id", "window_start", "window_end", "t_start", "n_frames", "n_expected",
              "transport", "data_source", "label"]


def _expected(window_s: float, period_ms: int) -> float:
    return window_s * 1000.0 / period_ms


def window_features(frames: pd.DataFrame, window_s: float = 10.0, step_s: float = 2.0,
                    phases: pd.DataFrame | None = None, transport: str = "none", data_source: str = "real",
                    label: str | None = None, jitter: bool = False, start: float | None = None) -> pd.DataFrame:
    """Window features for the frames of one session (one gateway). Windows start at `start`
    (unix seconds; default the first frame) and every `step_s` after it; only full windows."""
    periods = nominal_periods_ms()
    data_source = source_of(frames, data_source)
    if frames.empty:
        return pd.DataFrame(columns=ID_COLUMNS + FEATURES)
    t = frames["t"].to_numpy(dtype=float)
    ids = frames["can_id"].to_numpy(dtype=np.int64)
    data = frames["data"].to_numpy(dtype=object)
    # repeat flag: same id and same payload as the frame just before it
    rep = np.zeros(len(t), dtype=bool)
    rep[1:] = (ids[1:] == ids[:-1]) & (data[1:] == data[:-1])

    n_expected_all = sum(_expected(window_s, p) for p in periods.values())
    exp = {cid: _expected(window_s, periods[cid]) for cid in (PACK, EXTREMES, TEMPS)}
    exp_cells = sum(_expected(window_s, periods[c]) for c in CELL_IDS)
    battery = set(periods)

    ph_t = phases["t"].to_numpy(dtype=float) if phases is not None and len(phases) else np.array([])
    ph_v = phases["phase"].to_numpy() if phases is not None and len(phases) else np.array([])

    rows = []
    start = float(t[0]) if start is None else float(start)
    n_windows = int(math.floor((t[-1] - start - window_s) / step_s + 1e-9)) + 1 if t[-1] - start >= window_s else 0
    session_id = frames["session_id"].iloc[0]
    gateway_id = frames["gateway_id"].iloc[0]
    for k in range(n_windows):
        w0 = start + k * step_s
        w1 = w0 + window_s
        lo, hi = np.searchsorted(t, w0, "left"), np.searchsorted(t, w1, "left")  # [w0, w1)
        wt, wid = t[lo:hi], ids[lo:hi]
        n = hi - lo
        counts = pd.Series(wid).value_counts().to_dict() if n else {}
        n_batt = sum(v for c, v in counts.items() if c in battery)
        edges = np.concatenate(([w0], wt, [w1]))
        silence = float(np.max(np.diff(edges)))
        row = {
            "session_id": session_id, "gateway_id": gateway_id,
            "window_start": from_epoch(w0), "window_end": from_epoch(w1), "t_start": w0,
            "n_frames": int(n), "n_expected": n_expected_all,
            "capture_rate": n_batt / n_expected_all,
            "rate_pack": counts.get(PACK, 0) / exp[PACK],
            "rate_extremes": counts.get(EXTREMES, 0) / exp[EXTREMES],
            "rate_temps": counts.get(TEMPS, 0) / exp[TEMPS],
            "rate_cells": sum(counts.get(c, 0) for c in CELL_IDS) / exp_cells,
            "repeat_ratio": float(rep[lo:hi].sum()) / n if n else 0.0,
            "longest_silence_s": float(math.floor(silence + 1e-9)),
            "types_present": int(sum(1 for c in battery if counts.get(c, 0) > 0)),
            "phase": _phase_at(ph_t, ph_v, w1),
            "transport": transport, "data_source": data_source, "label": label,
        }
        if jitter:
            row["jitter_ms"] = float(np.std(np.diff(wt)) * 1000) if n > 2 else 0.0
        rows.append(row)
    return pd.DataFrame(rows, columns=ID_COLUMNS + FEATURES + (["jitter_ms"] if jitter else []))


def _phase_at(ph_t: np.ndarray, ph_v: np.ndarray, t: float):
    if not len(ph_t):
        return None
    i = np.searchsorted(ph_t, t, "right") - 1
    return int(ph_v[i]) if i >= 0 else None
