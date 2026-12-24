"""Networks of the owner's own: whether this computer is in the one that was registered, right now.

Half the world uses the same private addresses, so the numbers alone say nothing. The router's hardware address
tells one network from another.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from ipaddress import IPv4Address, IPv4Network
from typing import Protocol

from taoyan.scope.models import Denied, IPAddress, Reason, Target
from taoyan.scope.site import MAX_ADDRESSES

NOT_HERE = "this computer is not connected to that network now"
ALLOW_IT = ("allow it for the app that runs TaoYan in System Settings, Privacy & Security, Local Network, or use the "
            "Terminal app")
UNKNOWN_ROUTER = ("the hardware address of the router cannot be seen, so TaoYan cannot tell which network this is. macOS "
                  f"may keep local devices from it: {ALLOW_IT}")
OTHER_ROUTER = "this is another network with the same numbers: its router is not the one of the entry"


class NetworkError(Exception):
    """The system does not say where this computer is. The text is safe to print."""


@dataclass(frozen=True)
class Link:
    """A network that this computer is connected to, without a router or a VPN in between."""
    interface: str
    address: IPv4Address            # this computer's own in it
    network: IPv4Network
    router: IPv4Address | None
    router_id: str | None           # its hardware address. None if there is no router, or it cannot be seen

    @property
    def name(self) -> str:
        """The network as it can be registered: of a large one, the part around this computer."""
        small = self.network.num_addresses <= MAX_ADDRESSES
        return str(self.network if small else IPv4Network((self.address, 24), strict=False))


@dataclass(frozen=True)
class NewNetwork:
    """An entry as it would be saved."""
    name: str
    link: Link
    ends: datetime


class Surroundings(Protocol):
    def links(self, ask: str | None = None) -> Sequence[Link]:
        """The networks that this computer is in now, or NetworkError. If the system does not know the hardware
        address of the router of the network `ask`, that router gets an empty packet. No other does."""

    def source(self, ip: IPAddress) -> IPAddress | None:
        """The address of this computer that a connection to `ip` would use. Sends nothing."""

    def hardware(self) -> Mapping[tuple[str, IPv4Address], str]:
        """The hardware addresses of the devices that the system heard from in the last minutes, each by the
        interface that it was heard at and its address."""


def links_to(name: str, links: Sequence[Link]) -> list[Link]:
    """Those that lead into the network `name`."""
    return [x for x in links if IPv4Network(name).subnet_of(x.network)]


def links_of(entry: Target, links: Sequence[Link]) -> list[Link]:
    """Those that lead into the very network that was registered, or Denied."""
    there = links_to(entry.hostname, links)
    if not there:
        raise Denied(Reason.wrong_network, NOT_HERE, entry.hostname)
    same = [x for x in there if x.router_id == entry.router and (x.router is None) == (entry.router is None)]
    if not same:
        unknown = any(x.router is not None and x.router_id is None for x in there)
        raise Denied(Reason.wrong_network, UNKNOWN_ROUTER if unknown else OTHER_ROUTER, entry.hostname)
    return same
