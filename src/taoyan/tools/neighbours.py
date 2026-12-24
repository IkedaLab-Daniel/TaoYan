"""Where this computer is: its networks, their routers and the devices that the system knows there. All of it comes
from three commands of macOS that only read."""
from __future__ import annotations

import re
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from ipaddress import IPv4Address, IPv4Network, ip_address

from taoyan.scope.models import IPAddress
from taoyan.scope.network import Link, NetworkError

_COMMANDS = (("/sbin/ifconfig",), ("/usr/sbin/netstat", "-rnf", "inet"), ("/usr/sbin/arp", "-an"))
_FRESH = 1.0                # seconds that an answer counts
_TRIES, _PAUSE = 5, 0.2     # for the router to answer the system
_DISCARD = 9                # the port that is meant for packets nobody needs

_INTERFACE = re.compile(r"^(\S+): flags=\w+<([^>]*)>")
_ADDRESS = re.compile(r"^\s+inet ([0-9.]+) netmask 0x([0-9a-f]{8})\b")
_ROUTE = re.compile(r"^default\s+([0-9.]+)\s+\S+\s+(\S+)")
_KNOWN = re.compile(r"\(([0-9.]+)\) at ((?:[0-9a-f]{1,2}:){5}[0-9a-f]{1,2}) ")

type Table = dict[IPv4Address, str]


def _command(*args: str) -> str:
    try:
        done = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, env={"LC_ALL": "C"}, timeout=5,
                              check=True)
    except (OSError, subprocess.SubprocessError):
        raise NetworkError("the system does not say in which network this computer is") from None
    return done.stdout.decode("ascii", "replace")


def _ask(router: IPv4Address) -> None:
    """An empty packet, so that the system asks for the router's hardware address."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.sendto(b"", (str(router), _DISCARD))
        except OSError:
            pass


class SystemNetwork:
    """The arguments are for tests."""

    def __init__(self, command: Callable[..., str] = _command, ask: Callable[[IPv4Address], None] = _ask,
                 clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep) -> None:
        self._command, self._ask, self._sleep = command, ask, sleep
        # The time of day: the monotonic clock of a Mac stands still while it sleeps, and it can wake up elsewhere.
        self._clock = clock
        self._read_at: float | None = None
        self._links: tuple[Link, ...] = ()
        self._asked = False

    def links(self, ask: bool = True) -> tuple[Link, ...]:
        now = self._clock()
        if self._read_at is None or abs(now - self._read_at) > _FRESH or ask and not self._asked:
            self._links = self._read(ask)
            self._read_at, self._asked = now, ask
        return self._links

    def _read(self, ask: bool) -> tuple[Link, ...]:
        if sys.platform != "darwin":
            raise NetworkError("TaoYan can recognise a network only on macOS")
        interfaces, routes = (self._command(*c) for c in _COMMANDS[:2])
        links = parse_links(interfaces, routes, self.hardware())
        unknown = [x.router for x in links if x.router is not None and x.router_id is None]
        if unknown and ask:
            for router in unknown:
                self._ask(router)
            for _ in range(_TRIES):
                self._sleep(_PAUSE)
                links = parse_links(interfaces, routes, self.hardware())
                if all(x.router is None or x.router_id for x in links):
                    break
        return tuple(links)

    def hardware(self) -> Table:
        """The devices that told the system their hardware address in the last minutes."""
        return parse_table(self._command(*_COMMANDS[2]))

    def source(self, ip: IPAddress) -> IPAddress | None:
        with socket.socket(socket.AF_INET if ip.version == 4 else socket.AF_INET6, socket.SOCK_DGRAM) as s:
            try:
                s.connect((str(ip), _DISCARD))      # for UDP this only chooses a route
                return ip_address(s.getsockname()[0])
            except OSError:
                return None


def parse_table(arp: str) -> Table:
    """macOS leaves out zeros: `0:1c:42:0:0:8`."""
    found = {}
    for ip, known in _KNOWN.findall(arp):
        try:
            found[IPv4Address(ip)] = ":".join(part.zfill(2) for part in known.split(":"))
        except ValueError:
            continue
    return found


def parse_links(ifconfig: str, routes: str, table: Table) -> list[Link]:
    """The networks that this computer is in, without itself and without a VPN. Those with a router come first."""
    routers = {}
    for gateway, interface in (m.groups() for line in routes.splitlines() if (m := _ROUTE.match(line))):
        routers.setdefault(interface, IPv4Address(gateway))
    links, interface, flags = [], "", frozenset()
    for line in ifconfig.splitlines():
        if m := _INTERFACE.match(line):
            interface, flags = m[1], frozenset(m[2].split(","))
        elif (m := _ADDRESS.match(line)) and "UP" in flags and not flags & {"LOOPBACK", "POINTOPOINT"}:
            address = IPv4Address(m[1])
            network = IPv4Network((address, int(m[2], 16).bit_count()), strict=False)
            router = routers.get(interface)
            router = router if router is not None and router in network else None
            links.append(Link(interface, address, network, router, table.get(router)))
    return sorted(links, key=lambda x: x.router is None)
