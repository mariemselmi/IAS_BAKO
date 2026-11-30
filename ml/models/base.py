"""The two types every module, rule and service part shares (ARCHITECTURE "Core interfaces")."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

import pandas as pd

Source = Literal["real", "augmented", "synthetic"]
Severity = Literal["info", "advisory", "anomaly"]
Transport = Literal["usb", "wifi", "replay", "none"]


@dataclass
class Finding:
    module: str                 # "ML-A1", "ML-A2", "ML-B1", "ML-B2", "ML-C1", "ML-C2", "ML-D"
    kind: str                   # e.g. "ml_can_link_termination", "ml_battery_cell_outlier"
    session_id: int
    chassis_id: str
    window_start: str           # ISO time, from the team's server timestamps
    window_end: str
    score: float                # probability, anomaly score or predicted value
    label: str | None           # class name, cell number, operation code...
    severity: Severity
    decided_by: Literal["rule", "model"] = "model"
    shap_top: list[tuple[str, float, float]] = field(default_factory=list)  # (feature, value, shap)
    model_version: str = ""
    data_source: Source = "real"
    transport: Transport = "none"
    extra: dict = field(default_factory=dict)  # interval bounds, neighbours, change time, bands


class Detector(Protocol):
    module: str
    version: str

    def featurize(self, raw: pd.DataFrame) -> pd.DataFrame: ...
    def fit(self, X: pd.DataFrame, y: pd.Series | None = None) -> None: ...
    def detect(self, X: pd.DataFrame, context: dict) -> list[Finding]: ...
    def explain(self, X: pd.DataFrame, findings: list[Finding]) -> list[Finding]: ...
    def save(self, path: str) -> None: ...
    @classmethod
    def load(cls, path: str) -> Detector: ...
