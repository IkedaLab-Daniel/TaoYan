"""`subdomain_enum`: names below the hostname in public certificate logs. Contacts only crt.sh."""
from __future__ import annotations

from taoyan.scope.hostname import HostnameError, parse_hostname
from taoyan.tools.lookup_client import LookupClient, LookupUnavailable
from taoyan.tools.results import SubdomainData, ToolOutcome

MAX_NAMES = 500


def subdomain_enum(client: LookupClient, run_id: str, hostname: str) -> ToolOutcome:
    try:
        answer = client.get_json(run_id, f"https://crt.sh/?q=%25.{hostname}&output=json")
    except LookupUnavailable as e:
        return ToolOutcome("unavailable", f"certificate logs: {e}")
    if not isinstance(answer, list):
        return ToolOutcome("unavailable", "certificate logs: the answer was not valid")
    listed = {name for entry in answer if isinstance(entry, dict)
              for text in (entry.get("common_name"), entry.get("name_value")) if isinstance(text, str)
              for name in text.split("\n")}
    found = sorted({name for raw in listed if (name := _below(raw, hostname)) is not None})
    kept = found[:MAX_NAMES]
    return ToolOutcome("ok", "", SubdomainData(names=kept, total=len(found), truncated=len(kept) < len(found)),
                       candidates=tuple(("crt.sh", name) for name in kept))


def _below(raw: str, hostname: str) -> str | None:
    """A valid name below `hostname`, or None: for a wildcard, the host itself or any other domain."""
    if not raw.lower().endswith("." + hostname):
        return None
    try:
        return parse_hostname(raw)
    except HostnameError:
        return None
