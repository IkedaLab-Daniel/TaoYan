"""The owner's authorizations. A public site needs a written statement and ends within 90 days. A machine
of the owner's own needs neither, and covers every port."""
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time, timedelta

from taoyan.scope.hostname import parse_hostname
from taoyan.scope.models import Target
from taoyan.scope.site import is_local, parse_target
from taoyan.store.db import Store

MAX_DAYS = 90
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

    def remove(self, hostname: str) -> Target:
        """Revoke every open entry for `hostname`, so that no older one becomes current again."""
        name = parse_target(hostname)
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

    def all(self) -> list[Target]:
        return self._store.targets()
