"""`url_recon`: what a website shows to anyone who visits it."""
from __future__ import annotations

import re
import ssl
from collections.abc import Iterable
from datetime import UTC, datetime
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from taoyan.scope.budget import Budget
from taoyan.scope.hostname import HostnameError, parse_hostname, registered_domain
from taoyan.scope.models import Reason
from taoyan.tools.exchange import REDIRECTS
from taoyan.tools.results import (
    CertificateFact,
    CookieFact,
    PageFact,
    ToolOutcome,
    UntrustedText,
    UrlData,
    clean,
    plain,
)
from taoyan.tools.site_client import Fetched, SiteClient

_HSTS = "strict-transport-security"
_CSP = "content-security-policy"
_SECURITY_HEADERS = (_HSTS, _CSP, "x-content-type-options", "x-frame-options", "referrer-policy",
                     "permissions-policy")
_KEPT_HEADERS = (*_SECURITY_HEADERS, "server", "x-powered-by", "content-type", "via", "access-control-allow-origin")
_ROBOTS, _SITEMAP, _SECURITY_TXT = "/robots.txt", "/sitemap.xml", "/.well-known/security.txt"
_LOC = re.compile(r"<loc>\s*([^<\s]{1,2000})\s*</loc>", re.IGNORECASE)
_DISALLOW = re.compile(r"^[ \t]*disallow[ \t]*:[ \t]*([^\s#]+)", re.IGNORECASE | re.MULTILINE)
_CONTACT = re.compile(r"^[ \t]*contact[ \t]*:[ \t]*\S", re.IGNORECASE | re.MULTILINE)
_MAX_PATHS, _MAX_PATH_LENGTH, _MAX_DISALLOWED, _MAX_COOKIES, _MAX_NAMES = 50, 200, 100, 30, 100
# These end the whole check. Any other refusal of a redirect only ends that redirect.
_ENDS_CHECK = frozenset({Reason.stop_file, Reason.not_active, Reason.budget_spent, Reason.audit_failed,
                         Reason.internal_error})


class _Refused(Exception):
    def __init__(self, fetched: Fetched) -> None:
        self.decision = fetched.refused


def url_recon(client: SiteClient, run_id: str, hostname: str, path: str | None, budget: Budget,
              earlier: UrlData | None = None) -> ToolOutcome:
    """The home page over https and http and three well-known files, or one page if `path` is given.
    `earlier` is this run's first result: it says which scheme works and what robots.txt disallows."""
    visit = _Visit(client, run_id, hostname, budget)
    try:
        if path is None:
            visit.home()
        else:
            visit.page(path, earlier)
    except _Refused as e:
        return ToolOutcome("refused", e.decision.detail, visit.data() if visit.pages else None,
                           reason=e.decision.reason)
    data = visit.data()
    if not any(p.status for p in data.pages):
        return ToolOutcome("failed", f"the site did not answer: {data.pages[0].error}", data)
    return ToolOutcome("ok", "", data, visit.known_paths(), visit.candidates())


class _Visit:
    def __init__(self, client: SiteClient, run_id: str, hostname: str, budget: Budget) -> None:
        self._client, self._run_id, self._hostname, self._budget = client, run_id, hostname, budget
        self._base = f"https://{hostname}"
        self._links: list[str] = []         # paths, in the order found
        self._certificate: dict | None = None
        self._disallowed: list[str] = []
        self._sitemap = self._security_txt = False
        self._blocked: list[str] = []
        self.pages: list[PageFact] = []

    # --- requests ---

    def home(self) -> None:
        secure = self._open(f"https://{self._hostname}/")
        insecure = self._open(f"http://{self._hostname}/", known=[f"https://{self._hostname}/"])
        if not secure:
            if not insecure:
                return
            self._base = f"http://{self._hostname}"
        robots = self._file(_ROBOTS)
        self._disallowed = _DISALLOW.findall(robots)[:_MAX_DISALLOWED]
        locations = [unescape(x) for x in _LOC.findall(self._file(_SITEMAP))]
        self._sitemap = bool(locations)
        self._add_links("", [x for x in locations if "://" in x])
        self._security_txt = _CONTACT.search(self._file(_SECURITY_TXT)) is not None

    def page(self, path: str, earlier: UrlData | None) -> None:
        if earlier is not None:
            self._base = earlier.base
            self._disallowed = [d.value for d in earlier.robots_disallowed]
        self._open(self._base + path)

    def _open(self, url: str, known: Iterable[str] = ()) -> bool:
        """Visit a page and its redirects. True if the first request was answered."""
        got = self._client.follow(self._run_id, url, self._budget, known=tuple(known))
        for i, fetched in enumerate(got):
            if fetched.refused is not None:
                if i == 0 or fetched.refused.reason in _ENDS_CHECK:
                    raise _Refused(fetched)
                self._note_refused_redirect(fetched)
            else:
                self._note_page(fetched)
        return got[0].status is not None

    def _file(self, path: str) -> str:
        """The text of a well-known file, or "" if there is none. Many single-page apps answer every
        path with their home page and status 200, so HTML never counts."""
        fetched = self._client.fetch(self._run_id, self._base + path, self._budget)
        if fetched.refused is not None:
            raise _Refused(fetched)
        return "" if fetched.status != 200 or _is_html(fetched) else _text(fetched)

    # --- notes ---

    def _note_page(self, f: Fetched) -> None:
        url = _without_query(f.url)
        if f.status is None:
            self.pages.append(PageFact(url=url, error=f.error, address=str(f.address)))
            return
        if self._certificate is None and urlsplit(f.url).hostname == self._hostname:
            self._certificate = f.certificate
        html = _Html()
        if _is_html(f):
            html.read(_text(f))
            self._add_links(f.url, html.links)
        location = f.header("location") if f.status in REDIRECTS else None
        technologies = [t for t in (f.header("server"), f.header("x-powered-by"), html.generator) if t]
        self.pages.append(PageFact(
            url=url, status=f.status, address=str(f.address),
            redirect_to=None if not location else clean(_without_query(_join(f.url, location))),
            headers={name: clean(value) for name in _KEPT_HEADERS if (value := f.header(name)) is not None},
            missing_security_headers=_missing_headers(f), cookies=_cookies(f),
            title=clean(html.title) if html.title else None,
            technologies=[clean(t) for t in technologies], truncated=f.truncated))

    def _note_refused_redirect(self, f: Fetched) -> None:
        self.pages[-1] = self.pages[-1].model_copy(update={"redirect_refused": f.refused.reason})
        if f.refused.reason is Reason.not_registered and f.refused.hostname not in self._blocked:
            self._blocked.append(f.refused.hostname)

    def _add_links(self, page_url: str, links: Iterable[str]) -> None:
        for link in links:
            path = _path_on_site(_join(page_url, link), self._hostname)
            if path is not None and path not in self._links:
                self._links.append(path)

    # --- what was found ---

    def data(self) -> UrlData:
        return UrlData(base=self._base, pages=self.pages, certificate=_certificate(self._certificate),
                       robots_disallowed=[clean(d) for d in self._disallowed], sitemap_found=self._sitemap,
                       security_txt_found=self._security_txt, blocked_redirects=self._blocked)

    def known_paths(self) -> frozenset[str]:
        prefixes = tuple(d.partition("*")[0].rstrip("$") for d in self._disallowed)
        return frozenset([p for p in self._links if not p.startswith(prefixes)][:_MAX_PATHS])

    def candidates(self) -> tuple[tuple[str, str], ...]:
        """Other names in the certificate that belong to the same registered domain."""
        found = []
        domain = registered_domain(self._hostname).name
        for raw in _certificate_names(self._certificate):
            try:
                name = parse_hostname(raw)
            except HostnameError:       # a wildcard, for example
                continue
            if name != self._hostname and (name == domain or name.endswith("." + domain)):
                found.append(("certificate", name))
        return tuple(found)


class _Html(HTMLParser):
    """The first title, the generator and the links. Never fails on broken HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []
        self.generator: str | None = None
        self._title: list[str] = []
        self._in_title = self._title_done = False

    @property
    def title(self) -> str:
        return " ".join("".join(self._title).split())

    def read(self, text: str) -> None:
        try:
            self.feed(text)
            self.close()
        except (AssertionError, ValueError):    # what was found until then still counts
            pass

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "title" and not self._title_done:
            self._in_title = True
        elif tag == "a" and values.get("href") and len(self.links) < 1000:
            self.links.append(values["href"].strip())
        elif tag == "meta" and (values.get("name") or "").lower() == "generator" and self.generator is None:
            self.generator = values.get("content")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self._in_title:
            self._in_title, self._title_done = False, True

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title.append(data)


# --- small readers ---

def _is_html(f: Fetched) -> bool:
    return ("html" in (f.header("content-type") or "").lower()
            or f.body[:200].lstrip().lower().startswith((b"<!doctype html", b"<html")))


def _text(f: Fetched) -> str:
    charset = re.search(r"charset=[\"']?([\w-]+)", f.header("content-type") or "", re.IGNORECASE)
    try:
        return f.body.decode(charset[1] if charset else "utf-8", "replace")
    except (LookupError, ValueError):       # an unknown or unusable charset
        return f.body.decode("utf-8", "replace")


def _join(page_url: str, link: str) -> str:
    try:
        return urljoin(page_url, link)
    except ValueError:
        return ""


def _without_query(url: str) -> str:
    return plain(url.partition("?")[0].partition("#")[0])


def _path_on_site(url: str, hostname: str) -> str | None:
    """The path of a link to another page of the same site, without its query."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    path = parts.path
    if (parts.scheme not in ("http", "https") or parts.netloc.lower() != hostname or path in ("", "/")
            or len(path) > _MAX_PATH_LENGTH or not path.isascii() or not path.isprintable()
            or " " in path or "\\" in path):
        return None
    return path


def _missing_headers(f: Fetched) -> list[str]:
    if not 200 <= f.status < 300:
        return []
    missing = [name for name in _SECURITY_HEADERS if f.header(name) is None]
    if not f.url.startswith("https:") and _HSTS in missing:
        missing.remove(_HSTS)               # browsers ignore it over http
    if "frame-ancestors" in (f.header(_CSP) or "").lower() and "x-frame-options" in missing:
        missing.remove("x-frame-options")
    return missing


def _cookies(f: Fetched) -> list[CookieFact]:
    found = []
    for value in [v for k, v in f.headers if k == "set-cookie"][:_MAX_COOKIES]:
        first, *rest = value.split(";")
        name, equals, _ = first.partition("=")
        if not equals or not name.strip():  # then the text could be the value
            continue
        flags = {k.strip().lower(): v.strip().lower() for k, _, v in (r.partition("=") for r in rest)}
        same_site = flags.get("samesite")
        found.append(CookieFact(name=clean(name.strip()), secure="secure" in flags, http_only="httponly" in flags,
                                same_site=same_site if same_site in ("strict", "lax", "none") else None))
    return found


def _certificate_names(certificate: dict | None) -> list[str]:
    names = (certificate or {}).get("subjectAltName", ())
    return [value for kind, value in names if kind == "DNS"][:_MAX_NAMES]


def _certificate(certificate: dict | None) -> CertificateFact | None:
    if not certificate:
        return None
    issuer = dict(pair for group in certificate.get("issuer", ()) for pair in group)
    ends = datetime.fromtimestamp(ssl.cert_time_to_seconds(certificate["notAfter"]), UTC)
    return CertificateFact(issuer=clean(issuer.get("organizationName") or issuer.get("commonName") or "unknown"),
                           not_after=ends.isoformat(), names=[plain(n) for n in _certificate_names(certificate)])
