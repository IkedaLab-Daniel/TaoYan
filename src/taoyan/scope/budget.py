"""What one run may use. Shared by every caller, with or without AI."""
from __future__ import annotations

import time
from collections.abc import Callable

MAX_CHECKS = 12
MAX_REQUESTS = 20
MAX_SECONDS = 300


class Budget:
    def __init__(self, clock: Callable[[], float] = time.monotonic, max_checks: int = MAX_CHECKS,
                 max_requests: int = MAX_REQUESTS, seconds: float = MAX_SECONDS) -> None:
        self._clock = clock
        self._ends = clock() + seconds
        self._limits = max_checks, max_requests, seconds
        self._checks = max_checks
        self._requests = max_requests

    def _in_time(self) -> bool:
        return self._clock() < self._ends

    def has_check(self) -> bool:
        return self._checks > 0 and self._in_time()

    def has_request(self) -> bool:
        return self._requests > 0 and self._in_time()

    def reached(self) -> str | None:
        """The limit this run has reached, if any, in words."""
        checks, requests, seconds = self._limits
        if not self._in_time():
            return f"the limit of {seconds / 60:.0f} minutes"
        if self._checks <= 0:
            return f"the limit of {checks} checks"
        return f"the limit of {requests} requests to the site" if self._requests <= 0 else None

    def take_check(self) -> None:
        self._checks -= 1

    def take_request(self) -> None:
        self._requests -= 1
