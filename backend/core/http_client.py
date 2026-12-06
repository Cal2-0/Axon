"""
Shared pooled async HTTP client with per-provider rate limiting,
exponential backoff retries, and circuit breaking.
"""
import asyncio
import logging
import random
import time
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger("axon.http")

# Concurrency limits per upstream provider to prevent 429 storms
PROVIDER_CONCURRENCY: Dict[str, int] = {
    "etherscan": 3,
    "coingecko": 2,
    "trongrid": 3,
    "tronscan": 2,
    "blockstream": 4,
    "blockchain_info": 2,
    "helius": 4,
    "solana_rpc": 3,
    "goplus": 4,
    "defillama": 4,
    "groq": 3,
    "openrouter": 3,
    "openchain": 4,
    "github": 2,
    "default": 5,
}

# Minimum spacing (seconds) between requests for strict free-tier APIs
PROVIDER_MIN_INTERVAL: Dict[str, float] = {
    "etherscan": 0.28,
    "coingecko": 0.5,
    "blockchain_info": 0.35,
}


class CircuitBreaker:
    """Simple consecutive-failure circuit breaker per provider."""

    def __init__(self, failure_threshold: int = 5, reset_timeout: float = 45.0):
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        self._failures: Dict[str, int] = {}
        self._opened_at: Dict[str, float] = {}

    def is_open(self, provider: str) -> bool:
        opened = self._opened_at.get(provider)
        if opened is None:
            return False
        if time.monotonic() - opened >= self.reset_timeout:
            # Half-open: allow next call to probe
            self._opened_at.pop(provider, None)
            self._failures[provider] = max(0, self.failure_threshold - 1)
            return False
        return True

    def record_success(self, provider: str) -> None:
        self._failures.pop(provider, None)
        self._opened_at.pop(provider, None)

    def record_failure(self, provider: str) -> None:
        count = self._failures.get(provider, 0) + 1
        self._failures[provider] = count
        if count >= self.failure_threshold:
            self._opened_at[provider] = time.monotonic()
            logger.warning("Circuit breaker OPEN for provider=%s after %d failures", provider, count)


class HttpClientManager:
    """Lifecycle-managed pooled AsyncClient with rate limiting and retries."""

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._semaphores: Dict[str, asyncio.Semaphore] = {}
        self._last_call: Dict[str, float] = {}
        self._rate_locks: Dict[str, asyncio.Lock] = {}
        self._breaker = CircuitBreaker()

    def _sync_loop(self) -> None:
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None
        if self._loop is not None and current_loop is not None and self._loop is not current_loop:
            self._client = None
            self._semaphores.clear()
            self._rate_locks.clear()
        if current_loop is not None:
            self._loop = current_loop

    def _get_client(self) -> httpx.AsyncClient:
        self._sync_loop()
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0),
                limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
                follow_redirects=True,
                headers={"User-Agent": "AXON-Forensic-Engine/3.0"},
            )
        return self._client

    async def get_client(self) -> httpx.AsyncClient:
        return self._get_client()

    def _get_semaphore(self, provider: str) -> asyncio.Semaphore:
        if provider not in self._semaphores:
            limit = PROVIDER_CONCURRENCY.get(provider, PROVIDER_CONCURRENCY["default"])
            self._semaphores[provider] = asyncio.Semaphore(limit)
        return self._semaphores[provider]

    def _get_rate_lock(self, provider: str) -> asyncio.Lock:
        if provider not in self._rate_locks:
            self._rate_locks[provider] = asyncio.Lock()
        return self._rate_locks[provider]

    async def _throttle(self, provider: str) -> None:
        min_interval = PROVIDER_MIN_INTERVAL.get(provider, 0.0)
        if min_interval <= 0:
            return
        async with self._get_rate_lock(provider):
            now = time.monotonic()
            last = self._last_call.get(provider, 0.0)
            wait = min_interval - (now - last)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_call[provider] = time.monotonic()

    async def request(
        self,
        method: str,
        url: str,
        *,
        provider: str = "default",
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, Any]] = None,
        json_body: Any = None,
        timeout: Optional[float] = None,
        retries: int = 2,
    ) -> Optional[httpx.Response]:
        """Execute an HTTP request with pooling, rate limiting, retries, and circuit breaker."""
        if self._breaker.is_open(provider):
            logger.debug("Skipping %s request; circuit open for %s", method, provider)
            return None

        sem = self._get_semaphore(provider)
        client = self._get_client()

        for attempt in range(retries + 1):
            try:
                async with sem:
                    await self._throttle(provider)
                    resp = await client.request(
                        method,
                        url,
                        headers=headers,
                        params=params,
                        json=json_body,
                        timeout=timeout or 15.0,
                    )

                if resp.status_code == 429 or resp.status_code >= 500:
                    if attempt < retries:
                        delay = (0.6 * (2 ** attempt)) + random.uniform(0.05, 0.35)
                        logger.debug(
                            "Provider %s returned %s (attempt %d/%d); retrying in %.2fs",
                            provider, resp.status_code, attempt + 1, retries + 1, delay,
                        )
                        await asyncio.sleep(delay)
                        continue
                    self._breaker.record_failure(provider)
                    return resp

                self._breaker.record_success(provider)
                return resp

            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt < retries:
                    delay = (0.5 * (2 ** attempt)) + random.uniform(0.05, 0.25)
                    logger.debug(
                        "Provider %s transport error %s (attempt %d/%d); retrying in %.2fs",
                        provider, type(exc).__name__, attempt + 1, retries + 1, delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                self._breaker.record_failure(provider)
                logger.warning("Provider %s failed after %d attempts: %s", provider, retries + 1, exc)
                return None

        return None

    async def get_json(
        self,
        url: str,
        *,
        provider: str = "default",
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
        retries: int = 2,
    ) -> Optional[Any]:
        resp = await self.request(
            "GET",
            url,
            provider=provider,
            headers=headers,
            params=params,
            timeout=timeout,
            retries=retries,
        )
        if resp is None or resp.status_code >= 400:
            return None
        try:
            return resp.json()
        except ValueError:
            return None

    async def post_json(
        self,
        url: str,
        *,
        provider: str = "default",
        headers: Optional[Dict[str, str]] = None,
        json_body: Any = None,
        timeout: Optional[float] = None,
        retries: int = 2,
    ) -> Optional[httpx.Response]:
        return await self.request(
            "POST",
            url,
            provider=provider,
            headers=headers,
            json_body=json_body,
            timeout=timeout,
            retries=retries,
        )

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            try:
                if self._loop is not None and self._loop.is_closed():
                    self._client = None
                    return
                await self._client.aclose()
            except RuntimeError:
                pass
            finally:
                self._client = None


http_manager = HttpClientManager()
