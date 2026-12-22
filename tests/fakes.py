"""Stand-ins for the clock and DNS, shared by the tests."""
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address

from taoyan.scope.gate import ResolveError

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
