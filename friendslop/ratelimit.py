"""A small in-memory token-bucket rate limiter.

Each key (a session token's hash, or a client address for logins) has a bucket
of `burst` requests that refills at `per_second`. A request takes one; when the
bucket is empty the request is refused and the caller learns how long to wait.
In memory is enough while one server process owns the game.
"""

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

MAX_KEYS = 10_000  # forget idle, full buckets beyond this many keys


@dataclass
class _Bucket:
    tokens: float
    updated: float


class RateLimiter:
    def __init__(self, burst: int, per_second: float, clock: Callable[[], float] = time.monotonic):
        self.burst = burst
        self.per_second = per_second
        self.clock = clock
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    def take(self, key) -> float:
        """Take one request for key. Returns 0 if allowed, else the seconds to wait."""
        now = self.clock()
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None and len(self._buckets) >= MAX_KEYS:
                self._prune(now)
            if bucket is None:
                bucket = self._buckets[key] = _Bucket(tokens=self.burst, updated=now)
            bucket.tokens = min(self.burst, bucket.tokens + (now - bucket.updated) * self.per_second)
            bucket.updated = now
            if bucket.tokens >= 1:
                bucket.tokens -= 1
                return 0.0
            return (1 - bucket.tokens) / self.per_second

    def _prune(self, now):
        """Drop buckets that have refilled completely: they behave exactly like new ones."""
        full_after = self.burst / self.per_second
        for key in [k for k, b in self._buckets.items() if now - b.updated >= full_after]:
            del self._buckets[key]

    @staticmethod
    def retry_after(wait: float) -> int:
        """Seconds for a Retry-After header (whole seconds, at least 1)."""
        return max(1, math.ceil(wait))
