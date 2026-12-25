"""The only code that connects to the public lookup services: RDAP and crt.sh.

They are not targets, so this client is separate from the one for the site. It starts only at the two
fixed services, and only RDAP may redirect, because it hands over to the registry of each domain.
"""
from __future__ import annotations

import json
import ssl
from urllib.parse import urljoin, urlsplit

from taoyan.audit.log import AuditLog
from taoyan.scope.address import choose_address
from taoyan.scope.gate import Resolver
from taoyan.scope.hostname import parse_hostname
from taoyan.tools.exchange import REDIRECTS, Answer, Connector, ExchangeError, exchange

_MAX_REDIRECTS = {"rdap.org": 3, "crt.sh": 0}
MAX_BODY = 5_000_000
TIMEOUT = 20.0


class LookupUnavailable(Exception):
    """The service gave no usable answer. The text is fixed and safe to show."""


class LookupClient:
    """The arguments after `audit` are for tests: no setting or command reaches them."""

    def __init__(self, resolver: Resolver, audit: AuditLog, connector: Connector | None = None,
                 ssl_context: ssl.SSLContext | None = None, timeout: float = TIMEOUT) -> None:
        self._resolver = resolver
        self._audit = audit
        self._connector = connector
        self._ssl_context = ssl_context
        self._timeout = timeout

    def get_json(self, run_id: str, url: str) -> object:
        start = urlsplit(url)
        if start.scheme != "https" or start.netloc not in _MAX_REDIRECTS:
            raise ValueError("not a lookup service")
        for _ in range(_MAX_REDIRECTS[start.netloc] + 1):
            answer = self._get(run_id, url)
            if answer.status not in REDIRECTS:
                return _json(answer, start.netloc)
            location = next((v for k, v in answer.headers if k == "location"), "")
            try:
                url = urljoin(url, location)
            except ValueError:
                break
        raise LookupUnavailable("the service redirected somewhere unexpected")

    def _get(self, run_id: str, url: str) -> Answer:
        try:
            parts = urlsplit(url)
            hostname = parse_hostname(parts.netloc)     # also refuses a port or a username
            if parts.scheme != "https":
                raise ValueError("not https")
            address = choose_address(self._resolver.addresses(hostname))
        except Exception:
            raise LookupUnavailable("the service's address could not be used") from None
        try:
            self._audit.append("lookup", run_id, hostname=hostname, address=str(address))
        except Exception:
            raise LookupUnavailable("the audit log could not be written") from None
        try:
            return exchange(url, hostname, address, timeout=self._timeout, max_body=MAX_BODY,
                            connector=self._connector, ssl_context=self._ssl_context)
        except ExchangeError as e:
            raise LookupUnavailable(str(e)) from None


def _json(answer: Answer, service: str) -> object:
    if answer.status == 404 and service == "rdap.org":      # crt.sh answers 404 when it is overloaded
        raise LookupUnavailable("the service has no record")
    if answer.status == 429:
        raise LookupUnavailable("the service is busy; try again later")
    if answer.status != 200:
        raise LookupUnavailable("the service answered with an error")
    if answer.truncated:
        raise LookupUnavailable("the answer is too large")
    try:
        return json.loads(answer.body)
    except (ValueError, RecursionError):
        raise LookupUnavailable("the answer was not valid") from None
