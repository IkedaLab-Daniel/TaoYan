"""Typed, length-limited results. Text that came from outside is marked untrusted."""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from taoyan.scope.models import Reason

MAX_TEXT = 256
_INPUT_BOUND = 4096
NO_PLAYWRIGHT, NO_CHROME = "Playwright is not installed", "Chrome is not installed"
_STRIPPED = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})

Status = Literal["ok", "unavailable", "refused", "failed"]


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class UntrustedText(_Strict):
    value: str = Field(max_length=MAX_TEXT)
    untrusted: Literal[True] = True


def plain(raw: str, limit: int = MAX_TEXT) -> str:
    """`raw` without control, invisible or direction-changing characters, cut to `limit`."""
    return "".join(c for c in raw[:_INPUT_BOUND] if unicodedata.category(c) not in _STRIPPED)[:limit]


def clean(raw: str) -> UntrustedText:
    return UntrustedText(value=plain(raw))


class DnsData(_Strict):
    kind: Literal["dns"] = "dns"
    host: dict[str, list[UntrustedText]]
    zone_name: str | None               # None for a name on a shared platform
    zone: dict[str, list[UntrustedText]]


class CookieFact(_Strict):
    """A cookie's name and flags. Its value is never kept."""
    name: UntrustedText
    secure: bool
    http_only: bool
    same_site: Literal["strict", "lax", "none"] | None


class CertificateFact(_Strict):
    issuer: UntrustedText
    not_after: str
    names: list[str]


class FieldFact(_Strict):
    """A form field. Its value is never kept: hidden fields often hold tokens."""
    name: UntrustedText                 # empty if the page gives it no name
    type: str                           # one of a fixed list


class FormFact(_Strict):
    action: UntrustedText               # where it sends to, without the query
    elsewhere: bool                     # to another site, machine or port
    method: Literal["get", "post", "dialog"]
    fields: list[FieldFact]
    scripted: bool = False              # not in the HTML of the server: a script built or changed it

    def line(self) -> str:
        """`POST to /save: msg (text)`"""
        to = f"{self.action.value}, another site" if self.elsewhere else self.path
        fields = ", ".join(f"{f.name.value or 'no name'} ({f.type})" for f in self.fields)
        built = ", built by a script" if self.scripted else ""
        return f"{self.method.upper()} to {to}: {fields or 'no fields'}{built}"

    @property
    def path(self) -> str:
        try:
            parts = urlsplit(self.action.value)
        except ValueError:
            return self.action.value
        return (parts.path or "/") if parts.scheme in ("http", "https") else self.action.value


class BrowserFact(_Strict):
    """What happened when the page was opened in the browser."""
    files: int                          # scripts and data of this site that it got
    missing: int                        # the same, but not given: a limit, robots.txt or an error
    sends: int                          # times it tried to send something, which is never allowed
    elsewhere: list[str]                # other sites whose files it did not get
    problem: str | None = None          # why nothing was seen


class PageFact(_Strict):
    """One request. URLs have no query, because it can hold secrets."""
    url: str
    status: int | None = None
    error: str | None = None
    address: str | None = None
    redirect_to: UntrustedText | None = None
    redirect_refused: Reason | None = None      # why the scope check did not allow the redirect
    redirect_disallowed: bool = False           # not followed because of robots.txt
    headers: dict[str, UntrustedText] = {}
    missing_security_headers: list[str] = []
    cookies: list[CookieFact] = []
    title: UntrustedText | None = None
    technologies: list[UntrustedText] = []
    forms: list[FormFact] = []
    browser: BrowserFact | None = None          # None if it has no scripts
    truncated: bool = False


class UrlData(_Strict):
    kind: Literal["url"] = "url"
    base: str                           # the scheme and hostname that answered
    pages: list[PageFact]
    certificate: CertificateFact | None = None
    robots_disallowed: list[UntrustedText] = []     # only rules that apply to TaoYan
    robots_allowed: list[UntrustedText] = []
    sitemap_found: bool = False
    security_txt_found: bool = False
    absent_files: list[str] = []
    unread_files: list[str] = []        # they may exist, but gave no usable answer
    blocked_redirects: list[str] = []   # valid hostnames that are not registered
    links: list[UntrustedText] = []     # paths of this site that were linked to, opened or not


class OsintData(_Strict):
    """Registration of the domain. No names or contact details of people."""
    kind: Literal["osint"] = "osint"
    domain: str
    registrar: UntrustedText | None
    created: UntrustedText | None
    updated: UntrustedText | None
    expires: UntrustedText | None
    name_servers: list[UntrustedText]
    statuses: list[UntrustedText]


class SubdomainData(_Strict):
    kind: Literal["subdomains"] = "subdomains"
    names: list[str]
    total: int
    truncated: bool


Data = Annotated[DnsData | UrlData | OsintData | SubdomainData, Field(discriminator="kind")]


_DATA = TypeAdapter(Data)


def load_data(text: str) -> Data:
    """The typed data of a saved result."""
    return _DATA.validate_json(text)


class CheckResult(_Strict):
    number: int
    check: str
    status: Status
    detail: str
    data: Data | None = None
    reason: Reason | None = None        # why it was refused


@dataclass(frozen=True)
class ToolOutcome:
    """What a tool gives back. `candidates` are (source, hostname) and are never contacted."""
    status: Status
    detail: str
    data: Data | None = None
    known_paths: frozenset[str] = frozenset()
    candidates: tuple[tuple[str, str], ...] = ()
    reason: Reason | None = None        # set when the scope check refused


class SummaryPoint(_Strict):
    text: str = Field(description="One observation, in one or two plain sentences.")
    results: list[int] = Field(description="Numbers of the results that support it.")


class Summary(_Strict):
    points: list[SummaryPoint] = Field(description="At most 10 observations, most important first.")
