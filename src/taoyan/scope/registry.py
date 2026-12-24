"""The owner's authorizations. A public site needs a written statement and ends within 90 days. A machine
of the owner's own needs neither, and covers every port. A network of the owner's own covers every device in it, but
only at the router where it was registered, and for a week."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime, time, timedelta
from ipaddress import IPv4Network, ip_address

from taoyan.scope.hostname import parse_hostname
from taoyan.scope.models import Denied, Target
from taoyan.scope.network import NOT_HERE, UNKNOWN_ROUTER, Link, NewNetwork, links_of, links_to
from taoyan.scope.site import LOCALHOST, as_network, is_local, parse_target
from taoyan.store.db import Store

MAX_DAYS = 90
NETWORK_DAYS = 7
MAX_STATEMENT = 500


class RegistryError(Exception):
    """The entry cannot be added or removed. The text is safe to print."""


class Registry:
    def __init__(self, store: Store, clock: Callable[[], datetime]) -> None:
        self._store = store
        self._clock = clock

    def check_new(self, hostname: str, statement: str, valid_until: date) -> tuple[str, str, datetime]:
        """The hostname, statement and end time as they would be saved, or an error."""
        name = parse_hostname(hostname)
        text = statement.strip() if isinstance(statement, str) else ""
        if not text or len(text) > MAX_STATEMENT or not text.isprintable():
            raise RegistryError(f"say why you may test it, in one line of at most {MAX_STATEMENT} characters")
        now = self._clock()
        if valid_until < now.date():
            raise RegistryError("the end date is in the past")
        if valid_until > now.date() + timedelta(days=MAX_DAYS):
            raise RegistryError(f"the end date is more than {MAX_DAYS} days away")
        existing = self.find(name)
        if existing is not None and existing.valid_until is not None and now < existing.valid_until:
            raise RegistryError("already registered; remove it first to change it")
        return name, text, datetime.combine(valid_until + timedelta(days=1), time.min, tzinfo=now.tzinfo)

    def add(self, hostname: str, statement: str, valid_until: date) -> Target:
        """Authorize `hostname` until the end of the day `valid_until`."""
        name, text, ends = self.check_new(hostname, statement, valid_until)
        now = self._clock()
        return self._store.add_target(name, text, now, ends, now)

    def check_new_local(self, name: str) -> str:
        """The one spelling of the name of the owner's own machine, or an error."""
        name = parse_target(name)
        if not is_local(name):
            raise RegistryError("a public site needs a statement and an end date")
        if self.find(name) is not None:
            raise RegistryError("already registered")
        return name

    def add_local(self, name: str) -> Target:
        """Authorize a machine of the owner's own, on every port, until it is removed."""
        name = self.check_new_local(name)
        now = self._clock()
        return self._store.add_target(name, "", now, None, now)

    def check_new_network(self, raw: str, links: Sequence[Link]) -> NewNetwork:
        """The entry for a network that this computer is in now, or an error. `links` are all of those."""
        name = as_network(raw)
        if name is None:
            raise RegistryError("not a network: write it like 192.168.254.0/24")
        there = links_to(name, links)
        if not there:
            others = ", ".join(dict.fromkeys(x.name for x in links))
            raise RegistryError(NOT_HERE + (f". This computer is in {others}" if others else ""))
        known = {x.router_id for x in there if x.router_id is not None}
        if len(known) > 1:
            raise RegistryError("this computer is in two networks with these numbers; leave one of them first")
        link = next((x for x in there if x.router_id in known), there[0])
        if link.router is not None and link.router_id is None:
            raise RegistryError(UNKNOWN_ROUTER)
        now = self._clock()
        if any(t.active(now) and _is_here(t, there) for t in self.entries(name)):
            raise RegistryError("already registered; remove it first to change it")
        tonight = datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=now.tzinfo)
        return NewNetwork(name, link, tonight if link.router is None else now + timedelta(days=NETWORK_DAYS))

    def add_network(self, new: NewNetwork) -> Target:
        now = self._clock()
        return self._store.add_target(new.name, "", now, new.ends, now, router=new.link.router_id)

    def remove(self, hostname: str) -> Target:
        """Revoke every open entry for `hostname`, so that no older one becomes current again."""
        name = as_network(hostname) or parse_target(hostname)
        now = self._clock()
        newest = self.find(name)
        if newest is None:
            raise RegistryError("not registered")
        while (entry := self.find(name)) is not None:
            self._store.revoke_target(entry.id, now)
        return next(t for t in self._store.targets() if t.id == newest.id)

    def find(self, hostname: str) -> Target | None:
        """The newest entry that is not revoked. The caller checks its dates."""
        return self._store.current_target(hostname)

    def entries(self, name: str) -> list[Target]:
        """The entries that could allow `name`, newest first: its own, or else those of the networks it is in.
        The caller checks whether they count now."""
        network = as_network(name)
        exact = None if network else self.find(name)
        if exact is not None:
            return [exact]
        if network is None and (name == LOCALHOST or ":" in name or not is_local(name)):
            return []
        return [t for t in reversed(self._store.targets()) if t.revoked_at is None and (
            t.hostname == network if network else _contains(t.hostname, name))]

    def all(self) -> list[Target]:
        return self._store.targets()


def _contains(entry: str, address: str) -> bool:
    network = as_network(entry)
    return network is not None and ip_address(address) in IPv4Network(network)


def _is_here(entry: Target, links: Sequence[Link]) -> bool:
    try:
        return bool(links_of(entry, links))
    except Denied:
        return False
