"""Loads ml/config.json. Paths in the file are relative to the repository root.

API keys never live in the file: `llm.api_key_env` names an environment variable.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ML_DIR = Path(__file__).resolve().parent
ROOT = ML_DIR.parent
DEFAULT_PATH = ML_DIR / "config.json"

LLM_PROVIDERS = ("none", "ollama", "external")
LANGUAGES = ("en", "fr")


@dataclass
class Config:
    data: dict[str, Any]
    path: Path = field(default=DEFAULT_PATH)

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def resolve(self, key: str) -> Path:
        """A path setting as an absolute path (relative ones are taken from the repo root)."""
        p = Path(self.data[key])
        return p if p.is_absolute() else ROOT / p

    @property
    def publish(self) -> bool:
        return bool(self.data.get("publish", False))

    def threshold(self, module: str, name: str, default: Any = None) -> Any:
        return self.data.get("thresholds", {}).get(module, {}).get(name, default)

    def jitter_enabled(self, gateway_id: str) -> bool:
        return bool(self.data.get("jitter_features", {}).get(gateway_id, False))

    def llm_api_key(self) -> str | None:
        env = self.data.get("llm", {}).get("api_key_env") or ""
        return os.environ.get(env) if env else None


def load(path: str | Path | None = None, **overrides: Any) -> Config:
    """Read the config file, apply overrides (for example team_db from the command line) and check it."""
    p = Path(path) if path else DEFAULT_PATH
    data = json.loads(p.read_text(encoding="utf-8"))
    data.update({k: v for k, v in overrides.items() if v is not None})
    _check(data)
    return Config(data, p)


def _check(d: dict) -> None:
    if d.get("llm", {}).get("provider", "none") not in LLM_PROVIDERS:
        raise ValueError(f"llm.provider must be one of {LLM_PROVIDERS}")
    if d.get("language", "en") not in LANGUAGES:
        raise ValueError(f"language must be one of {LANGUAGES}")
    for k in ("poll_interval_s", "window_s", "step_s"):
        if not d.get(k) or d[k] <= 0:
            raise ValueError(f"{k} must be positive")
    if d["step_s"] > d["window_s"]:
        raise ValueError("step_s must not be larger than window_s")
    if "api_key" in json.dumps(d.get("llm", {})).replace("api_key_env", ""):
        raise ValueError("API keys go in environment variables, not in ml/config.json")
