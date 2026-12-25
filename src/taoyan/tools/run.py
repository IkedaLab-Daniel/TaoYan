"""The core: the only way to do anything. Every caller, with or without AI, goes through here."""
from __future__ import annotations

import ssl
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from taoyan.audit.log import AuditLog
from taoyan.scope.budget import Budget
from taoyan.scope.gate import Gate
from taoyan.scope.left_alone import LeftAlone
from taoyan.scope.models import Check, Decision, Denied, Reason, Target
from taoyan.scope.network import NetworkError, NewNetwork, Surroundings
from taoyan.scope.registry import Registry, RegistryError
from taoyan.scope.site import MAX_ADDRESSES, Site, as_network, parse_site
from taoyan.state import StateDir
from taoyan.store.db import Store
from taoyan.tools.browser import open_page
from taoyan.tools.dns import DnsResolver, dns_lookup
from taoyan.tools.exchange import Connector
from taoyan.tools.http import OpenPage, url_recon, why_closed
from taoyan.tools.lookup_client import LookupClient
from taoyan.tools.neighbours import SystemNetwork
from taoyan.tools.results import (
    CheckResult,
    NetworkData,
    Summary,
    SummaryPoint,
    ToolOutcome,
    UrlData,
    load_data,
    plain,
)
from taoyan.tools.scan import Scanner, role_of
from taoyan.tools.site_client import Fetched, SiteClient
from taoyan.tools.subdomains import subdomain_enum
from taoyan.tools.whois import osint_recon

MAX_POINTS = 10
MAX_POINT_TEXT = 500
MAX_PATHS = 50
SCAN_SECONDS = 600
_MAX_CHECK_NAME = 64
NO_MODEL = "none"           # the planner of a run made without AI: its results stay on this computer


class NoDataError(Exception):
    """There is no TaoYan data in this folder."""


class RunClosed(Exception):
    """The run is over."""


@dataclass
class Run:
    id: str
    site: Site
    planner: str
    budget: Budget
    known_paths: set[str] = field(default_factory=set)      # pages the site linked to in this run
    results: list[CheckResult] = field(default_factory=list)
    files: dict[str, Fetched | None] = field(default_factory=dict)      # what pages in the browser got, by URL
    closed: bool = False
    on_check: Callable[[Check, dict], None] = lambda check, params: None    # hears which check begins, and its params

    def applies(self, check: Check) -> bool:
        """The public lookups know nothing about a machine of the owner's own."""
        return check == Check.url_recon or not self.site.local


class Watcher:
    """Hears how a scan goes on. This one does nothing with it."""

    def started(self, name: str) -> None:
        """The network or machine that is scanned."""

    def found(self, result: CheckResult) -> None:
        """A result that was just saved."""

    def progress(self, done: int, total: int, found: int) -> None:
        """Ports of one device, and how many are open so far. A few times a second."""


@dataclass(frozen=True)
class Scanned:
    run: Run                    # closed
    note: str | None
    complete: bool              # False if the scan was stopped before its end


class SystemClock:
    def now(self) -> datetime:
        return datetime.now().astimezone()

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


class Core:
    def __init__(self, state: StateDir, store: Store, audit: AuditLog, clock: SystemClock,
                 resolver: DnsResolver, connector: Connector | None = None,
                 ssl_context: ssl.SSLContext | None = None, browser: OpenPage | None = None,
                 surroundings: Surroundings | None = None) -> None:
        self._browser = browser or open_page
        self._surroundings = surroundings or SystemNetwork()
        self.store = store
        self.audit = audit
        self.registry = Registry(store, clock.now)
        self._clock = clock
        self._state = state
        self._resolver = resolver
        self._gate = Gate(self.registry, resolver, audit, state, clock.now, self._surroundings)
        self._scanner = Scanner(self._gate, self._surroundings, connector)
        lookup = LookupClient(resolver, audit, connector, ssl_context)
        self._site = SiteClient(self._gate, connector, ssl_context, clock.sleep, clock.monotonic)
        self._tools: dict[Check, Callable[[Run, dict], ToolOutcome]] = {
            Check.dns_lookup: lambda run, params: dns_lookup(resolver, run.site.name),
            Check.url_recon: self._url_recon,
            Check.osint_recon: lambda run, params: osint_recon(lookup, run.id, run.site.name),
            Check.subdomain_enum: lambda run, params: subdomain_enum(lookup, run.id, run.site.name),
        }

    def now(self) -> datetime:
        return self._clock.now()

    def stop(self) -> None:
        """From now on this core refuses everything, as with the STOP file. For any thread."""
        self._state.begin_shutdown()

    # --- targets; no agent or MCP tool may be given those that add or remove one ---

    def add_target(self, hostname: str, statement: str, valid_until: date) -> Target:
        name, text, ends = self.registry.check_new(hostname, statement, valid_until)
        # Recorded first: an entry that is not in the log must not exist.
        self.audit.append("target_added", "-", hostname=name, statement=text, valid_until=ends.isoformat())
        return self.registry.add(name, text, valid_until)

    def add_local_target(self, name: str) -> Target:
        name = self.registry.check_new_local(name)
        self.audit.append("target_added", "-", hostname=name, statement="", valid_until=None)
        return self.registry.add_local(name)

    def new_network(self, raw: str) -> NewNetwork:
        """The entry that `add_network` would make for a network that this computer is in."""
        try:
            return self.registry.check_new_network(raw, self._surroundings.links(as_network(raw)))
        except NetworkError as e:
            raise RegistryError(str(e)) from None

    def add_network(self, new: NewNetwork) -> Target:
        if self.new_network(new.name).link != new.link:
            raise RegistryError("the network of this computer changed meanwhile")
        self.audit.append("target_added", "-", hostname=new.name, statement="", valid_until=new.ends.isoformat(),
                          router=new.link.mark)
        return self.registry.add_network(new)

    def remove_target(self, hostname: str) -> Target:
        removed = self.registry.remove(hostname)
        self.audit.append("target_removed", "-", hostname=removed.hostname)
        return removed

    # --- looking without touching ---

    def addresses(self, hostname: str) -> list[str]:
        return [str(ip) for ip in self._resolver.addresses(hostname)]

    def check_scope(self, hostname: str) -> Decision:
        return self._gate.dry_run(hostname)

    def covered(self, name: str) -> bool:
        """Whether an entry for `name`, or for its network, counts here and now."""
        return self._gate.covers(name)

    def counts(self, entry: Target) -> bool:
        """Whether an entry counts now, and for a network also here."""
        return self._gate.counts(entry)

    # --- runs: all that a planner needs, whether it is Groq, Claude or a fixed list ---

    def start_run(self, hostname: str, planner: str, left_alone: LeftAlone = LeftAlone()) -> Run:
        """Open a run for a registered target, or raise Denied. A machine of the owner's own can have a
        port: `localhost:8000`. Whatever leads to a page that is `left_alone`, this run does not ask for it."""
        run_id = uuid4().hex
        decision = self._gate.authorize_run(run_id, hostname)
        if not decision.allowed:
            raise Denied(decision.reason, decision.detail, decision.hostname)
        site = replace(parse_site(hostname), left_alone=left_alone)
        self.store.create_run(run_id, self.registry.entries(site.name)[0].id, str(site), planner, self.now())
        return Run(run_id, site, planner, Budget(self._clock.monotonic))

    def continue_run(self, run: Run) -> None:
        """Open a finished run again, for more checks within what is left of its limits, or raise Denied."""
        if not run.closed:
            raise ValueError("the run is not over")
        decision = self._gate.authorize_run(run.id, str(run.site))
        if not decision.allowed:
            raise Denied(decision.reason, decision.detail, decision.hostname)
        self.store.reopen_run(run.id)
        run.closed = False

    def run_check(self, run: Run, check: str, params: dict | None = None) -> CheckResult:
        """Check the scope, record the decision, run one check and save its result."""
        if run.closed:
            raise RunClosed("the run is over")
        params = {} if params is None else params
        decision = self._gate.authorize_check(run.id, str(run.site), check, params, run.known_paths, run.budget)
        if decision.allowed:
            run.on_check(Check(check), params)
            outcome = self._use_tool(run, Check(check), params)
        else:
            outcome = ToolOutcome("refused", decision.detail, reason=decision.reason)
        room = MAX_PATHS - len(run.known_paths)
        run.known_paths.update(sorted(outcome.known_paths - run.known_paths)[:room])
        return self._save(run, check, params if decision.allowed else {}, outcome)

    def allow_page(self, run: Run, path: str) -> str | None:
        """Let this run open a page that the owner typed, as if the site linked to it. Or say why it stays closed."""
        first = _first_look(run)
        why = "the site did not answer" if first is None else why_closed(first.data, run.site, path)
        if why is None and first.status != "ok":        # it ended before that
            why = "robots.txt could not be read"
        if why is None:
            run.known_paths.add(path)
        return why

    def finish_run(self, run: Run, summary: Summary | None = None, *,
                   status: Literal["completed", "interrupted", "failed"] = "completed",
                   note: str | None = None) -> Summary | None:
        """Close the run. Returns the summary as saved: only points that name real results."""
        if run.closed:
            raise RunClosed("the run is over")
        kept = _supported(summary, {r.number for r in run.results})
        self.audit.append("run_finished", run.id, hostname=str(run.site), status=status)
        self.store.close_run(run.id, status, note, None if kept is None else kept.model_dump_json(), self.now())
        run.closed = True
        return kept

    def scan(self, target: str | None, planner: str, watcher: Watcher) -> Scanned:
        """Scan a registered network or machine from start to end, or raise Denied. None is the registered network
        that this computer is in. Each device is one result, saved as soon as it is done."""
        run_id = uuid4().hex
        decision = self._gate.authorize_scan(run_id, self.here() if target is None else target)
        if not decision.allowed:
            raise Denied(decision.reason, decision.detail, decision.hostname)
        name = decision.hostname
        entries = self.registry.entries(name)
        entry = next((t for t in entries if self.counts(t)), entries[0])
        self.store.create_run(run_id, entry.id, name, planner, self.now())
        # Each device of a network is contacted twice at most: to find it, and to look at it.
        run = Run(run_id, Site(name), planner, Budget(self._clock.monotonic, 2 * MAX_ADDRESSES, 0, SCAN_SECONDS))
        watcher.started(name)
        with run.budget.running():
            problem, left = self._scan(run, name, watcher)
        limit = problem is not None and problem.reason is Reason.budget_spent
        note = None if problem is None else f"stopped early: {problem.detail}"
        if limit:
            missing = f"{left} device{'' if left == 1 else 's'} {'was' if left == 1 else 'were'} not looked at"
            note = f"reached {run.budget.reached()}; {missing if left else 'not everything was tried'}"
        complete = problem is None or limit
        self.finish_run(run, status="completed" if complete else "interrupted", note=note)
        return Scanned(run, note, complete)

    def _scan(self, run: Run, name: str, watcher: Watcher) -> tuple[ToolOutcome | None, int]:
        """Why it ended early, if it did, and how many devices were not looked at."""
        def do(check: str, params: dict, work: Callable[[], ToolOutcome]) -> ToolOutcome:
            try:
                outcome = work()
            except Exception:
                outcome = ToolOutcome("failed", "the scan met an unexpected problem")
            watcher.found(self._save(run, check, params, outcome))
            return outcome
        if as_network(name) is None:
            done = do("scan_ports", {"address": name}, lambda: self._scanner.look(
                run.id, name, name, role_of(name), run.budget, watcher.progress))
            return (None if done.status == "ok" else done), 0
        found = do("find_devices", {}, lambda: self._scanner.find(run.id, name, run.budget))
        devices = found.data.devices if isinstance(found.data, NetworkData) else []
        if found.status != "ok":
            return found, len(devices)
        for i, device in enumerate(devices):
            done = do("scan_ports", {"address": device.address}, lambda: self._scanner.look(
                run.id, name, device.address, device.role, run.budget))
            if done.reason is not None:
                return done, len(devices) - i - (done.data is not None)
        return None, 0

    def here(self) -> str:
        """The registered network that this computer is in. If none is, the one that could be registered."""
        here = list(dict.fromkeys(t.hostname for t in self.registry.all() if as_network(t.hostname) and self.counts(t)))
        if len(here) > 1:
            raise Denied(Reason.params_invalid, "this computer is in more than one registered network; name one of them: "
                         + ", ".join(here))
        if here:
            return here[0]
        try:
            links = self._surroundings.links()      # asks no router: its name is enough to say what can be registered
        except NetworkError as e:
            raise Denied(Reason.wrong_network, str(e)) from None
        if not links:
            raise Denied(Reason.wrong_network, "this computer is not connected to a network now")
        return links[0].name

    def saved_results(self, run_id: str) -> list[CheckResult]:
        return [CheckResult(number=r.number, check=r.check, status=r.status, detail=r.detail,
                            data=load_data(r.data_json) if r.data_json else None)
                for r in self.store.results(run_id)]

    def _use_tool(self, run: Run, check: Check, params: dict) -> ToolOutcome:
        if not run.applies(check):
            return ToolOutcome("unavailable", "only for public sites")
        try:
            with run.budget.running():
                return self._tools[check](run, params)
        except Exception:
            return ToolOutcome("failed", "the check stopped because of an unexpected problem")

    def _url_recon(self, run: Run, params: dict) -> ToolOutcome:
        first = _first_look(run)
        return url_recon(self._site, run.id, run.site, params.get("path"), run.budget, first and first.data,
                         self._browser, run.files)

    def _save(self, run: Run, check: object, params: dict, outcome: ToolOutcome) -> CheckResult:
        """`params` is empty for a refused check: those can be anything, and the audit log has them."""
        name = plain(check, _MAX_CHECK_NAME) if isinstance(check, str) else "?"
        data = None if outcome.data is None else outcome.data.model_dump_json()
        detail = outcome.detail if outcome.reason is None else f"{outcome.reason.value}: {outcome.detail}"
        number = self.store.add_result(run.id, name, params, outcome.status, detail, data, self.now())
        for source, hostname in outcome.candidates:
            self.store.add_candidates(run.id, source, [hostname])
        result = CheckResult(number=number, check=name, status=outcome.status, detail=detail, data=outcome.data,
                             reason=outcome.reason)
        run.results.append(result)
        return result


def _first_look(run: Run) -> CheckResult | None:
    """It shows which scheme works and what robots.txt says."""
    return next((r for r in run.results if isinstance(r.data, UrlData)), None)


def _supported(summary: Summary | None, numbers: set[int]) -> Summary | None:
    points = []
    for p in summary.points if summary is not None else ():
        named = sorted(numbers & set(p.results))
        text = plain(p.text, MAX_POINT_TEXT).strip()
        if named and text:
            points.append(SummaryPoint(text=text, results=named))
    return Summary(points=points[:MAX_POINTS]) if points else None


@contextmanager
def open_core(root: Path, *, create: bool = False, clock: SystemClock | None = None,
              resolver: DnsResolver | None = None, connector: Connector | None = None,
              ssl_context: ssl.SSLContext | None = None, browser: OpenPage | None = None,
              surroundings: Surroundings | None = None) -> Iterator[Core]:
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
            # The lock is held, so a run that is still open was left by a crash.
            store.interrupt_open_runs(clock.now())
            try:
                yield Core(state, store, audit, clock, resolver or DnsResolver(), connector, ssl_context, browser,
                           surroundings)
            finally:
                store.interrupt_open_runs(clock.now())
    finally:
        state.release_lock()
