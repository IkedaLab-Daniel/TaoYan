"""The core: the only way to do anything. Every caller, with or without AI, goes through here."""
from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path

from taoyan.audit.log import AuditLog
from taoyan.scope.gate import Gate
from taoyan.scope.models import Decision, Target
from taoyan.scope.registry import Registry
from taoyan.state import StateDir
from taoyan.store.db import Store
from taoyan.tools.dns import DnsResolver


class NoDataError(Exception):
    """There is no TaoYan data in this folder."""


class SystemClock:
    def now(self) -> datetime:
        return datetime.now().astimezone()

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


class Core:
    def __init__(self, state: StateDir, store: Store, audit: AuditLog, clock: SystemClock,
                 resolver: DnsResolver) -> None:
        self.store = store
        self.audit = audit
        self.registry = Registry(store, clock.now)
        self._clock = clock
        self._resolver = resolver
        self._gate = Gate(self.registry, resolver, audit, state, clock.now)

    def now(self) -> datetime:
        return self._clock.now()

    # --- targets; no agent or MCP tool may be given these two ---

    def add_target(self, hostname: str, statement: str, valid_until: date) -> Target:
        name, text, ends = self.registry.check_new(hostname, statement, valid_until)
        # Recorded first: an entry that is not in the log must not exist.
        self.audit.append("target_added", "-", hostname=name, statement=text, valid_until=ends.isoformat())
        return self.registry.add(name, text, valid_until)

    def remove_target(self, hostname: str) -> Target:
        removed = self.registry.remove(hostname)
        self.audit.append("target_removed", "-", hostname=removed.hostname)
        return removed

    # --- looking without touching ---

    def addresses(self, hostname: str) -> list[str]:
        return [str(ip) for ip in self._resolver.addresses(hostname)]

    def check_scope(self, hostname: str) -> Decision:
        return self._gate.dry_run(hostname)


@contextmanager
def open_core(root: Path, *, create: bool = False, clock: SystemClock | None = None,
              resolver: DnsResolver | None = None) -> Iterator[Core]:
    """Open the data in `root`, alone. Every argument after `create` is for tests: no setting,
    command or variable reaches them."""
    state = StateDir(root)
    if not create and not state.var.is_dir():
        raise NoDataError(f"there is no TaoYan data in {state.root}")
    clock = clock or SystemClock()
    state.prepare()
    state.acquire_lock()
    try:
        with closing(AuditLog(state.audit_path, clock.now)) as audit, closing(Store(state.db_path)) as store:
            yield Core(state, store, audit, clock, resolver or DnsResolver())
    finally:
        state.release_lock()
