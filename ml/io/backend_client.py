"""HTTP client for the team's backend: the only write path is POST /api/events."""

from __future__ import annotations

import httpx


class BackendClient:
    def __init__(self, base_url: str, transport: httpx.BaseTransport | None = None, timeout: float = 5.0):
        self.http = httpx.Client(base_url=base_url, transport=transport, timeout=timeout)

    def get_config(self) -> dict:
        r = self.http.get("/api/config")
        r.raise_for_status()
        return r.json()

    def users(self) -> set[str]:
        return {u["id"] for u in self.get_config().get("users", [])}

    def post_event(self, body: dict) -> httpx.Response:
        return self.http.post("/api/events", json=body)

    def close(self) -> None:
        self.http.close()
