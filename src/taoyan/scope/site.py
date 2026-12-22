"""What a run may look at: a public site, or a machine of the owner's own.

The name alone decides which. A public hostname can never be `localhost` or an IP, so nothing that is
stored can turn one kind into the other.
"""
from __future__ import annotations

from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Address, IPv6Network, ip_address
from urllib.parse import urlsplit

from taoyan.scope.hostname import HostnameError, parse_hostname

LOCALHOST = "localhost"
LOOPBACK = (ip_address("127.0.0.1"), ip_address("::1"))
_PORTS = {"http": 80, "https": 443}
_PRIVATE = (IPv4Network("10.0.0.0/8"), IPv4Network("172.16.0.0/12"), IPv4Network("192.168.0.0/16"),
            IPv6Network("fc00::/7"))
_CLOUD_METADATA = ip_address("fd00:ec2::254")       # hands out credentials on some cloud servers


class UrlError(HostnameError):
    """Not a plain web address."""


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
        raise HostnameError("that address means this computer; use localhost")
    if type(ip) is IPv6Address and ip.scope_id is not None:
        raise HostnameError("write the address without the part from % on")
    if ip != _CLOUD_METADATA and any(ip in network for network in _PRIVATE if network.version == ip.version):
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


def _parts(url: object) -> tuple[str, str, int | None]:
    """Scheme, name and written port of a plain web address."""
    if type(url) is not str or not url.isprintable() or " " in url or "\\" in url:
        raise UrlError("not a plain web address")
    try:
        parts = urlsplit(url)
        name, port = parts.hostname or "", parts.port
    except ValueError:
        raise UrlError("not a plain web address") from None
    if parts.scheme not in _PORTS or "@" in parts.netloc or port == 0:
        raise UrlError("not a plain web address")
    return parts.scheme, parse_target(name), port


@dataclass(frozen=True)
class Site:
    name: str
    port: int | None = None         # None: 80 for http and 443 for https

    def __str__(self) -> str:
        name = f"[{self.name}]" if ":" in self.name else self.name
        return name if self.port is None else f"{name}:{self.port}"

    @property
    def local(self) -> bool:
        return is_local(self.name)

    def covers(self, url: str) -> bool:
        """True if `url` is a page of this site, on its port."""
        try:
            scheme, name, port = _parts(url)
        except HostnameError:
            return False
        return name == self.name and (port or _PORTS[scheme]) == (self.port or _PORTS[scheme])


def site_of(url: object) -> Site:
    """Where a web address leads: its name and port. Refuses anything else than plain http and https."""
    scheme, name, port = _parts(url)
    return Site(name, port or _PORTS[scheme])


def parse_site(raw: object) -> Site:
    """What the owner typed: `my-site.example.com`, `localhost:8000`, `192.168.64.5` or `[fd00::5]:8000`."""
    if type(raw) is not str:
        raise HostnameError("the hostname must be text")
    if "://" in raw:
        try:
            _, name, port = _parts(raw)
        except UrlError:
            raise HostnameError("write it without a scheme, such as my-site.example.com or localhost:8000") from None
        raise HostnameError(f"that is a URL; use {Site(name, port if is_local(name) else None)} instead")
    name, colon, port = raw, "", ""
    if raw.startswith("["):
        name, bracket, after = raw[1:].partition("]")
        if not bracket or ":" not in name or after and not after.startswith(":"):
            raise HostnameError("not an address: write it like [fd00::5]:8000")
        colon, port = after[:1], after[1:]
    elif raw.count(":") == 1:
        name, colon, port = raw.partition(":")
    name = parse_target(name)
    if not colon:
        return Site(name)
    if not is_local(name):
        raise HostnameError("a public site is only visited on its standard ports; leave the port out")
    if not (port.isascii() and port.isdecimal() and len(port) <= 5 and 1 <= int(port) <= 65535):
        raise HostnameError("the port must be a number from 1 to 65535, with nothing after it")
    return Site(name, int(port))
