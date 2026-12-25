"""What a run may look at: a public site, or a machine or network of the owner's own.

The name alone decides which. A public hostname can never be `localhost` or an IP, so nothing that is
stored can turn one kind into the other.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address
from urllib.parse import urlsplit

from taoyan.scope.hostname import HostnameError, parse_hostname
from taoyan.scope.left_alone import LeftAlone

LOCALHOST = "localhost"
LOOPBACK = (ip_address("127.0.0.1"), ip_address("::1"))
_PORTS = {"http": 80, "https": 443}
_PRIVATE = (IPv4Network("10.0.0.0/8"), IPv4Network("172.16.0.0/12"), IPv4Network("192.168.0.0/16"),
            IPv6Network("fc00::/7"))
MAX_ADDRESSES = 256         # of a network that can be registered
PRINTERS = frozenset({515, 631, 6101, *range(9100, 9110)})     # nothing is ever sent there: it may be printed
_NETWORK = re.compile(r"([0-9]{1,3}(?:\.[0-9]{1,3}){3})/([0-9]{1,2})")
_CLOUD_METADATA = ip_address("fd00:ec2::254")       # hands out credentials on some cloud servers


class UrlError(HostnameError):
    """Not a plain web address."""


class _ThisComputer(HostnameError):
    """An address such as 0.0.0.0, which servers print but nobody can visit."""

    def __init__(self, port: int | None = None) -> None:
        super().__init__(f"that address means this computer; use {Site(LOCALHOST, port)}")


def _is_private(ip: IPv4Address | IPv6Address) -> bool:
    return any(ip in network for network in _PRIVATE if network.version == ip.version)


def as_network(raw: object) -> str | None:
    """The one spelling of a network such as `192.168.254.0/24`. None if `raw` is not written like one."""
    written = _NETWORK.fullmatch(raw) if type(raw) is str else None
    if written is None:
        return None
    try:
        network = IPv4Network(raw, strict=False)
    except ValueError:
        raise HostnameError("not a network: write it like 192.168.254.0/24") from None
    if not (_is_private(network.network_address) and _is_private(network.broadcast_address)):
        raise HostnameError("only a private network can be yours, such as 192.168.254.0/24")
    if network.num_addresses > MAX_ADDRESSES:
        raise HostnameError(f"a network can have at most {MAX_ADDRESSES} addresses, such as {written[1]}/24")
    if network.prefixlen > 30:
        raise HostnameError(f"that is one machine; use {written[1]} instead")
    return str(network)


def _local_name(raw: str) -> str | None:
    """The one spelling of a name of the owner's own machine. None if `raw` is not an IP or `localhost`."""
    if raw.lower() == LOCALHOST:
        return LOCALHOST
    try:
        ip = ip_address(raw)
    except ValueError:
        return None
    if ip in LOOPBACK:
        return LOCALHOST
    if ip.is_loopback or ip.is_unspecified:
        raise _ThisComputer
    if type(ip) is IPv6Address and ip.scope_id is not None:
        raise HostnameError("write the address without the part from % on")
    if ip != _CLOUD_METADATA and _is_private(ip):
        return str(ip)
    if ip.is_global:
        raise HostnameError("a public server is registered by its hostname, not by its IP")
    raise HostnameError("not a private address of a machine, such as 192.168.64.5")


def is_local(name: str) -> bool:
    try:
        return _local_name(name) == name
    except HostnameError:
        return False


def parse_target(raw: object) -> str:
    """The name of a target: one exact public hostname, `localhost` or a private IP."""
    local = _local_name(raw) if type(raw) is str else None
    return parse_hostname(raw) if local is None else local


def _site(raw: str, port: int | None) -> Site:
    try:
        name = parse_target(raw)
    except _ThisComputer:
        raise _ThisComputer(port) from None
    return Site(name, port, str(ip_address(raw)) if name == LOCALHOST != raw.lower() else "")


def _parts(url: object) -> tuple[str, Site]:
    """The scheme of a plain web address, and where it leads, with the port as it is written."""
    if type(url) is not str or not url.isprintable() or " " in url or "\\" in url:
        raise UrlError("not a plain web address")
    try:
        parts = urlsplit(url)
        name, port = parts.hostname or "", parts.port
    except ValueError:
        raise UrlError("not a plain web address") from None
    if parts.scheme not in _PORTS or "@" in parts.netloc or port == 0:
        raise UrlError("not a plain web address")
    return parts.scheme, _site(name, port)


@dataclass(frozen=True)
class Site:
    name: str
    port: int | None = None         # None: 80 for http and 443 for https
    # `127.0.0.1` or `::1` if localhost was written that way. An app can answer only one of the spellings.
    spelling: str = field(default="", compare=False)
    left_alone: LeftAlone = field(default=LeftAlone(), compare=False)       # pages that a run may not ask for

    def __str__(self) -> str:
        return self._with_port(self.name)

    def _with_port(self, name: str) -> str:
        name = f"[{name}]" if ":" in name else name
        return name if self.port is None else f"{name}:{self.port}"

    @property
    def typed(self) -> str:
        """The site in the spelling that was used."""
        return self._with_port(self.spelling or self.name)

    def origin(self, scheme: str) -> str:
        """The start of its URLs."""
        return f"{scheme}://{self.typed}"

    @property
    def local(self) -> bool:
        return is_local(self.name)

    def covers(self, url: str) -> bool:
        """True if `url` is a page of this site, on its port."""
        try:
            scheme, there = _parts(url)
        except HostnameError:
            return False
        return there.name == self.name and (there.port or _PORTS[scheme]) == (self.port or _PORTS[scheme])


def site_of(url: object) -> Site:
    """Where a web address leads: its name and port. Refuses anything else than plain http and https."""
    scheme, there = _parts(url)
    return replace(there, port=there.port or _PORTS[scheme])


def parse_site(raw: object) -> Site:
    """What the owner typed: `my-site.example.com`, `localhost:8000`, `192.168.64.5` or `[fd00::5]:8000`."""
    if type(raw) is not str:
        raise HostnameError("the hostname must be text")
    if "://" in raw:
        try:
            there = _parts(raw)[1]
        except UrlError:
            raise HostnameError("write it without a scheme, such as my-site.example.com or localhost:8000") from None
        there = there if there.local else Site(there.name)
        raise HostnameError(f"that is a URL; use {there.typed} instead")
    if (network := as_network(raw)) is not None:
        raise HostnameError(f"that is a network; to find its devices: taoyan scan {network}")
    name, colon, port = raw, "", ""
    if raw.startswith("["):
        name, bracket, after = raw[1:].partition("]")
        if not bracket or ":" not in name or after and not after.startswith(":"):
            raise HostnameError("not an address: write it like [fd00::5]:8000")
        colon, port = after[:1], after[1:]
    elif raw.count(":") == 1:
        name, colon, port = raw.partition(":")
    usable = port.isascii() and port.isdecimal() and len(port) <= 5 and 1 <= int(port) <= 65535
    site = _site(name, int(port) if usable else None)
    if colon and not site.local:
        raise HostnameError("a public site is only visited on its standard ports; leave the port out")
    if colon and not usable:
        raise HostnameError("the port must be a number from 1 to 65535, with nothing after it")
    return site
