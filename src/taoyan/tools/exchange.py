"""One web request to one given address, shared by the two clients.

The address is always one that was just checked. The certificate is still verified against the
hostname, unless the caller passes a context that says otherwise. Each request opens a new connection:
a kept-open one is shared by address, so a second hostname would skip its certificate check.
"""
from __future__ import annotations

import asyncio
import ssl
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from taoyan.scope.models import IPAddress

USER_AGENT = "TaoYan/0.1"
REDIRECTS = frozenset({301, 302, 303, 307, 308})
NO_CONNECTION = "could not connect"         # nothing was sent, so another address may be tried

# Where to really connect for an address and port. Only tests replace it.
Connector = Callable[[IPAddress, int], tuple[str, int]]
_CERTIFICATE_PROBLEMS = {10: "it has expired", 9: "it is not valid yet", 62: "it is for another name"}


@dataclass(frozen=True)
class Answer:
    status: int
    headers: list[tuple[str, str]]      # names in lower case
    body: bytes
    truncated: bool
    certificate: dict | None


class ExchangeError(Exception):
    """No valid answer. The text is fixed and safe to show."""


def _direct(address: IPAddress, port: int) -> tuple[str, int]:
    return str(address), port


def exchange(url: str, hostname: str, address: IPAddress, *, timeout: float, max_body: int, port: int | None = None,
             connector: Connector | None = None, ssl_context: ssl.SSLContext | None = None) -> Answer:
    """One GET to `address`, on the standard port if none is given. Redirects are returned, not
    followed. No cookies, no proxy."""
    try:
        return asyncio.run(_exchange(url, hostname, address, port, timeout, max_body, connector or _direct,
                                     ssl_context))
    except Exception as e:
        raise ExchangeError(_problem(e)) from None


async def exchange_async(url: str, hostname: str, address: IPAddress, *, timeout: float, max_body: int,
                         port: int | None = None, connector: Connector | None = None,
                         ssl_context: ssl.SSLContext | None = None) -> Answer:
    """`exchange` for a caller that has an event loop of its own."""
    try:
        return await _exchange(url, hostname, address, port, timeout, max_body, connector or _direct, ssl_context)
    except Exception as e:
        raise ExchangeError(_problem(e)) from None


async def _exchange(url: str, hostname: str, address: IPAddress, port: int | None, timeout: float,
                    max_body: int, connector: Connector, ssl_context: ssl.SSLContext | None) -> Answer:
    standard = 443 if urlsplit(url).scheme == "https" else 80
    named = f"[{hostname}]" if ":" in hostname else hostname
    if port not in (None, standard):
        named += f":{port}"
    host, port = connector(address, port or standard)
    # One limit for the whole exchange, not for each chunk.
    async with asyncio.timeout(timeout):
        # The transport alone: httpx's client would also interpret redirects and cookies.
        async with httpx.AsyncHTTPTransport(verify=True if ssl_context is None else ssl_context,
                                            trust_env=False) as transport:
            request = httpx.Request(
                "GET", httpx.URL(url).copy_with(host=host, port=port, fragment=None),
                headers={"Host": named, "User-Agent": USER_AGENT, "Accept": "*/*",
                         "Accept-Encoding": "identity"},
                extensions={"sni_hostname": hostname})
            response = await transport.handle_async_request(request)
            try:
                tls = response.extensions["network_stream"].get_extra_info("ssl_object")
                certificate = tls.getpeercert() if tls is not None else None
                raw, truncated = await _read(response, max_body)
            finally:
                await response.aclose()
    body, cut = _unpack(raw, response.headers.get("content-encoding", ""), max_body)
    return Answer(response.status_code, list(response.headers.multi_items()), body, truncated or cut, certificate)


async def _read(response: httpx.Response, max_body: int) -> tuple[bytes, bool]:
    body = bytearray()
    async for chunk in response.aiter_raw():
        body += chunk
        if len(body) > max_body:
            return bytes(body[:max_body]), True
    return bytes(body), False


def _unpack(raw: bytes, encoding: str, max_body: int) -> tuple[bytes, bool]:
    """Some servers compress without being asked. Unpack gzip and deflate, never past the limit."""
    encoding = encoding.strip().lower()
    if encoding in ("", "identity"):
        return raw, False
    if encoding not in ("gzip", "deflate"):
        return b"", False
    unpacker = zlib.decompressobj(47)       # gzip or zlib header, whichever it is
    try:
        body = unpacker.decompress(raw, max_body)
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
        # A closed port refuses. A reset came from a server that got the start of a secure connection.
        reset = any(isinstance(e, (ConnectionResetError, BrokenPipeError)) for e in _chain(error))
        return "the secure connection failed" if reset else NO_CONNECTION
    if isinstance(error, httpx.RemoteProtocolError):
        return "the answer was not valid"
    if isinstance(error, httpx.TransportError):
        return "the connection was lost"
    return "the request failed"
