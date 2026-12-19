"""Cliente HTTP asíncrono con concurrencia acotada y rate limiting por dominio."""

from __future__ import annotations

import asyncio
import random
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from rentals.core.config import HttpConfig

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-UY,es;q=0.9,en;q=0.8",
}

RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class AsyncHttpClient:
    """Wrapper asíncrono de httpx que evita saturar los sitios objetivo."""

    def __init__(self, config: HttpConfig | None = None, headers: dict[str, str] | None = None) -> None:
        self.config = config or HttpConfig()
        merged_headers = {**DEFAULT_HEADERS, **(headers or {})}
        self._client = httpx.AsyncClient(
            headers=merged_headers,
            timeout=self.config.timeout_seconds,
            follow_redirects=True,
        )
        self._no_proxy_client: httpx.AsyncClient | None = None
        self._headers = merged_headers
        self._semaphores: dict[str, asyncio.Semaphore] = {}
        self._domain_locks: dict[str, asyncio.Lock] = {}
        self._last_request_at: dict[str, float] = {}

    async def __aenter__(self) -> AsyncHttpClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()
        if self._no_proxy_client is not None:
            await self._no_proxy_client.aclose()

    def _get_domain_controls(self, url: str) -> tuple[str, asyncio.Semaphore, asyncio.Lock]:
        domain = urlparse(url).netloc.lower() or "default"
        if domain not in self._semaphores:
            self._semaphores[domain] = asyncio.Semaphore(max(1, self.config.max_concurrency_per_domain))
            self._domain_locks[domain] = asyncio.Lock()
        return domain, self._semaphores[domain], self._domain_locks[domain]

    async def _throttle(self, domain: str, lock: asyncio.Lock) -> None:
        base_delay = max(0.0, self.config.min_delay_seconds)
        jitter = max(0.0, self.config.jitter_seconds)
        if base_delay == 0 and jitter == 0:
            return

        async with lock:
            now = time.monotonic()
            last = self._last_request_at.get(domain, 0.0)
            target_gap = base_delay + (random.uniform(0.0, jitter) if jitter > 0 else 0.0)
            wait_seconds = (last + target_gap) - now
            if wait_seconds > 0:
                await asyncio.sleep(wait_seconds)
            self._last_request_at[domain] = time.monotonic()

    async def _send_once(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        try:
            return await self._client.get(url, params=params, headers=headers)
        except httpx.ProxyError:
            if self._no_proxy_client is None:
                self._no_proxy_client = httpx.AsyncClient(
                    headers=self._headers,
                    timeout=self.config.timeout_seconds,
                    follow_redirects=True,
                    trust_env=False,
                )
            return await self._no_proxy_client.get(url, params=params, headers=headers)

    async def get(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """Ejecuta GET con control de concurrencia, pausa por dominio y reintentos."""
        domain, semaphore, lock = self._get_domain_controls(url)
        max_retries = max(1, self.config.max_retries)
        last_error: Exception | None = None

        async with semaphore:
            for attempt in range(1, max_retries + 1):
                await self._throttle(domain, lock)
                try:
                    response = await self._send_once(url, params=params, headers=headers)
                    if response.status_code in RETRYABLE_STATUS_CODES and attempt < max_retries:
                        retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                        delay = retry_after if retry_after is not None else self.config.retry_backoff_seconds * attempt
                        await asyncio.sleep(delay)
                        continue
                    response.raise_for_status()
                    return response
                except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                    last_error = exc
                    status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                    if status is not None and status not in RETRYABLE_STATUS_CODES:
                        raise
                    if attempt < max_retries:
                        await asyncio.sleep(self.config.retry_backoff_seconds * attempt)

        assert last_error is not None
        raise last_error

    async def get_text(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> str:
        response = await self.get(url, params=params, headers=headers)
        return response.text

    async def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        response = await self.get(url, params=params, headers=headers)
        return response.json()


def _parse_retry_after(header_value: str | None) -> float | None:
    if not header_value:
        return None
    try:
        seconds = float(header_value.strip())
        return max(0.0, seconds)
    except ValueError:
        return None
