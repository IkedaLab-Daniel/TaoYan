"""The single decision point: ordered checks, first failure refuses, every outcome is audited.

Nothing here lets a request through on doubt. Any exception during a check is a refusal, and so is a
decision that could not be recorded.
"""
from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import replace
from datetime import datetime
from typing import Any, Protocol
from urllib.parse import urlsplit

from taoyan.audit.log import AuditLog
from taoyan.scope.address import choose_address
from taoyan.scope.budget import Budget
from taoyan.scope.hostname import HostnameError, parse_hostname
from taoyan.scope.models import Check, Decision, Denied, IPAddress, Reason
from taoyan.scope.registry import Registry
from taoyan.state import StateDir

_PORTS = {"http": 80, "https": 443}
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
    """Without its query and fragment, which can hold secrets."""
    return _shown(url).split("?")[0].split("#")[0]


class Gate:
    def __init__(self, registry: Registry, resolver: Resolver, audit: AuditLog, state: StateDir,
                 clock: Callable[[], datetime]) -> None:
        self._registry = registry
        self._resolver = resolver
        self._audit = audit
        self._state = state
        self._clock = clock

    # --- public ---

    def authorize_run(self, run_id: str, hostname: object) -> Decision:
        def checks() -> Decision:
            return _allow(self._active_target(hostname))
        return self._decide("run", run_id, hostname, checks, {})

    def authorize_check(self, run_id: str, hostname: object, check: object, params: object,
                        known_paths: Collection[str], budget: Budget) -> Decision:
        def checks() -> Decision:
            name = self._active_target(hostname)
            _check_params(check, params, known_paths)
            if not budget.has_check():
                raise Denied(Reason.budget_spent, "this run has used all its checks or time")
            return _allow(name)
        return self._decide("check", run_id, hostname, checks,
                            {"check": _shown(check), "params": _shown_params(params)}, budget.take_check)

    def authorize_request(self, run_id: str, url: object, budget: Budget) -> Decision:
        """Decide one web request. An allow gives the only address it may connect to."""
        def checks() -> Decision:
            self._check_stop()
            name = self._active_target(_host_of(url))
            if not budget.has_request():
                raise Denied(Reason.budget_spent, "this run has used all its requests or time")
            return _allow(name, self._address(name))
        return self._decide("request", run_id, "", checks, {"url": _shown_url(url)}, budget.take_request)

    def dry_run(self, hostname: object) -> Decision:
        """What a request to `hostname` would be told. Grants nothing."""
        def checks() -> Decision:
            name = self._active_target(hostname)
            return _allow(name, self._address(name))
        return self._decide(None, "-", hostname, checks, {})

    # --- checks ---

    def _check_stop(self) -> None:
        if self._state.stop_requested() is not False:
            raise Denied(Reason.stop_file, "the STOP file exists")

    def _active_target(self, hostname: object) -> str:
        """Steps 1 to 3: no STOP file, an exact registered name, inside its dates."""
        self._check_stop()
        try:
            name = parse_hostname(hostname)
        except HostnameError:
            raise Denied(Reason.hostname_invalid, "not a valid public hostname") from None
        target = self._registry.find(name)
        if target is None:
            raise _NotRegistered(name)
        if not target.valid_from <= self._clock() < target.valid_until:
            raise Denied(Reason.not_active, "the authorization is not valid at this time")
        return name

    def _address(self, name: str) -> IPAddress:
        try:
            found = self._resolver.addresses(name)
        except ResolveError as e:
            raise Denied(Reason.resolve_failed, str(e)) from None
        return choose_address(found)

    # --- outcome ---

    def _decide(self, kind: str | None, run_id: str, hostname: object, checks: Callable[[], Decision],
                fields: dict[str, Any], take: Callable[[], None] | None = None) -> Decision:
        try:
            decision = checks()
        except _NotRegistered as e:
            decision = Decision(False, e.reason, e.detail, e.hostname)
        except Denied as e:
            decision = Decision(False, e.reason, e.detail, "")
        except Exception:
            decision = Decision(False, Reason.internal_error, "internal error", "")
        event = "dry_run" if kind is None else f"{kind}_{'allowed' if decision.allowed else 'denied'}"
        try:
            self._audit.append(
                event, run_id, hostname=decision.hostname or _shown(hostname), reason=decision.reason.value,
                detail=decision.detail, address=None if decision.address is None else str(decision.address), **fields)
            if decision.allowed and take is not None:
                take()
        except Exception:
            return replace(decision, allowed=False, reason=Reason.audit_failed,
                           detail="the audit log could not be written", address=None)
        return decision


class _NotRegistered(Denied):
    """Carries the valid name, so that the caller can suggest registering it."""

    def __init__(self, hostname: str) -> None:
        super().__init__(Reason.not_registered, "this exact hostname is not registered")
        self.hostname = hostname


def _allow(hostname: str, address: IPAddress | None = None) -> Decision:
    return Decision(True, Reason.ok, "allowed", hostname, address)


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


def _host_of(url: object) -> str:
    """The hostname of a plain http or https URL on its standard port."""
    problem = Denied(Reason.params_invalid, "only plain http and https addresses on standard ports are allowed")
    if type(url) is not str or not url.isprintable() or " " in url or "\\" in url:
        raise problem
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise problem from None
    if parts.scheme not in _PORTS or "@" in parts.netloc or port not in (None, _PORTS[parts.scheme]):
        raise problem
    return parts.hostname or ""
