"""Battery features: per-cell snapshot points (ML-B1) and consistency features (ML-B2).

A snapshot is the latest value of every cell, taken when all 5 cell frames of one
2.5 s cycle have arrived. Each cell in each snapshot is one point with:

- dev_mv: deviation from the pack median
- robust_z: 0.6745 * (mv - median) / MAD. Cells are read at 1 mV, so the MAD is floored
  at `mad_floor_mv` (1 mV) to keep z finite when most cells read the same.
- rank: 1 = lowest voltage in the snapshot (ties share the average rank)
- change_mv: change since the previous snapshot (NaN on the first)
- drift_slope_mv_s: least-squares slope of dev_mv over the last `slope_n` snapshots (NaN until 3)

Frames are decoded with the team's decoder (src.can_decoder), imported, never copied.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from src.can_decoder import decode

from .frames import CELL_IDS, PACK, TEMPS, from_epoch, source_of

POINT_COLUMNS = ["session_id", "snapshot", "t", "time", "cell", "mv", "dev_mv", "robust_z", "rank", "change_mv",
                 "drift_slope_mv_s", "transport", "data_source"]


def _cells_of(can_id: int, hexdata: str) -> dict[int, int]:
    out = {}
    for s in decode(can_id, bytes.fromhex(hexdata)):
        if s.name.startswith("cell_") and s.name.endswith("_mv") and s.name[5:-3].isdigit():
            out[int(s.name[5:-3])] = int(s.value)
    return out


def snapshots(frames: pd.DataFrame) -> pd.DataFrame:
    """One row per snapshot: t, time, and one column per cell (cell number -> mV)."""
    latest: dict[int, int] = {}
    seen: set[int] = set()
    rows = []
    cells = frames[frames["can_id"].isin(CELL_IDS)]
    for t, cid, data in zip(cells["t"], cells["can_id"], cells["data"], strict=True):
        latest.update(_cells_of(int(cid), data))
        seen.add(int(cid))
        if len(seen) == len(CELL_IDS):
            rows.append({"t": float(t), "time": from_epoch(float(t)), **dict(sorted(latest.items()))})
            seen = set()
    return pd.DataFrame(rows)


def cell_points(frames: pd.DataFrame, slope_n: int = 8, mad_floor_mv: float = 1.0, transport: str = "none",
                data_source: str = "real") -> pd.DataFrame:
    """Per-cell snapshot points for one session."""
    data_source = source_of(frames, data_source)
    snaps = snapshots(frames)
    if snaps.empty:
        return pd.DataFrame(columns=POINT_COLUMNS)
    cell_cols = [c for c in snaps.columns if isinstance(c, int)]
    mv = snaps[cell_cols].to_numpy(dtype=float)                      # snapshots x cells
    med = np.median(mv, axis=1, keepdims=True)
    mad = np.maximum(np.median(np.abs(mv - med), axis=1, keepdims=True), mad_floor_mv)
    dev = mv - med
    z = 0.6745 * dev / mad
    rank = pd.DataFrame(mv).rank(axis=1, method="average").to_numpy()
    change = np.vstack([np.full((1, mv.shape[1]), np.nan), np.diff(mv, axis=0)])
    t = snaps["t"].to_numpy(dtype=float)
    slope = np.full_like(mv, np.nan)
    for i in range(len(t)):
        j = max(0, i - slope_n + 1)
        if i - j + 1 >= 3:
            tt = t[j:i + 1] - t[j:i + 1].mean()
            slope[i] = (tt @ (dev[j:i + 1] - dev[j:i + 1].mean(axis=0))) / (tt @ tt)
    session_id = frames["session_id"].iloc[0]
    rows = []
    for i in range(len(t)):
        for k, cell in enumerate(cell_cols):
            rows.append((session_id, i, t[i], snaps["time"].iloc[i], cell, mv[i, k], dev[i, k], z[i, k], rank[i, k],
                         change[i, k], slope[i, k], transport, data_source))
    return pd.DataFrame(rows, columns=POINT_COLUMNS)


def consistency_features(frames: pd.DataFrame, start_t: float | None = None, window_s: float = 300.0,
                         transport: str = "none", data_source: str = "real") -> dict:
    """ML-B2 features over the first `window_s` seconds of battery data (from start_t, or the first frame)."""
    if frames.empty:
        return {}
    data_source = source_of(frames, data_source)
    t0 = frames["t"].iloc[0] if start_t is None else start_t
    f = frames[(frames["t"] >= t0) & (frames["t"] < t0 + window_s)]
    snaps = snapshots(f)
    cell_cols = [c for c in snaps.columns if isinstance(c, int)]
    pack = f[f["can_id"] == PACK]
    pack_sig = [{s.name: s.value for s in decode(PACK, bytes.fromhex(d))} for d in pack["data"]]
    temps = f[f["can_id"] == TEMPS]
    temp_spread = [max(v) - min(v) for v in (
        [s.value for s in decode(TEMPS, bytes.fromhex(d))] for d in temps["data"]) if v]

    pack_minus_cells = []
    if len(snaps) and len(pack):
        pt = pack["t"].to_numpy(dtype=float)
        for _, s in snaps.iterrows():
            i = np.searchsorted(pt, s["t"], "right") - 1
            if i >= 0:
                pack_minus_cells.append(pack_sig[i]["pack_v"] - s[cell_cols].sum() / 1000.0)
    flags = 0
    for d in pack["data"]:
        flags |= bytes.fromhex(d)[0]
    fault_levels = [p["fault_level"] for p in pack_sig]
    codes = [p["error_code"] for p in pack_sig if p["error_code"]]
    return {
        "session_id": frames["session_id"].iloc[0],
        "window_start": from_epoch(float(t0)), "window_s": window_s,
        "n_snapshots": int(len(snaps)),
        "cell_count": len(cell_cols),
        "cell_spread_mv": float(np.median(snaps[cell_cols].max(axis=1) - snaps[cell_cols].min(axis=1)))
        if len(snaps) else None,
        "temp_spread_c": float(np.median(temp_spread)) if temp_spread else None,
        "pack_minus_cells_v": float(np.median(pack_minus_cells)) if pack_minus_cells else None,
        "fault_level": int(max(fault_levels)) if fault_levels else None,
        "error_code": int(max(set(codes), key=codes.count)) if codes else 0,
        "status_flags": int(flags),
        "transport": transport, "data_source": data_source,
    }
