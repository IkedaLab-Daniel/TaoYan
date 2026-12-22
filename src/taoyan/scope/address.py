"""Which addresses may be connected to: public internet addresses only."""
from __future__ import annotations

from collections.abc import Sequence
from ipaddress import IPv4Address, IPv6Address, IPv6Network

from taoyan.scope.models import Denied, IPAddress, Reason

_NAT64 = IPv6Network("64:ff9b::/96")        # an IPv4 address in the last 32 bits
# Azure's internal platform address. It is in public space, so no general rule catches it.
_INTERNAL_V4 = frozenset({IPv4Address("168.63.129.16")})


def is_public(ip: IPAddress) -> bool:
    if type(ip) is IPv4Address:
        return (ip.is_global and not ip.is_multicast and not ip.is_reserved and ip not in _INTERNAL_V4)
    if type(ip) is not IPv6Address:
        return False
    if ip.ipv4_mapped is not None:
        return is_public(ip.ipv4_mapped)
    if ip in _NAT64:
        return is_public(IPv4Address(int(ip) & 0xFFFFFFFF))
    if ip.sixtofour is not None or ip.teredo is not None:
        return False
    return (ip.is_global and not ip.is_multicast and not ip.is_reserved and not ip.is_site_local)


def choose_address(ips: Sequence[IPAddress]) -> IPAddress:
    """The address to connect to, IPv4 first. One address that is not public refuses them all."""
    if not ips:
        raise Denied(Reason.address_refused, "the name has no address")
    if not all(is_public(ip) for ip in ips):
        raise Denied(Reason.address_refused, "the name points to an address that is not public")
    return next((ip for ip in ips if ip.version == 4), ips[0])
