"""HTTP ingestion transport with timeouts, exponential backoff + jitter, and retry semantics."""

from __future__ import annotations

import asyncio
import random
from typing import Any

import httpx


class IngestionTransport:
    def __init__(self, base_url: str, timeout_seconds: float = 10.0, max_retries: int = 3) -> None:
        self.base_url = base_url.rstrip("/")
        self.max_retries = max_retries
        self._client = httpx.AsyncClient(base_url=self.base_url, timeout=timeout_seconds)

    async def close(self) -> None:
        await self._client.aclose()

    def _backoff(self, attempt: int) -> float:
        return min(0.5 * (2 ** attempt), 8.0) * random.uniform(0.8, 1.2)

    async def send_single(
        self, api_key: str, event: dict[str, Any]
    ) -> tuple[str, dict[str, Any] | None]:
        """Send one event.

        Returns outcome tuple: (status, body) where status is one of:
        - 'accepted' | 'duplicate' (safe to remove from buffer)
        - 'permanent_error' (4xx validation/conflict — do NOT retry indefinitely)
        - 'retryable_error' (network/5xx/429 — keep in buffer and retry later)
        """
        headers = {"X-Device-Key": api_key, "Content-Type": "application/json"}
        for attempt in range(self.max_retries):
            try:
                resp = await self._client.post("/api/v1/events", json=event, headers=headers)
                if resp.status_code in (200, 202):
                    data = resp.json()
                    return data.get("status", "accepted"), data
                if resp.status_code in (429, 502, 503, 504) or resp.status_code >= 500:
                    if attempt < self.max_retries - 1:
                        await asyncio.sleep(self._backoff(attempt))
                        continue
                    return "retryable_error", {"status_code": resp.status_code, "detail": resp.text[:300]}
                # 400 / 401 / 403 / 409 / 413 / 422 are permanent errors
                return "permanent_error", {"status_code": resp.status_code, "detail": resp.text[:300]}
            except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError) as exc:
                if attempt < self.max_retries - 1:
                    await asyncio.sleep(self._backoff(attempt))
                    continue
                return "retryable_error", {"error": str(exc)}
        return "retryable_error", {"error": "max_retries_exceeded"}

    async def send_batch(
        self, api_key: str, events: list[dict[str, Any]]
    ) -> tuple[str, dict[str, Any] | None]:
        """Send a batch of events to POST /api/v1/events/batch."""
        headers = {"X-Device-Key": api_key, "Content-Type": "application/json"}
        for attempt in range(self.max_retries):
            try:
                resp = await self._client.post(
                    "/api/v1/events/batch", json={"events": events}, headers=headers
                )
                if resp.status_code == 200:
                    return "ok", resp.json()
                if resp.status_code in (429, 502, 503, 504) or resp.status_code >= 500:
                    if attempt < self.max_retries - 1:
                        await asyncio.sleep(self._backoff(attempt))
                        continue
                    return "retryable_error", {"status_code": resp.status_code, "detail": resp.text[:300]}
                return "permanent_error", {"status_code": resp.status_code, "detail": resp.text[:300]}
            except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError) as exc:
                if attempt < self.max_retries - 1:
                    await asyncio.sleep(self._backoff(attempt))
                    continue
                return "retryable_error", {"error": str(exc)}
        return "retryable_error", {"error": "max_retries_exceeded"}
