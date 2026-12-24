"""Stand-ins for the clock and DNS, shared by the tests."""
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address, ip_network

from taoyan.scope.gate import ResolveError
from taoyan.scope.network import Link

PH = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 23, 9, 0, tzinfo=PH)
PUBLIC = "93.184.215.14"


class FakeClock:
    """Wall clock and monotonic clock that only move when told to."""

    def __init__(self):
        self.elapsed = 0.0
        self.slept = []

    def now(self):
        return NOW + timedelta(seconds=self.elapsed)

    def monotonic(self):
        return self.elapsed

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.elapsed += seconds


class FakeResolver:
    """`names` maps a hostname to its addresses; `record_sets` maps (name, type) to DNS records."""

    def __init__(self, names=None, record_sets=None):
        self.names = dict(names or {})
        self.record_sets = dict(record_sets or {})
        self.asked = []
        self.error = None

    def addresses(self, hostname):
        self.asked.append(hostname)
        if self.error is not None:
            raise self.error
        if hostname not in self.names:
            raise ResolveError("the name does not exist")
        return [ip_address(a) for a in self.names[hostname]]

    def records(self, name, kind):
        self.asked.append((name, kind))
        if self.error is not None:
            raise self.error
        if not any(n == name for n, _ in self.record_sets):
            raise ResolveError("the name does not exist")
        return list(self.record_sets.get((name, kind), []))


NET, ROUTER, OTHER_ROUTER = "10.9.8.0/24", "aa:00:00:00:00:01", "bb:00:00:00:00:02"


def link(network=NET, address="10.9.8.4", router="10.9.8.1", router_id=ROUTER, interface="en0"):
    return Link(interface, ip_address(address), ip_network(network), router and ip_address(router), router_id)


class FakeNetwork:
    """What the system says about this computer's networks. `via` maps an address to the one of this computer that
    a connection to it would use, if that is not the one in the same network. `table` has the hardware address for an
    address on en0, or for an interface and an address."""

    def __init__(self, *links, table=()):
        self.here, self.table, self.via, self.error, self.asked = list(links), dict(table), {}, None, []

    def links(self, ask=None):
        self.asked.append(ask)
        if self.error is not None:
            raise self.error
        return tuple(self.here)

    def source(self, ip):
        return self.via.get(str(ip)) or next((x.address for x in self.here if ip in x.network), None)

    def hardware(self):
        at = {key if isinstance(key, tuple) else ("en0", key): known for key, known in self.table.items()}
        return {(interface, ip_address(ip)): known for (interface, ip), known in at.items()}
