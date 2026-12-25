"""The only code that connects to a target. Each request is authorized on its own and connects to the
address that the gate just checked."""
from __future__ import annotations

import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from taoyan.scope.budget import Budget
from taoyan.scope.gate import Gate
from taoyan.scope.models import Decision, IPAddress
from taoyan.scope.site import Site, is_local
from taoyan.tools.exchange import NO_CONNECTION, REDIRECTS, Connector, ExchangeError, exchange

MAX_BODY = 1_000_000
MAX_FILE = 5_000_000        # a script from a development server can be large
MAX_HOPS = 5
TIMEOUT = 10.0
INTERVAL = 1.0


def _unchecked() -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
    context.set_ciphers("DEFAULT:@SECLEVEL=0")
    return context


# Only for machines of the owner's own: apps there sign their own certificates, and practice VMs are old.
_UNCHECKED = _unchecked()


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

    def fetch(self, run_id: str, url: str, budget: Budget, site: Site | None = None,
              files: bool = False) -> Fetched:
        """One GET of a run that maps `site`. A redirect is returned, not followed. With `files` it is a file
        of a page in the browser: it has its own limits, and the owner's own machine is not given a pause."""
        if not (files and site is not None and site.local):
            self._pace(budget)
        decision = self._gate.authorize_request(run_id, url, budget.files if files else budget, site)
        if not decision.allowed or not decision.addresses:
            return Fetched(url, refused=decision)
        budget.last_request = self._clock()
        name, context = decision.hostname, self._ssl_context
        if is_local(name):
            # Asked by the name in the URL: an app can treat localhost and 127.0.0.1 as two sites.
            name, context = urlsplit(url).hostname, _UNCHECKED
        failed = None
        for address in decision.addresses:
            try:
                a = exchange(url, name, address, timeout=self._timeout, max_body=MAX_FILE if files else MAX_BODY,
                             port=decision.port, connector=self._connector, ssl_context=context)
            except ExchangeError as e:
                closed = str(e) == NO_CONNECTION
                if failed is None or not closed:
                    failed = Fetched(url, address=address, error=str(e))
                if not closed:
                    break
            else:
                return Fetched(url, a.status, address, a.headers, a.body, a.truncated, a.certificate)
        return failed

    def follow(self, run_id: str, url: str, budget: Budget, max_hops: int = MAX_HOPS,
               stop_at: Callable[[str], bool] = lambda url: False, site: Site | None = None,
               files: bool = False) -> list[Fetched]:
        """A GET and its redirects, each authorized again. Ends at an answer, a refusal or an error,
        or at a redirect to a URL that `stop_at` holds for, which is then not requested."""
        got = [self.fetch(run_id, url, budget, site, files)]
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
            got.append(self.fetch(run_id, following, budget, site, files))
        return got

    def _pace(self, budget: Budget) -> None:
        """Wait until the last request of this run is long enough ago, also if another client made it."""
        if budget.last_request is not None:
            left = budget.last_request + INTERVAL - self._clock()
            if left > 0:
                self._sleep(left)
