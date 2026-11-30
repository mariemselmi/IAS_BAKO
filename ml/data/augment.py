"""Physical augmentation of real captures: frame drops, silences, repeat storms and cell drifts.

Every function takes a frames DataFrame (see ml.features.frames) and returns a new one.
Every output row is tagged data_source="augmented" and carries a short `augment`
description, so augmented data can never pass as real. Times `at_s` are seconds from
the session's first frame.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..features.frames import PACK, from_epoch

CELL_FRAME_FIRST = {0x18C828F4: 1, 0x18C928F4: 5, 0x18CA28F4: 9, 0x18CB28F4: 13, 0x18CC28F4: 17}


def _tag(df: pd.DataFrame, what: str) -> pd.DataFrame:
    df = df.reset_index(drop=True)
    df["data_source"] = "augmented"
    prev = df["augment"] if "augment" in df else pd.Series("", index=df.index)
    df["augment"] = [f"{p}; {what}" if p else what for p in prev]
    return df


def _rel(df: pd.DataFrame) -> np.ndarray:
    return df["t"].to_numpy(dtype=float) - float(df["t"].iloc[0])


def drop_frames(df: pd.DataFrame, rate: float, seed: int = 0, at_s: float = 0.0, duration_s: float | None = None,
                can_ids: tuple[int, ...] | None = None) -> pd.DataFrame:
    """Drop round(rate x n) frames, chosen at random, among the n frames inside
    [at_s, at_s + duration_s) (whole session by default). The count is exact, so a 0.08 rate
    gives 92 % capture, not 92 % on average."""
    rel = _rel(df)
    inside = (rel >= at_s) & (rel < (at_s + duration_s if duration_s is not None else np.inf))
    if can_ids is not None:
        inside &= df["can_id"].isin(can_ids).to_numpy()
    candidates = np.flatnonzero(inside)
    chosen = np.random.default_rng(seed).choice(candidates, size=int(round(rate * len(candidates))), replace=False)
    drop = np.zeros(len(df), dtype=bool)
    drop[chosen] = True
    return _tag(df[~drop].copy(), f"drop {rate:.0%} from {at_s:g}s for {duration_s or 'all'}s seed {seed}")


def insert_silence(df: pd.DataFrame, at_s: float, duration_s: float) -> pd.DataFrame:
    """Remove every frame in [at_s, at_s + duration_s): the bus goes quiet."""
    rel = _rel(df)
    keep = ~((rel >= at_s) & (rel < at_s + duration_s))
    return _tag(df[keep].copy(), f"silence {duration_s:g}s at {at_s:g}s")


def repeat_storm(df: pd.DataFrame, at_s: float, duration_s: float, period_ms: float = 5.0,
                 can_id: int = PACK) -> pd.DataFrame:
    """No-acknowledgement pattern: inside the interval the normal traffic stops and one frame
    (the last `can_id` frame before the interval) is repeated every `period_ms`."""
    rel = _rel(df)
    t0 = float(df["t"].iloc[0])
    inside = (rel >= at_s) & (rel < at_s + duration_s)
    before = df[(rel < at_s) & (df["can_id"] == can_id).to_numpy()]
    src = before.iloc[-1] if len(before) else df[df["can_id"] == can_id].iloc[0]
    ts = t0 + at_s + np.arange(0, duration_s * 1000, period_ms) / 1000.0
    storm = pd.DataFrame({"session_id": src["session_id"], "gateway_id": src["gateway_id"],
                          "server_time": [from_epoch(t) for t in ts], "t": ts, "can_id": int(src["can_id"]),
                          "data": src["data"]})
    out = pd.concat([df[~inside], storm], ignore_index=True).sort_values("t", kind="stable")
    return _tag(out, f"repeat storm 0x{can_id:08X} every {period_ms:g}ms for {duration_s:g}s at {at_s:g}s")


def cell_drift(df: pd.DataFrame, cell: int, total_mv: float, at_s: float = 0.0, ramp_s: float = 60.0) -> pd.DataFrame:
    """Shift one cell's voltage by a ramp from 0 at `at_s` to `total_mv` at `at_s + ramp_s`, then hold."""
    frame_id = next(cid for cid, first in CELL_FRAME_FIRST.items() if first <= cell < first + 4)
    slot = cell - CELL_FRAME_FIRST[frame_id]
    out = df.copy()
    rel = _rel(out)
    rows = np.where(out["can_id"].to_numpy() == frame_id)[0]
    data = out["data"].to_numpy(dtype=object).copy()
    for i in rows:
        if rel[i] < at_s:
            continue
        shift = total_mv * min(1.0, (rel[i] - at_s) / ramp_s) if ramp_s > 0 else total_mv
        b = bytearray(bytes.fromhex(data[i]))
        mv = (b[2 * slot] << 8) | b[2 * slot + 1]
        if mv == 0:  # padding slot, not a cell
            raise ValueError(f"cell {cell} is not present in frame 0x{frame_id:08X}")
        new = int(round(mv + shift))
        b[2 * slot], b[2 * slot + 1] = (new >> 8) & 0xFF, new & 0xFF
        data[i] = b.hex().upper()
    out["data"] = data
    return _tag(out, f"cell {cell} drift {total_mv:+g}mV over {ramp_s:g}s from {at_s:g}s")

