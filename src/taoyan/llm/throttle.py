"""Stays below the provider's limits per minute by waiting."""
from __future__ import annotations

from collections import deque
from collections.abc import Callable

_WINDOW = 60.0


class Throttle:
    def __init__(self, requests_per_minute: int, tokens_per_minute: int, sleep: Callable[[float], None],
                 clock: Callable[[], float]) -> None:
        self._requests = requests_per_minute
        self._tokens = tokens_per_minute
        self._sleep = sleep
        self._clock = clock
        self._used: deque[tuple[float, int]] = deque()      # when, and how many tokens

    def wait_for(self, tokens: int) -> None:
        """Wait until a request of about `tokens` fits. One above the limit goes out alone."""
        while True:
            now = self._clock()
            while self._used and self._used[0][0] + _WINDOW <= now:
                self._used.popleft()
            if not self._used or (len(self._used) < self._requests
                                  and sum(n for _, n in self._used) + tokens <= self._tokens):
                return
            self._sleep(self._used[0][0] + _WINDOW - now)

    def record(self, tokens: int) -> None:
        self._used.append((self._clock(), tokens))
