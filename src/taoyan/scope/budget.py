"""What one run may use. Shared by every caller, with or without AI."""
from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

MAX_CHECKS = 12
MAX_REQUESTS = 20
MAX_FILES = 40          # scripts and data of the pages that are opened in a browser
MAX_SECONDS = 300


class Files:
    """The requests for page files. They have a count of their own, and the time limit of the run."""

    def __init__(self, in_time: Callable[[], bool], count: int) -> None:
        self._in_time = in_time
        self._left = count

    def has_request(self) -> bool:
        return self._left > 0 and self._in_time()

    def take_request(self) -> None:
        self._left -= 1


class Budget:
    def __init__(self, clock: Callable[[], float] = time.monotonic, max_checks: int = MAX_CHECKS,
                 max_requests: int = MAX_REQUESTS, seconds: float = MAX_SECONDS, max_files: int = MAX_FILES) -> None:
        self._clock = clock
        self._used = 0.0
        self._since: float | None = None        # when the check that is running began
        self._limits = max_checks, max_requests, seconds
        self._checks = max_checks
        self._requests = max_requests
        self.files = Files(self._in_time, max_files)
        self.last_request: float | None = None      # when it began, for the pause before the next one

    def _in_time(self) -> bool:
        running = 0.0 if self._since is None else self._clock() - self._since
        return self._used + running < self._limits[2]

    @contextmanager
    def running(self) -> Iterator[None]:
        """Around each check: only this time counts, not the time a model or a person thinks."""
        self._since = self._clock()
        try:
            yield
        finally:
            self._used += self._clock() - self._since
            self._since = None

    def has_check(self) -> bool:
        return self._checks > 0 and self._in_time()

    def has_request(self) -> bool:
        return self._requests > 0 and self._in_time()

    def left(self) -> tuple[int, int]:
        """How many checks and requests are left. None of them if the time is used up."""
        return (self._checks, self._requests) if self._in_time() else (0, 0)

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
