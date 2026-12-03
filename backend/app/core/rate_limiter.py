import time
from collections import defaultdict, deque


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
            # If still at capacity, evict the oldest inserted key
            if len(self._records) >= self._max_keys:
                oldest_key = next(iter(self._records))
                del self._records[oldest_key]

        timestamps = self._records[key]

        # Purge timestamps outside the current window
        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()

        if len(timestamps) >= max_requests:
            return False

        timestamps.append(now)
        return True

    def reset(self) -> None:
        """Clear all tracking state."""
        self._records.clear()


# Singleton instance for authentication endpoints
auth_rate_limiter = InMemoryRateLimiter()
