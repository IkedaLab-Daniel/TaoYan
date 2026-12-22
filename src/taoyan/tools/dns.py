"""DNS: the resolver used by the scope check, and the `dns_lookup` check."""
from __future__ import annotations

from ipaddress import ip_address

import dns.exception
import dns.name
import dns.resolver

from taoyan.scope.gate import ResolveError
from taoyan.scope.models import IPAddress

_LIFETIME = 5.0


class DnsResolver:
    """Asks the system's DNS servers. The arguments are for tests."""

    def __init__(self, nameservers: list[str] | None = None, port: int = 53, lifetime: float = _LIFETIME) -> None:
        self._nameservers = nameservers
        self._port = port
        self._lifetime = lifetime

    def addresses(self, hostname: str) -> list[IPAddress]:
        return [ip_address(text) for kind in ("A", "AAAA") for text in self.records(hostname, kind)]

    def records(self, name: str, kind: str) -> list[str]:
        """The records of one type as text; empty if the name has none of that type."""
        try:
            answer = self._resolver().resolve(dns.name.from_text(name), kind, lifetime=self._lifetime,
                                              raise_on_no_answer=False)
        except dns.resolver.NXDOMAIN:
            raise ResolveError("the name does not exist") from None
        except (dns.exception.DNSException, OSError):
            raise ResolveError("DNS did not answer") from None
        if answer.rrset is None:
            return []
        if kind == "TXT":
            return [b"".join(r.strings).decode("utf-8", "replace") for r in answer.rrset]
        return [r.to_text() for r in answer.rrset]

    def _resolver(self) -> dns.resolver.Resolver:
        resolver = dns.resolver.Resolver(configure=self._nameservers is None)
        if self._nameservers is not None:
            resolver.nameservers = list(self._nameservers)
            resolver.port = self._port
        return resolver
