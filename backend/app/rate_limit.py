"""Bounded in-memory sliding-window rate limiter.

The old limiter kept one deque per (client, route group) forever, so a stream
of distinct client addresses could grow memory without limit. This version
drops buckets that have been idle longer than the window and caps the number
of tracked keys, evicting the least recently used one when full.
"""
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Hashable


class SlidingWindowLimiter:
    def __init__(self, window_seconds: float = 60.0, max_keys: int = 10_000,
                 clock: Callable[[], float] = time.monotonic):
        if window_seconds <= 0 or max_keys < 1:
            raise ValueError("window_seconds must be positive and max_keys at least 1")
        self.window = window_seconds
        self.max_keys = max_keys
        self._clock = clock
        self._buckets: OrderedDict[Hashable, deque[float]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._buckets)

    def clear(self) -> None:
        self._buckets.clear()

    def _expire_idle(self, now: float) -> None:
        # Oldest-touched keys sit at the front; stop at the first active one.
        while self._buckets:
            key, bucket = next(iter(self._buckets.items()))
            if bucket and bucket[-1] >= now - self.window:
                break
            del self._buckets[key]

    def allow(self, key: Hashable, limit: int) -> bool:
        """Record one request for ``key``; return False if it is over ``limit``."""
        now = self._clock()
        self._expire_idle(now)
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = deque()
            self._buckets[key] = bucket
            while len(self._buckets) > self.max_keys:
                self._buckets.popitem(last=False)
        else:
            self._buckets.move_to_end(key)
        while bucket and bucket[0] < now - self.window:
            bucket.popleft()
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True
