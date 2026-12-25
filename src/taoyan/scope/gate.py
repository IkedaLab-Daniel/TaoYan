"""The single decision point: ordered checks, first failure refuses, every outcome is audited.

Nothing here lets a request through on doubt. Any exception during a check is a refusal, and so is a
decision that could not be recorded.
"""
from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import replace
from datetime import datetime
from ipaddress import IPv4Network, ip_address
from typing import Any, Protocol

from taoyan.audit.log import AuditLog
from taoyan.scope.address import choose_address
from taoyan.scope.budget import Budget, Files
from taoyan.scope.hostname import HostnameError
from taoyan.scope.models import Check, Decision, Denied, IPAddress, Reason, Target
from taoyan.scope.network import Link, NetworkError, Surroundings, links_of
from taoyan.scope.registry import Registry
from taoyan.scope.site import LOCALHOST, LOOPBACK, PRINTERS, Site, UrlError, as_network, parse_site, site_of
from taoyan.scope.url import without_secrets
from taoyan.state import StateDir

_MAX_SHOWN = 256


class ResolveError(Exception):
    """The name could not be looked up. The text is fixed and safe to show."""


class Resolver(Protocol):
    def addresses(self, hostname: str) -> list[IPAddress]:
        """Every address of `hostname`, or ResolveError."""


def _shown(value: object) -> str:
    """Bounded text of an untrusted value, for the audit log."""
    text = value if type(value) is str else f"<{type(value).__name__}>"
    return text[:_MAX_SHOWN]


def _shown_params(params: object) -> dict[str, str] | str:
    if type(params) is not dict or len(params) > 4:
        return _shown(params)
    return {_shown(k): _shown(v) for k, v in params.items()}


def _shown_url(url: object) -> str:
    return _shown(without_secrets(url) if type(url) is str else url)


class Gate:
    def __init__(self, registry: Registry, resolver: Resolver, audit: AuditLog, state: StateDir,
                 clock: Callable[[], datetime], surroundings: Surroundings) -> None:
        self._registry = registry
        self._resolver = resolver
        self._audit = audit
        self._state = state
        self._clock = clock
        self._surroundings = surroundings

    # --- public ---

    def authorize_run(self, run_id: str, hostname: object) -> Decision:
        def checks() -> Decision:
            site = self._active_site(hostname)
            return _allow(site.name, port=site.port)
        return self._decide("run", run_id, hostname, checks, {})

    def authorize_check(self, run_id: str, hostname: object, check: object, params: object,
                        known_paths: Collection[str], budget: Budget) -> Decision:
        def checks() -> Decision:
            name = self._active_site(hostname).name
            _check_params(check, params, known_paths)
            if not budget.has_check():
                raise Denied(Reason.budget_spent, "this run has used all its checks or time")
            return _allow(name)
        return self._decide("check", run_id, hostname, checks,
                            {"check": _shown(check), "params": _shown_params(params)}, budget.take_check)

    def authorize_request(self, run_id: str, url: object, budget: Budget | Files,
                          site: Site | None = None) -> Decision:
        """Decide one web request of a run that maps `site`, without the pages that are left alone. An allow gives the only
        addresses and the port it may connect to. Without a `site`, no machine of the owner's own is allowed."""
        def checks() -> Decision:
            self._check_stop()
            there = _site_of(url)
            _check_place(there, url, site)
            if site is not None and site.left_alone.covers(url):
                raise Denied(Reason.left_alone, "you asked to leave this page alone")
            self._check_target(there.name)
            _check_port(there)
            if not budget.has_request():
                raise Denied(Reason.budget_spent, "this run has used all its requests or time")
            return _allow(there.name, self._addresses(there), there.port)
        return self._decide("request", run_id, "", checks, {"url": _shown_url(url)}, budget.take_request)

    def authorize_scan(self, run_id: str, target: object) -> Decision:
        """Decide whether a network or machine of the owner's own may be scanned."""
        def checks() -> Decision:
            self._check_stop()
            name = _scannable(target)
            self._check_target(name)
            return _allow(name)
        return self._decide("run", run_id, target, checks, {"scan": True})

    def authorize_device(self, run_id: str, target: str, name: str, ports: str, budget: Budget) -> Decision:
        """Decide about one device in a scan of `target`, before it is contacted. An allow gives the only
        addresses that it may be contacted at."""
        def checks() -> Decision:
            self._check_stop()
            self._check_target(name, target)
            if not budget.has_check():
                raise Denied(Reason.budget_spent, "this scan has used all its time")
            return _allow(target, self._addresses(Site(name)))
        return self._decide("device", run_id, target, checks, {"device": name, "ports": ports}, budget.take_check)

    def stopped(self, target: str, name: str, budget: Budget) -> Denied | None:
        """Why a scan of `target` that looks at the device `name` has to end now. None if it may go on. Only the
        end of a scan is recorded, not that it goes on."""
        try:
            self._check_stop()
            self._check_target(name, target)
            if not budget.in_time():
                raise Denied(Reason.budget_spent, "this scan has used all its time")
        except Denied as e:
            return e
        except Exception:
            return Denied(Reason.internal_error, "internal error")
        return None

    def dry_run(self, hostname: object) -> Decision:
        """What a request to `hostname` would be told. Grants nothing."""
        def checks() -> Decision:
            network = _network(hostname)
            if network is not None:
                self._check_stop()
                self._check_target(network)
                return _allow(network)
            site = self._active_site(hostname)
            return _allow(site.name, self._addresses(site), site.port)
        return self._decide(None, "-", hostname, checks, {})

    def covers(self, name: str) -> bool:
        """Whether an entry for `name`, or for a network that it is in, counts here and now. Grants nothing."""
        try:
            self._check_target(name)
        except Exception:
            return False
        return True

    def counts(self, entry: Target) -> bool:
        """Whether this entry counts here and now. Grants nothing."""
        if entry.revoked_at is not None:
            return False
        try:
            self._check_entry(entry, entry.hostname)
        except Exception:
            return False
        return True

    def links(self, network: str) -> list[Link]:
        """Those that lead into a registered network, by the entries that count here and now."""
        found = []
        for entry in self._registry.entries(network):
            if entry.active(self._clock()):
                try:
                    found += links_of(entry, self._surroundings.links(network))
                except Denied:
                    continue
        return found

    # --- checks ---

    def _check_stop(self) -> None:
        if self._state.stop_requested() is not False:
            raise Denied(Reason.stop_file, "it was stopped" if self._state.shutting_down else "the STOP file exists")

    def _active_site(self, raw: object) -> Site:
        """Steps 1 to 3: no STOP file, an exact registered name, inside its dates."""
        self._check_stop()
        try:
            site = parse_site(raw)
        except HostnameError as e:
            raise Denied(Reason.hostname_invalid, str(e)) from None
        self._check_target(site.name)
        _check_port(site)
        return site

    def _check_target(self, name: str, target: str | None = None) -> None:
        """Whether an entry allows `name` now. In a scan of a network `target`, only the entry for that counts."""
        entries = self._registry.entries(target or name)
        if not entries:
            what = "network" if as_network(name) else "exact name"
            raise Denied(Reason.not_registered, f"this {what} is not registered", name)
        problems = []
        for entry in entries:       # the same numbers can be registered at two places
            try:
                self._check_entry(entry, name)
            except Denied as e:
                problems.append(e)
            else:
                return
        raise problems[0]

    def _check_entry(self, entry: Target, name: str) -> None:
        """Whether `entry` allows `name` now. For a network this also depends on where this computer is."""
        network = as_network(entry.hostname)
        if not entry.active(self._clock()):
            raise Denied(Reason.not_active, "the authorization is not valid at this time" if network is None else
                         f"the permission for {network} has ended; to give it again: taoyan target add {network}", name)
        if network is None:
            return
        try:
            links = links_of(entry, self._surroundings.links(network))
        except NetworkError as e:
            raise Denied(Reason.wrong_network, str(e), name) from None
        if name == network:
            return
        ip, whole = ip_address(name), IPv4Network(network)
        if ip not in whole or ip in (whole.network_address, whole.broadcast_address):
            raise Denied(Reason.address_refused, "that is not the address of a device in the network", name)
        if self._surroundings.source(ip) not in {x.address for x in links}:
            raise Denied(Reason.wrong_network, "a connection to it would leave that network; a VPN or a second "
                         "network may use the same numbers", name)

    def _addresses(self, site: Site) -> tuple[IPAddress, ...]:
        """Where to connect. The owner's own machines are never looked up, so DNS cannot move them."""
        if site.local:
            if site.name != LOCALHOST:
                return (ip_address(site.name),)
            return tuple(sorted(LOOPBACK, key=lambda ip: str(ip) != site.spelling))     # the written one first
        try:
            found = self._resolver.addresses(site.name)
        except ResolveError as e:
            raise Denied(Reason.resolve_failed, str(e)) from None
        return (choose_address(found),)

    # --- outcome ---

    def _decide(self, kind: str | None, run_id: str, hostname: object, checks: Callable[[], Decision],
                fields: dict[str, Any], take: Callable[[], None] | None = None) -> Decision:
        try:
            decision = checks()
        except Denied as e:
            decision = Decision(False, e.reason, e.detail, e.hostname)
        except Exception:
            decision = Decision(False, Reason.internal_error, "internal error", "")
        if decision.port is not None:
            fields = {**fields, "port": decision.port}
        event = "dry_run" if kind is None else f"{kind}_{'allowed' if decision.allowed else 'denied'}"
        try:
            self._audit.append(
                event, run_id, hostname=decision.hostname or _shown(hostname), reason=decision.reason.value,
                detail=decision.detail, address=", ".join(map(str, decision.addresses)) or None, **fields)
            if decision.allowed and take is not None:
                take()
        except Exception:
            return replace(decision, allowed=False, reason=Reason.audit_failed,
                           detail="the audit log could not be written", addresses=(), port=None)
        return decision


def _allow(hostname: str, addresses: tuple[IPAddress, ...] = (), port: int | None = None) -> Decision:
    return Decision(True, Reason.ok, "allowed", hostname, addresses, port)


def _network(raw: object) -> str | None:
    try:
        return as_network(raw)
    except HostnameError as e:
        raise Denied(Reason.hostname_invalid, str(e)) from None


def _scannable(raw: object) -> str:
    network = _network(raw)
    if network is not None:
        return network
    try:
        site = parse_site(raw)
    except HostnameError as e:
        raise Denied(Reason.hostname_invalid, str(e)) from None
    if not site.local:
        raise Denied(Reason.params_invalid, "only machines and networks of your own are scanned, such as 192.168.254.20")
    if site.port is not None:
        raise Denied(Reason.params_invalid, f"a scan looks at every port; use {site.name}, or for this port: "
                     f"taoyan recon {site}")
    return site.name


def _site_of(url: object) -> Site:
    try:
        return site_of(url)
    except UrlError as e:
        raise Denied(Reason.params_invalid, str(e)) from None
    except HostnameError as e:
        raise Denied(Reason.hostname_invalid, str(e)) from None


def _check_place(there: Site, url: str, site: Site | None) -> None:
    """A run may not leave its place when a machine of the owner's own is involved. Otherwise a public
    site could lead it to a service on this computer, and the answer would go to the AI provider."""
    if site is not None and site.local:
        if not site.covers(url):
            raise Denied(Reason.outside_run, "a run of your own machine stays on that machine and port")
    elif there.local:
        raise Denied(Reason.outside_run, "a public site may not lead to a machine of your own")
    elif not Site(there.name).covers(url):
        raise Denied(Reason.params_invalid, "a public site is only visited on its standard ports")


def _check_port(site: Site) -> None:
    """Also a web request can come out of a printer as pages. This computer itself is none."""
    if site.local and site.name != LOCALHOST and site.port in PRINTERS:
        raise Denied(Reason.params_invalid, f"port {site.port} is for printers, which may print whatever they receive",
                     site.name)


def _check_params(check: object, params: object, known_paths: Collection[str]) -> None:
    if type(check) is not str and type(check) is not Check or check not in set(Check):
        raise Denied(Reason.check_unknown, "there is no such check")
    if type(params) is not dict:
        raise Denied(Reason.params_invalid, "the parameters are not valid for this check")
    if not params:
        return
    path = params.get("path")
    if check != Check.url_recon or set(params) != {"path"} or type(path) is not str:
        raise Denied(Reason.params_invalid, "the parameters are not valid for this check")
    if path not in known_paths:
        raise Denied(Reason.params_invalid, "the site did not link to that page in this run")
