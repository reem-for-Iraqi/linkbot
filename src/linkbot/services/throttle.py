import time
from collections import deque
from collections.abc import Callable, Hashable


class Throttle:
    def __init__(
        self,
        limit: int,
        window: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = limit
        self._window = window
        self._clock = clock
        self._hits: dict[Hashable, deque[float]] = {}

    def allow(self, key: Hashable) -> bool:
        if self._limit <= 0:
            return True
        now = self._clock()
        hits = self._hits.setdefault(key, deque())
        self._expire(hits, now)
        if len(hits) >= self._limit:
            return False
        hits.append(now)
        return True

    def prune(self) -> int:
        now = self._clock()
        idle = []
        for key, hits in self._hits.items():
            self._expire(hits, now)
            if not hits:
                idle.append(key)
        for key in idle:
            del self._hits[key]
        return len(idle)

    def _expire(self, hits: deque[float], now: float) -> None:
        while hits and now - hits[0] >= self._window:
            hits.popleft()
