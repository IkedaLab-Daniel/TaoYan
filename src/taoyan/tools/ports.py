"""The connections of a scan: ordinary ones, many at a time. Who may be contacted is decided by the caller, before it
gives an address to this code."""
from __future__ import annotations

import asyncio
import errno
import socket
from collections.abc import Awaitable, Callable, Coroutine, Iterable
from dataclasses import dataclass, field
from enum import Enum, auto
from ipaddress import IPv4Address
from typing import Any

import dns.exception
import dns.message
import dns.rdatatype
import dns.reversename

from taoyan.scope.models import IPAddress
from taoyan.scope.site import Site
from taoyan.tools.exchange import Connector, ExchangeError, exchange_async
from taoyan.tools.site_client import UNCHECKED, Fetched

WAIT = 1.0                  # seconds for an answer, and again for the first words
WAIT_FOUND = 2.0            # for a device to tell the system that it is there
WAIT_PAGE = 3.0             # for a web page
MAX_WORDS = 512
MAX_PAGE = 200_000
MAX_KEPT = 100              # open ports of one device. Some routers accept every port
NAMES = 5353                # where a device answers for its own `.local` name
_LOOK = 0.25                # how often it is asked whether the scan has to end
_NOT_REACHED = frozenset({errno.EHOSTUNREACH, errno.EHOSTDOWN, errno.ENETUNREACH, errno.ENETDOWN})


class _Port(Enum):
    open = auto()
    refused = auto()
    silent = auto()
    unreachable = auto()
    unknown = auto()        # this computer could not ask, for example without a free socket


@dataclass
class Looked:
    said: dict[int, bytes] = field(default_factory=dict)    # the first words of each open port
    more: int = 0           # open ports past the limit
    tried: int = 0
    refused: int = 0
    unreachable: int = 0
    complete: bool = True


def _direct(address: IPAddress, port: int) -> tuple[str, int]:
    return str(address), port


class Connections:
    """`stopped` says whether everything has to end now. `connector` is for tests."""

    def __init__(self, stopped: Callable[[], bool], connector: Connector | None = None) -> None:
        self._stopped = stopped
        self._connector = connector or _direct

    async def answering(self, addresses: Iterable[IPv4Address], port: int, at_once: int) -> set[IPv4Address]:
        """Those that accept or refuse a connection to `port`. Each address is taken only right before it is asked."""
        found = set()

        async def ask(address: IPv4Address) -> None:
            state, _ = await self._try(address, port, WAIT_FOUND, words=False)
            if state in (_Port.open, _Port.refused):
                found.add(address)
        await self.each(addresses, ask, at_once)
        return found

    async def open_ports(self, address: IPAddress, ports: Iterable[int], at_once: int,
                         on_progress: Callable[[int], None] = lambda done: None) -> Looked:
        """Try each port, and read what an open one says first. Sends nothing."""
        looked = Looked()

        async def ask(port: int) -> None:
            state, said = await self._try(address, port, WAIT, words=len(looked.said) < MAX_KEPT)
            looked.tried += 1
            looked.refused += state is _Port.refused
            looked.unreachable += state is _Port.unreachable
            if state is _Port.open and len(looked.said) < MAX_KEPT:
                looked.said[port] = said
            elif state is _Port.open:
                looked.more += 1
        looked.complete = await self.each(ports, ask, at_once, lambda: on_progress(looked.tried))
        return looked

    async def web(self, address: IPAddress, port: int, name: str) -> Fetched | None:
        """The home page of a port, over http or https. None if it speaks neither."""
        found = None
        for scheme in ("https", "http") if port in (443, 8443) else ("http", "https"):
            url = Site(name, port).origin(scheme) + "/"
            try:
                a = await exchange_async(url, name, address, timeout=WAIT_PAGE, max_body=MAX_PAGE, port=port,
                                         connector=self._connector, ssl_context=UNCHECKED)
            except ExchangeError:
                continue
            page = Fetched(url, a.status, address, a.headers, a.body, a.truncated)
            if a.status != 400:         # what many servers answer to the wrong one of the two
                return page
            found = found or page
        return found

    async def name(self, address: IPAddress) -> str | None:
        """The `.local` name that a device gives for its own address."""
        question = dns.message.make_query(dns.reversename.from_address(str(address)), "PTR")
        loop = asyncio.get_running_loop()
        try:
            to = self._connector(address, NAMES)
            with socket.socket(_family(to[0]), socket.SOCK_DGRAM) as s:
                s.setblocking(False)
                s.connect(to)           # from now on only its answers arrive here
                async with asyncio.timeout(WAIT):
                    await loop.sock_sendall(s, question.to_wire())
                    answer = dns.message.from_wire(await loop.sock_recv(s, 4096))
        except (OSError, dns.exception.DNSException, ValueError):       # TimeoutError is an OSError
            return None
        names = [r.target for rrset in answer.answer if rrset.rdtype == dns.rdatatype.PTR for r in rrset]
        return b".".join(x for x in names[0].labels if x).decode("utf-8", "replace") or None if names else None

    async def each[T](self, items: Iterable[T], work: Callable[[T], Awaitable[None]], at_once: int,
                      on_progress: Callable[[], None] = lambda: None) -> bool:
        """Do `work` for every item, `at_once` at the same time. False if it was stopped before the end."""
        left = iter(items)

        async def worker() -> None:
            while True:
                await asyncio.sleep(0)  # an answer can come so fast that nothing else would get its turn
                try:
                    item = next(left)   # shared by all workers, and taken only now: taking it can be a decision
                except StopIteration:
                    return
                await work(item)
        workers = [asyncio.create_task(worker()) for _ in range(at_once)]
        try:
            pending = set(workers)
            while pending:
                done, pending = await asyncio.wait(pending, timeout=_LOOK, return_when=asyncio.FIRST_EXCEPTION)
                for task in done:
                    task.result()       # a problem in the scan itself ends it
                on_progress()
                if pending and self._stopped():
                    return False
            return True
        finally:
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)

    async def _try(self, address: IPAddress, port: int, wait: float, words: bool) -> tuple[_Port, bytes]:
        loop = asyncio.get_running_loop()
        try:
            to = self._connector(address, port)
            with socket.socket(_family(to[0]), socket.SOCK_STREAM) as s:
                s.setblocking(False)
                await _in_time(loop.sock_connect(s, to), wait)
                if _is_itself(s):
                    return _Port.refused, b""
                return _Port.open, await _first_words(loop, s) if words else b""
        except TimeoutError:
            return _Port.silent, b""
        except (ConnectionRefusedError, ConnectionResetError):
            return _Port.refused, b""
        except OSError as e:
            return (_Port.unreachable if e.errno in _NOT_REACHED else _Port.unknown), b""


async def _in_time[T](work: Coroutine[Any, Any, T], seconds: float) -> T:
    """The result of `work`, or TimeoutError. Between two answers the scan writes to the audit log, on a busy computer
    for seconds. `asyncio.timeout` would then drop an answer that is already here; this looks for it first."""
    task = asyncio.create_task(work, eager_start=True)      # at once: the time runs from now on
    try:
        if not task.done():
            await asyncio.wait({task}, timeout=seconds)
        if not task.done():
            raise TimeoutError
        return task.result()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.wait({task})      # it lets go of the socket, which is closed next
        if not task.cancelled():
            task.exception()                # else Python complains if the scan ended before anyone looked at it


async def _first_words(loop: asyncio.AbstractEventLoop, s: socket.socket) -> bytes:
    try:
        return await _in_time(loop.sock_recv(s, MAX_WORDS), WAIT)
    except OSError:                     # also a TimeoutError: it says nothing by itself
        return b""


def _family(host: str) -> socket.AddressFamily:
    return socket.AF_INET6 if ":" in host else socket.AF_INET


def _is_itself(s: socket.socket) -> bool:
    """On this computer, a connection can get the port that it goes to as its own, and then meets itself."""
    try:
        return s.getsockname()[:2] == s.getpeername()[:2]
    except OSError:                     # the other side is gone already
        return False
