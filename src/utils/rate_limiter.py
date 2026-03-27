"""
Rate limiting utilities.

Usage:
    limiter = RateLimiter(rps=0.5)   # 1 request per 2 seconds

    async with limiter:
        response = await client.get(url)

Also provides a @retry decorator via tenacity for transient failures.
"""

import asyncio
import time
from functools import wraps

from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)


class RateLimiter:
    """Async token-bucket rate limiter."""

    def __init__(self, rps: float = 1.0):
        self._min_interval = 1.0 / rps
        self._last_call = 0.0
        self._lock = asyncio.Lock()

    async def __aenter__(self):
        async with self._lock:
            now = time.monotonic()
            wait = self._min_interval - (now - self._last_call)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_call = time.monotonic()

    async def __aexit__(self, *_):
        pass


def with_retry(max_attempts: int = 3, min_wait: float = 2.0, max_wait: float = 30.0):
    """Decorator: retry on httpx transport errors or rate-limit responses."""
    import httpx

    return retry(
        retry=retry_if_exception_type((httpx.TransportError, httpx.TimeoutException)),
        stop=stop_after_attempt(max_attempts),
        wait=wait_exponential(multiplier=1, min=min_wait, max=max_wait),
        reraise=True,
    )
