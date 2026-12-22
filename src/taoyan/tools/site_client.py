"""The only code that connects to a target.

Each request is authorized on its own and connects to the address the gate just checked, while the
certificate is still verified against the hostname. Each one opens a new connection: a kept-open one
is shared by address, so a second hostname would skip its certificate check.
"""
from __future__ import annotations

import asyncio
import ssl
import time
import zlib
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

import httpx

from taoyan.scope.budget import Budget
from taoyan.scope.gate import Gate
from taoyan.scope.models import Decision, IPAddress

USER_AGENT = "TaoYan/0.1"
MAX_BODY = 1_000_000
MAX_HOPS = 5
TIMEOUT = 10.0
INTERVAL = 1.0
REDIRECTS = frozenset({301, 302, 303, 307, 308})

Connector = Callable[[IPAddress, int], tuple[str, int]]
_CERTIFICATE_PROBLEMS = {10: "it has expired", 9: "it is not valid yet", 62: "it is for another name"}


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


def _direct(address: IPAddress, port: int) -> tuple[str, int]:
    return str(address), port


class SiteClient:
    """The arguments after `gate` are for tests: no setting or command reaches them."""

    def __init__(self, gate: Gate, connector: Connector | None = None, ssl_context: ssl.SSLContext | None = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 timeout: float = TIMEOUT) -> None:
        self._gate = gate
        self._connector = connector or _direct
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
            return asyncio.run(self._get(url, decision.hostname, decision.address))
        except Exception as e:
            return Fetched(url, address=decision.address, error=_problem(e))

    def follow(self, run_id: str, url: str, budget: Budget, max_hops: int = MAX_HOPS,
               known: Collection[str] = ()) -> list[Fetched]:
        """A GET and its redirects, each authorized again. Ends at an answer, a refusal or an error,
        or at a redirect to a URL in `known`, which the caller already has."""
        got = [self.fetch(run_id, url, budget)]
        while len(got) <= max_hops and got[-1].status in REDIRECTS:
            location = got[-1].header("location")
            if not location:
                break
            try:
                following = urljoin(got[-1].url, location)
            except ValueError:
                following = location        # not a URL: the gate refuses and records it
            if following in known:
                break
            got.append(self.fetch(run_id, following, budget))
        return got

    def _pace(self) -> None:
        if self._last is not None:
            left = self._last + INTERVAL - self._clock()
            if left > 0:
                self._sleep(left)

    async def _get(self, url: str, hostname: str, address: IPAddress) -> Fetched:
        scheme = urlsplit(url).scheme
        host, port = self._connector(address, 443 if scheme == "https" else 80)
        verify = True if self._ssl_context is None else self._ssl_context
        # One limit for the whole exchange, not for each chunk.
        async with asyncio.timeout(self._timeout):
            # The transport alone: httpx's client would also interpret redirects and cookies.
            async with httpx.AsyncHTTPTransport(verify=verify, trust_env=False) as transport:
                request = httpx.Request(
                    "GET", httpx.URL(url).copy_with(host=host, port=port, fragment=None),
                    headers={"Host": hostname, "User-Agent": USER_AGENT, "Accept": "*/*",
                             "Accept-Encoding": "identity"},
                    extensions={"sni_hostname": hostname})
                response = await transport.handle_async_request(request)
                try:
                    tls = response.extensions["network_stream"].get_extra_info("ssl_object")
                    certificate = tls.getpeercert() if tls is not None else None
                    raw, truncated = await _read(response)
                finally:
                    await response.aclose()
        body, cut = _unpack(raw, response.headers.get("content-encoding", ""))
        return Fetched(url, response.status_code, address, list(response.headers.multi_items()), body,
                       truncated or cut, certificate)


async def _read(response: httpx.Response) -> tuple[bytes, bool]:
    body = bytearray()
    async for chunk in response.aiter_raw():
        body += chunk
        if len(body) > MAX_BODY:
            return bytes(body[:MAX_BODY]), True
    return bytes(body), False


def _unpack(raw: bytes, encoding: str) -> tuple[bytes, bool]:
    """Some servers compress without being asked. Unpack gzip and deflate, never past the limit."""
    encoding = encoding.strip().lower()
    if encoding in ("", "identity"):
        return raw, False
    if encoding not in ("gzip", "deflate"):
        return b"", False
    unpacker = zlib.decompressobj(47)       # gzip or zlib header, whichever it is
    try:
        body = unpacker.decompress(raw, MAX_BODY)
    except zlib.error:
        return b"", False
    return body, bool(unpacker.unconsumed_tail)


def _chain(e: BaseException | None) -> Iterator[BaseException]:
    seen = 0
    while e is not None and seen < 20:
        yield e
        e, seen = e.__cause__ or e.__context__, seen + 1


def _problem(error: Exception) -> str:
    """Fixed text for each kind of failure, never the exception's own message."""
    for e in _chain(error):
        if isinstance(e, ssl.SSLCertVerificationError):
            why = _CERTIFICATE_PROBLEMS.get(e.verify_code, "it is not from a trusted issuer")
            return f"certificate not valid: {why}"
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        return "timed out"
    if any(isinstance(e, ssl.SSLError) for e in _chain(error)):
        return "the secure connection failed"
    if isinstance(error, httpx.ConnectError):
        return "could not connect"
    if isinstance(error, httpx.RemoteProtocolError):
        return "the answer was not valid"
    if isinstance(error, httpx.TransportError):
        return "the connection was lost"
    return "the request failed"
