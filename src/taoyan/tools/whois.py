"""`osint_recon`: public registration data of the domain, over RDAP, the successor of WHOIS."""
from __future__ import annotations

from collections.abc import Iterator

from taoyan.scope.hostname import registered_domain
from taoyan.tools.lookup_client import LookupClient, LookupUnavailable
from taoyan.tools.results import OsintData, ToolOutcome, UntrustedText, clean

_MAX_ITEMS = 20


def osint_recon(client: LookupClient, run_id: str, hostname: str) -> ToolOutcome:
    """Looks up the registered domain above `hostname`. Never keeps details of people."""
    domain = registered_domain(hostname)
    if domain.shared_platform:
        return ToolOutcome("unavailable", "a name on a shared platform has no registration of its own")
    try:
        answer = client.get_json(run_id, f"https://rdap.org/domain/{domain.name}")
    except LookupUnavailable as e:
        return ToolOutcome("unavailable", f"registration data: {e}")
    if not isinstance(answer, dict):
        return ToolOutcome("unavailable", "registration data: the answer was not valid")
    events = {e["eventAction"]: e.get("eventDate") for e in _dicts(answer.get("events"))
              if isinstance(e.get("eventAction"), str)}
    return ToolOutcome("ok", "", OsintData(
        domain=domain.name, registrar=_text(_registrar(answer)), created=_text(events.get("registration")),
        updated=_text(events.get("last changed")), expires=_text(events.get("expiration")),
        name_servers=[clean(n["ldhName"].lower()) for n in _dicts(answer.get("nameservers"))
                      if isinstance(n.get("ldhName"), str)][:_MAX_ITEMS],
        statuses=[clean(s) for s in _list(answer.get("status")) if isinstance(s, str)][:_MAX_ITEMS]))


def _list(value: object) -> list:
    return value if isinstance(value, list) else []


def _dicts(value: object) -> Iterator[dict]:
    return (x for x in _list(value) if isinstance(x, dict))


def _text(value: object) -> UntrustedText | None:
    return clean(value) if isinstance(value, str) and value else None


def _registrar(answer: dict) -> object:
    """The registrar's company name: the `fn` field of its card, and nothing else from it."""
    for entity in _dicts(answer.get("entities")):
        if "registrar" in _list(entity.get("roles")):
            for part in _list(entity.get("vcardArray"))[1:]:
                for item in _list(part):
                    if isinstance(item, list) and len(item) >= 4 and item[0] == "fn":
                        return item[3]
    return None
