"""Types shared by the scope check, the database and the tools."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from ipaddress import IPv4Address, IPv6Address

from taoyan.scope.site import is_local

IPAddress = IPv4Address | IPv6Address


class Check(StrEnum):
    dns_lookup = "dns_lookup"
    url_recon = "url_recon"
    osint_recon = "osint_recon"
    subdomain_enum = "subdomain_enum"


class Reason(StrEnum):
    ok = "ok"
    stop_file = "stop_file"
    hostname_invalid = "hostname_invalid"
    not_registered = "not_registered"
    not_active = "not_active"
    wrong_network = "wrong_network"
    outside_run = "outside_run"
    left_alone = "left_alone"
    check_unknown = "check_unknown"
    params_invalid = "params_invalid"
    budget_spent = "budget_spent"
    resolve_failed = "resolve_failed"
    address_refused = "address_refused"
    audit_failed = "audit_failed"
    internal_error = "internal_error"


class Denied(Exception):
    """The scope check refused. `detail` is short text that never holds raw input. `hostname` is set
    for a valid name, so that the caller can suggest registering it."""

    def __init__(self, reason: Reason, detail: str, hostname: str = "") -> None:
        super().__init__(f"{reason.value}: {detail}")
        self.reason = reason
        self.detail = detail
        self.hostname = hostname


@dataclass(frozen=True)
class Target:
    """One authorization the owner wrote. Never edited, only revoked."""
    id: int
    hostname: str
    statement: str
    valid_from: datetime
    valid_until: datetime | None    # None only for a machine of the owner's own
    created_at: datetime
    revoked_at: datetime | None
    router: str | None = None       # for a network: the hardware address of its router, if it has one

    def active(self, now: datetime) -> bool:
        if now < self.valid_from:
            return False
        return is_local(self.hostname) if self.valid_until is None else now < self.valid_until


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: Reason
    detail: str
    hostname: str
    addresses: tuple[IPAddress, ...] = ()   # the only ones that this request may connect to
    port: int | None = None

    @property
    def address(self) -> IPAddress | None:
        return self.addresses[0] if self.addresses else None
