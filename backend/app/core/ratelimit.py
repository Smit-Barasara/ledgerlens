"""Redis-backed fixed-window rate limiter (docs/PRD.md section 13)."""

import time
from functools import lru_cache
from typing import Protocol

import redis.asyncio as aioredis

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.logging import get_logger

logger = get_logger(__name__)


class RateLimiter(Protocol):
    async def check(self, key: str, limit: int, window_seconds: int) -> None: ...


class NoopRateLimiter:
    async def check(self, key: str, limit: int, window_seconds: int) -> None:
        return None


class RedisRateLimiter:
    def __init__(self, redis_url: str) -> None:
        self._client = aioredis.from_url(redis_url, socket_connect_timeout=1, socket_timeout=1)

    async def check(self, key: str, limit: int, window_seconds: int) -> None:
        bucket = int(time.time()) // window_seconds
        redis_key = f"rl:{key}:{bucket}"
        try:
            count = int(await self._client.incr(redis_key))
            if count == 1:
                await self._client.expire(redis_key, window_seconds + 1)
        except Exception:
            # Fail open on transient Redis outage to avoid taking down logins/API.
            logger.warning("ratelimit.redis_unavailable", key=key)
            return

        if count > limit:
            raise AppError(
                ErrorCode.RATE_LIMITED,
                "Too many requests. Please wait and try again.",
                headers={"Retry-After": str(window_seconds)},
            )


@lru_cache(maxsize=1)
def _cached_rate_limiter() -> RateLimiter:
    settings = get_settings()
    if settings.app_env == "test":
        return NoopRateLimiter()
    return RedisRateLimiter(settings.redis_url)


def get_rate_limiter() -> RateLimiter:
    return _cached_rate_limiter()
