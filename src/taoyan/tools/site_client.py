"""The only code that connects to a target. Each request is authorized on its own and connects to the
address that the gate just checked."""
from __future__ import annotations

import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin

from taoyan.scope.budget import Budget
from taoyan.scope.gate import Gate
from taoyan.scope.models import Decision, IPAddress
from taoyan.tools.exchange import REDIRECTS, Connector, ExchangeError, exchange

MAX_BODY = 1_000_000
MAX_HOPS = 5
TIMEOUT = 10.0
INTERVAL = 1.0


@dataclass(frozen=True)
class Fetched:
    """One request: an answer (`status`), a refusal by the scope check, or an `error`."""
    url: str
    status: int | None = None
    address: IPAddress | None = None
    headers: list[tuple[str, str]] = field(default_factory=list)    # names in lower case
    body: bytes = b""
    truncated: bool = False
    certificate: dict | None = None
    refused: Decision | None = None
    error: str | None = None

    def header(self, name: str) -> str | None:
        return next((v for k, v in self.headers if k == name), None)


class SiteClient:
    """The arguments after `gate` are for tests: no setting or command reaches them."""

    def __init__(self, gate: Gate, connector: Connector | None = None, ssl_context: ssl.SSLContext | None = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 timeout: float = TIMEOUT) -> None:
        self._gate = gate
        self._connector = connector
        self._ssl_context = ssl_context
        self._sleep = sleep
        self._clock = clock
        self._timeout = timeout
        self._last: float | None = None

    def fetch(self, run_id: str, url: str, budget: Budget) -> Fetched:
        """One GET. A redirect is returned, not followed."""
        self._pace()
        decision = self._gate.authorize_request(run_id, url, budget)
        if not decision.allowed or decision.address is None:
            return Fetched(url, refused=decision)
        self._last = self._clock()
        try:
            a = exchange(url, decision.hostname, decision.address, timeout=self._timeout, max_body=MAX_BODY,
                         connector=self._connector, ssl_context=self._ssl_context)
        except ExchangeError as e:
            return Fetched(url, address=decision.address, error=str(e))
        return Fetched(url, a.status, decision.address, a.headers, a.body, a.truncated, a.certificate)

    def follow(self, run_id: str, url: str, budget: Budget, max_hops: int = MAX_HOPS,
               stop_at: Callable[[str], bool] = lambda url: False) -> list[Fetched]:
        """A GET and its redirects, each authorized again. Ends at an answer, a refusal or an error,
        or at a redirect to a URL that `stop_at` holds for, which is then not requested."""
        got = [self.fetch(run_id, url, budget)]
        while len(got) <= max_hops and got[-1].status in REDIRECTS:
            location = got[-1].header("location")
            if not location:
                break
            try:
                following = urljoin(got[-1].url, location)
            except ValueError:
                following = location        # not a URL: the gate refuses and records it
            if stop_at(following):
                break
            got.append(self.fetch(run_id, following, budget))
        return got

    def _pace(self) -> None:
        if self._last is not None:
            left = self._last + INTERVAL - self._clock()
            if left > 0:
                self._sleep(left)
