"""Finding the devices in a network of the owner's own, and what runs on them. The gate decides about each device
right before it is contacted, and is asked all the time whether the scan may go on."""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable, Iterator, Sequence
from ipaddress import IPv4Address, IPv4Network

from taoyan.scope.budget import Budget
from taoyan.scope.gate import Gate
from taoyan.scope.models import Decision, Denied, IPAddress
from taoyan.scope.network import Link, Surroundings
from taoyan.scope.site import LOCALHOST, PRINTERS
from taoyan.tools.exchange import Connector
from taoyan.tools.http import front
from taoyan.tools.ports import NAMES, Connections, Looked
from taoyan.tools.results import DeviceData, FoundFact, NetworkData, PortFact, Role, ToolOutcome, clean
from taoyan.tools.services import USUAL, recognise
from taoyan.tools.site_client import Fetched

AT_ONCE_NETWORK, AT_ONCE_DEVICE = 100, 200
_KNOCK = 80                 # the port that is tried to find a device. Any answer will do, also a refusal
_AT_ONCE_WEB = 10
_EVERY = range(1, 65536)

type Progress = Callable[[int, int, int], None]        # ports tried, of how many, and open ones


class Scanner:
    def __init__(self, gate: Gate, surroundings: Surroundings, connector: Connector | None = None) -> None:
        self._gate = gate
        self._surroundings = surroundings
        self._connector = connector

    def find(self, run_id: str, network: str, budget: Budget) -> ToolOutcome:
        """The devices in a registered network."""
        links = self._gate.links(network)
        own = {x.address for x in links}
        tried, refused = 0, None

        def allowed() -> Iterator[IPv4Address]:
            nonlocal tried, refused
            for ip in IPv4Network(network).hosts():
                if ip in own:
                    continue
                decision = self._gate.authorize_device(run_id, network, str(ip), str(_KNOCK), budget)
                if not decision.allowed:
                    refused = decision
                    return
                tried += 1
                yield ip
        connections = self._connections(network, network, budget)
        answered = asyncio.run(connections.answering(allowed(), _KNOCK, AT_ONCE_NETWORK))
        end = refused or self._gate.stopped(network, network, budget)
        there = sorted(own & set(IPv4Network(network).hosts()) | answered | self._known(network, links))
        routers = {x.router for x in links}
        data = NetworkData(network=network, tried=tried, has_router=any(x.router_id for x in links), devices=[
            FoundFact(address=str(ip), role="this computer" if ip in own else "router" if ip in routers else None)
            for ip in there])
        return _outcome(data, end)

    def _known(self, network: str, links: Sequence[Link]) -> set[IPv4Address]:
        """The devices that told the system their hardware address. Some routers do that for every address, so of
        those with the address of a router only the router itself counts."""
        table = self._surroundings.hardware()
        routers = {(x.interface, x.router) for x in links if x.router}
        of_routers = {table.get(router) for router in routers}
        interfaces, there = {x.interface for x in links}, set(IPv4Network(network).hosts()) - {x.address for x in links}
        return {at[1] for at, known in table.items() if at[0] in interfaces and at[1] in there
                and (at in routers or known not in of_routers)}

    def look(self, run_id: str, target: str, name: str, role: Role | None, budget: Budget,
             on_progress: Progress = lambda done, total, found: None) -> ToolOutcome:
        """One device: the usual ports if it is one of the network `target`, and every port if it is `target`."""
        alone = name == target
        ports = [*sorted(USUAL), *(p for p in _EVERY if p not in USUAL)] if alone else sorted(USUAL)
        ask_name = role != "this computer"
        decision = self._gate.authorize_device(
            run_id, target, name, _ranges(ports) + (f", {NAMES} (its name)" if ask_name else ""), budget)
        if not decision.allowed:
            return ToolOutcome("refused", decision.detail, reason=decision.reason)
        data = asyncio.run(self._look(self._connections(target, name, budget), decision.addresses, name, role, ports,
                                      AT_ONCE_DEVICE if alone else AT_ONCE_NETWORK, on_progress))
        return _outcome(data, self._gate.stopped(target, name, budget))

    async def _look(self, connections: Connections, addresses: Sequence[IPAddress], name: str, role: Role | None,
                    ports: Sequence[int], at_once: int, on_progress: Progress) -> DeviceData:
        asked = None if role == "this computer" else asyncio.create_task(connections.name(addresses[0]))
        at: dict[int, IPAddress] = {}               # where each open port was found
        looks: list[Looked] = []
        for address in addresses:
            def tell(now: Looked) -> None:
                on_progress(len(ports) * len(looks) + now.tried, len(ports) * len(addresses),
                            len(at.keys() | now.said) + sum(x.more for x in (*looks, now)))
            looks.append(await connections.open_ports(address, ports, at_once, tell))
            for port in looks[-1].said:
                at.setdefault(port, address)
        said = {port: next(x.said[port] for x in looks if port in x.said) for port in sorted(at)}
        pages: dict[int, Fetched] = {}

        async def ask(port: int) -> None:
            page = await connections.web(at[port], port, name)
            if page is not None:
                pages[port] = page
        if all(x.complete for x in looks):          # only now it is known whether the device is a printer
            await connections.each(_may_be_asked(said, role), ask, _AT_ONCE_WEB)
        own_name = None if asked is None else await asked
        return DeviceData(address=name, name=clean(own_name) if own_name else None, role=role,
                          ports=[_fact(port, words, pages.get(port)) for port, words in said.items()],
                          more=sum(x.more for x in looks), tried=max(x.tried for x in looks),
                          refused=sum(x.refused for x in looks),
                          reachable=any(x.unreachable < x.tried for x in looks))

    def _connections(self, target: str, name: str, budget: Budget) -> Connections:
        return Connections(lambda: self._gate.stopped(target, name, budget) is not None, self._connector)


def role_of(name: str) -> Role | None:
    return "this computer" if name == LOCALHOST else None


def _outcome(data: NetworkData | DeviceData, end: Decision | Denied | None) -> ToolOutcome:
    """What was found, also if the scan had to end before it was done."""
    return ToolOutcome("ok", "", data) if end is None else ToolOutcome("refused", end.detail, data, reason=end.reason)


def _may_be_asked(said: dict[int, bytes], role: Role | None) -> list[int]:
    """The open ports that get a web request: those that say nothing by themselves. Nothing goes to a printer port,
    and to a printer only where web pages are usual: it may print whatever arrives on any other port. Every Mac can
    have such a port open for itself, so this computer does not count as one."""
    printer = role != "this computer" and not PRINTERS.isdisjoint(said)
    return [port for port, words in said.items() if (not words or words.startswith(b"HTTP/"))
            and port not in PRINTERS and (not printer or USUAL.get(port) == "web")]


def _fact(port: int, said: bytes, page: Fetched | None) -> PortFact:
    usual = USUAL.get(port)
    if page is not None:
        server = page.header("server") or ""
        if server.startswith("AirTunes/"):
            return PortFact(port=port, service="AirPlay", usual=usual, said=clean(server))
        title, technologies = front(page)
        return PortFact(port=port, service="web", usual=usual, said=title, technologies=technologies,
                        secure=page.url.startswith("https:"))
    service, words = recognise(said)
    return PortFact(port=port, service=service, usual=usual, said=clean(words) if words else None)


def _ranges(ports: Iterable[int]) -> str:
    """`21-23, 25, 80`"""
    parts: list[list[int]] = []
    for port in sorted(ports):
        if parts and port == parts[-1][-1] + 1:
            parts[-1] = [parts[-1][0], port]
        else:
            parts.append([port])
    return ", ".join("-".join(map(str, part)) for part in parts)
