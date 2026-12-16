import logging
import time
import uuid
from collections import defaultdict, deque

import redis
from redis.exceptions import RedisError

from app.core.config import settings

logger = logging.getLogger(__name__)

# Atomic sliding-window check + insert via Redis sorted set
_REDIS_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local cutoff = tonumber(ARGV[2])
local max_requests = tonumber(ARGV[3])
local ttl_ms = tonumber(ARGV[4])
local member = ARGV[5]

redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local count = redis.call('ZCARD', key)
if count >= max_requests then
    redis.call('PEXPIRE', key, ttl_ms)
    return 0
end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, ttl_ms)
return 1
"""


class InMemoryRateLimiter:
    """
    Sliding window in-memory rate limiter with bounded key capacity.
    Tracks request timestamps per key (e.g. client IP) and purges expired entries.
    """

    def __init__(self, max_keys: int = 10_000) -> None:
        self._records: dict[str, deque[float]] = defaultdict(deque)
        self._max_keys = max_keys

    def _evict_expired(self, cutoff: float) -> None:
        """Remove expired timestamps and empty keys to prevent unbounded memory growth."""
        stale_keys: list[str] = []
        for k, timestamps in self._records.items():
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()
            if not timestamps:
                stale_keys.append(k)
        for k in stale_keys:
            del self._records[k]

    def is_allowed(self, key: str, max_requests: int, window_seconds: int) -> bool:
        """
        Check if request is permitted under rate limit threshold.
        Returns True if allowed, False if blocked.
        """
        now = time.time()
        cutoff = now - window_seconds

        if key not in self._records and len(self._records) >= self._max_keys:
            self._evict_expired(cutoff)
            if len(self._records) >= self._max_keys:
                oldest_key = next(iter(self._records))
                del self._records[oldest_key]

        timestamps = self._records[key]
        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()

        if len(timestamps) >= max_requests:
            return False

        timestamps.append(now)
        return True

    def reset(self) -> None:
        """Clear all tracking state."""
        self._records.clear()


class RedisRateLimiter:
    """
    Distributed sliding-window rate limiter backed by Redis sorted sets.
    """

    def __init__(
        self,
        redis_client: redis.Redis | None = None,
        key_prefix: str = "ratelimit:",
    ) -> None:
        self._client = redis_client
        self._key_prefix = key_prefix

    def _get_client(self) -> redis.Redis:
        if self._client is None:
            self._client = redis.Redis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
            )
        return self._client

    def is_allowed(self, key: str, max_requests: int, window_seconds: int) -> bool:
        """Atomically enforce sliding-window rate limit in Redis."""
        now_ms = int(time.time() * 1000)
        window_ms = window_seconds * 1000
        cutoff_ms = now_ms - window_ms
        member = f"{now_ms}:{uuid.uuid4().hex}"
        redis_key = f"{self._key_prefix}{key}"

        client = self._get_client()
        allowed = client.eval(
            _REDIS_SLIDING_WINDOW_LUA,
            1,
            redis_key,
            now_ms,
            cutoff_ms,
            max_requests,
            window_ms,
            member,
        )
        return bool(int(allowed))

    def reset(self) -> None:
        """Delete rate-limiter keys matching prefix."""
        client = self._get_client()
        keys = list(client.scan_iter(match=f"{self._key_prefix}*"))
        if keys:
            client.delete(*keys)


class ConfigurableRateLimiter:
    """
    Rate limiter facade routing to Redis when rate_limit_backend == 'redis'
    with fallback to InMemoryRateLimiter for local dev, tests, or Redis hiccups.
    """

    def __init__(self) -> None:
        self._memory = InMemoryRateLimiter()
        self._redis: RedisRateLimiter | None = None

    def _get_redis(self) -> RedisRateLimiter:
        if self._redis is None:
            self._redis = RedisRateLimiter()
        return self._redis

    def is_allowed(self, key: str, max_requests: int, window_seconds: int) -> bool:
        if settings.rate_limit_backend == "redis":
            try:
                return self._get_redis().is_allowed(key, max_requests, window_seconds)
            except RedisError as exc:
                logger.warning("Redis rate limiter unavailable, falling back to memory: %s", exc)
        return self._memory.is_allowed(key, max_requests, window_seconds)

    def reset(self) -> None:
        self._memory.reset()
        if settings.rate_limit_backend == "redis":
            try:
                self._get_redis().reset()
            except RedisError as exc:
                logger.warning("Failed to reset Redis rate limiter keys: %s", exc)


# Singleton instance for authentication endpoints
auth_rate_limiter = ConfigurableRateLimiter()
