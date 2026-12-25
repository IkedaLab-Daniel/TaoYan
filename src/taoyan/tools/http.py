"""`url_recon`: what a website shows to anyone who visits it."""
from __future__ import annotations

import re
import ssl
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html import unescape
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

from taoyan.scope.budget import Budget
from taoyan.scope.hostname import HostnameError, parse_hostname, registered_domain
from taoyan.scope.models import Reason
from taoyan.scope.network import ALLOW_IT
from taoyan.scope.site import LOCALHOST, Site
from taoyan.scope.url import without_secrets
from taoyan.tools.browser import Asked, BrowserError, Given, open_page
from taoyan.tools.exchange import NO_CONNECTION, REDIRECTS
from taoyan.tools.rendering import PageFiles
from taoyan.tools.results import (
    CertificateFact,
    CookieFact,
    FieldFact,
    FormFact,
    PageFact,
    ToolOutcome,
    UntrustedText,
    UrlData,
    clean,
    plain,
)
from taoyan.tools.robots import Rules, rules_for_us
from taoyan.tools.site_client import Fetched, SiteClient

_HSTS = "strict-transport-security"
_CSP = "content-security-policy"
_SECURITY_HEADERS = (_HSTS, _CSP, "x-content-type-options", "x-frame-options", "referrer-policy",
                     "permissions-policy")
_KEPT_HEADERS = (*_SECURITY_HEADERS, "server", "x-powered-by", "content-type", "via", "access-control-allow-origin")
_ROBOTS, _SITEMAP, _SECURITY_TXT = "/robots.txt", "/sitemap.xml", "/.well-known/security.txt"
_LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[\s*)?([^<\s\]]{1,2000})\s*(?:\]\]>\s*)?</loc>", re.IGNORECASE)
_CONTACT = re.compile(r"^[ \t]*contact[ \t]*:[ \t]*\S", re.IGNORECASE | re.MULTILINE)
_MAX_PATHS, _MAX_PATH_LENGTH, _MAX_RULES, _MAX_COOKIES, _MAX_NAMES = 50, 200, 100, 30, 100
_MAX_FILE_HOPS = 3
_DJANGO = re.compile(r"Django Version:|in\s+your\s+Django\s+settings\s+file")       # on its error page if DEBUG is on
_DJANGO_SHARES_AT = "https://dpaste.com/"
_TAG = re.compile(r"<[a-zA-Z/!?]")
_MAX_FORMS, _MAX_FIELDS = 10, 30
_INPUT_TYPES = frozenset("""button checkbox color date datetime-local email file hidden image month number password
                            radio range reset search submit tel text time url week""".split())
_SCRIPT_TYPES = frozenset({"", "module", "text/javascript", "application/javascript"})     # others are data
_BUTTONS = frozenset({"button", "image", "reset", "submit"})
# These end the whole check. Any other refusal of a redirect only ends that redirect.
_ENDS_CHECK = frozenset({Reason.stop_file, Reason.not_active, Reason.budget_spent, Reason.audit_failed,
                         Reason.internal_error})


# Opens a page: `browser.open_page`, or a stand-in for tests.
OpenPage = Callable[[str, Callable[[Asked], Given | None]], str]


class _Refused(Exception):
    def __init__(self, fetched: Fetched) -> None:
        self.decision = fetched.refused


def url_recon(client: SiteClient, run_id: str, site: Site, path: str | None, budget: Budget,
              earlier: UrlData | None = None, browser: OpenPage = open_page,
              files: dict[str, Fetched | None] | None = None) -> ToolOutcome:
    """The home page and three well-known files, or one page if `path` is given. The home page is asked
    for over https and http, or on a given port over the one that it speaks.
    `earlier` is this run's first result: it says which scheme works and what robots.txt disallows.
    A page with scripts is then opened in `browser`. `files` are those that its pages got in this run."""
    visit = _Visit(client, run_id, site, budget, browser, {} if files is None else files)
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
        hint = f"; if it uses another port, add the port, such as {Site(site.name, 8000)}" if (
            site.local and site.port is None) else ""
        if site.local and site.name != LOCALHOST and data.pages[0].error == NO_CONNECTION:
            hint += f". If it is running: macOS may also keep local devices from TaoYan: {ALLOW_IT}"
        return ToolOutcome("failed", f"the site did not answer: {data.pages[0].error}{hint}", data)
    return ToolOutcome("ok", "", data, visit.known_paths(), visit.candidates())


def why_closed(data: UrlData, site: Site, path: str) -> str | None:
    """Why a page of the site that the owner typed may not be opened, or None. `data` is the run's first result."""
    if not any(p.status for p in data.pages):
        return "the site did not answer"
    if (path.startswith("//") or not path.startswith("/") or _path_on_site(data.base + path, site) != path
            or any(unquote(name) in (".", "..") for name in path.split("/"))):      # the site may take these for another path
        return "it is not a page of this site"
    if site.left_alone.covers(data.base + path):
        return "you asked to leave it alone"
    if data.closed:
        return "robots.txt could not be read"
    rules = Rules([d.value for d in data.robots_disallowed], [a.value for a in data.robots_allowed])
    return None if rules.allow(data.base + path) else "robots.txt disallows it"


class _Visit:
    def __init__(self, client: SiteClient, run_id: str, site: Site, budget: Budget, browser: OpenPage,
                 files: dict[str, Fetched | None]) -> None:
        self._client, self._run_id, self._site, self._budget = client, run_id, site, budget
        self._browser, self._files = browser, files
        self._with_scripts: list[tuple[PageFact, Fetched]] = []
        self._base = site.origin("https")
        self._links: list[str] = []         # paths, in the order found
        self._certificate: dict | None = None
        self._set_robots([], [])
        self._sitemap = self._security_txt = False
        self._absent: list[str] = []
        self._unread: list[str] = []
        self._blocked: list[str] = []
        self.pages: list[PageFact] = []

    # --- requests ---

    def home(self) -> None:
        if not (self._both_schemes() if self._site.port is None else self._one_port()):
            return
        self._set_robots(*rules_for_us(self._file(_ROBOTS) or ""))
        sitemap = self._file(_SITEMAP)
        locations = [unescape(x) for x in _LOC.findall(sitemap or "")]
        self._sitemap = bool(locations)
        self._add_links("", [x for x in locations if "://" in x])
        security_txt = self._file(_SECURITY_TXT)
        self._security_txt = _CONTACT.search(security_txt or "") is not None
        for path, text, understood in ((_SITEMAP, sitemap, self._sitemap),
                                       (_SECURITY_TXT, security_txt, self._security_txt)):
            if text is not None and not understood:
                self._unread.append(_file_name(path))
        self._show_in_browser()

    def _both_schemes(self) -> bool:
        home = self._site.origin("https") + "/"
        secure = self._open(home)
        insecure = self._open(self._site.origin("http") + "/", lambda url: url == home)
        if insecure and not secure:
            self._base = self._site.origin("http")
        return secure or insecure

    def _one_port(self) -> bool:
        """One port speaks http or https. A server that is asked in the wrong one gives an error or a 400."""
        first, other = ("https", "http") if self._site.port in (443, 8443) else ("http", "https")
        self._base = self._site.origin(first)
        answered = self._open(self._base + "/")
        if self.pages[0].error == NO_CONNECTION or self.pages[0].status not in (None, 400):
            if any(p.status and p.url.startswith(other + ":") and self._site.covers(p.url) for p in self.pages):
                self._base = self._site.origin(other)       # it sent us there, so ask there from now on
            return answered
        wrong = len(self.pages)
        if self._open(self._site.origin(other) + "/"):
            self._base = self._site.origin(other)
            del self.pages[:wrong]
            return True
        return answered

    def page(self, path: str, earlier: UrlData | None) -> None:
        if earlier is not None:
            self._base = earlier.base
            self._set_robots([d.value for d in earlier.robots_disallowed], [a.value for a in earlier.robots_allowed])
        self._open(self._base + path, self._is_disallowed)
        self._show_in_browser()

    def _set_robots(self, disallowed: list[str], allowed: list[str]) -> None:
        self._disallowed, self._allowed = disallowed[:_MAX_RULES], allowed[:_MAX_RULES]
        self._rules = Rules(self._disallowed, self._allowed)

    def _is_disallowed(self, url: str) -> bool:
        """robots.txt of this site asks visitors like TaoYan not to open this page."""
        return self._site.covers(url) and not self._rules.allow(url)

    def _is_closed(self) -> bool:
        """As `UrlData.closed`."""
        return _file_name(_ROBOTS) in self._unread and not self._site.local

    def _open(self, url: str, stop_at: Callable[[str], bool] = lambda url: False) -> bool:
        """Visit a page and its redirects. True if the first request was answered."""
        got = self._client.follow(self._run_id, url, self._budget, stop_at=stop_at, site=self._site)
        for i, fetched in enumerate(got):
            if fetched.refused is not None:
                if i == 0 or fetched.refused.reason in _ENDS_CHECK:
                    raise _Refused(fetched)
                self._note_refused_redirect(fetched)
            else:
                self._note_page(fetched)
        return got[0].status is not None

    def _file(self, path: str) -> str | None:
        """The text of a well-known file. None, and a note, if it is absent or could not be read. Many
        single-page apps answer every path with their home page and status 200, so HTML is not a file."""
        got = self._client.follow(self._run_id, self._base + path, self._budget, _MAX_FILE_HOPS, site=self._site)
        last = got[-1]
        if last.refused is not None:
            if last.refused.reason in _ENDS_CHECK or (len(got) == 1 and last.refused.reason is not Reason.left_alone):
                raise _Refused(last)
            self._note_blocked(last)
        elif last.status == 200 and not _is_html(last) and last.body.strip():
            return _text(last)
        packed = last.status == 200 and not last.body and last.header("content-encoding")
        absent = last.status == 200 and not packed or last.status in range(400, 500) and last.status != 429
        (self._absent if absent else self._unread).append(_file_name(path))
        return None

    # --- the browser ---

    def _show_in_browser(self) -> None:
        """Add what the last page with scripts shows after they have run."""
        if not self._with_scripts:
            return
        scheme = urlsplit(self._base).scheme        # the site may answer on both
        preferred = [p for p in self._with_scripts if urlsplit(p[1].url).scheme == scheme]
        fact, fetched = (preferred or self._with_scripts)[-1]
        files = PageFiles(fetched, self._site, self._page_file)
        seen: dict[str, object] = {}
        try:
            shown = self._browser(fetched.url, files)
        except BrowserError as e:
            seen["browser"] = files.fact(str(e))
        else:
            html = _Html()
            html.read(shown)
            self._add_links(fetched.url, [*html.links, *files.moves])
            seen = {"browser": files.fact(), "title": clean(html.title) if html.title else fact.title,
                    "forms": _together(fact.forms, [self._form(fetched.url, form) for form in html.forms])}
        self.pages[next(i for i, p in enumerate(self.pages) if p is fact)] = fact.model_copy(update=seen)

    def _page_file(self, url: str) -> Fetched | None:
        """A file of this site that the page in the browser needs. None if it cannot be had."""
        if url not in self._files:
            self._files[url] = self._fetch_file(url)
        return self._files[url]

    def _fetch_file(self, url: str) -> Fetched | None:
        def leads_away(to: str) -> bool:
            return not self._site.covers(to) or self._is_disallowed(to)
        if self._is_disallowed(url) or self._is_closed():
            return None
        last = self._client.follow(self._run_id, url, self._budget, stop_at=leads_away, site=self._site,
                                   files=True)[-1]
        if last.refused is not None and last.refused.reason in _ENDS_CHECK - {Reason.budget_spent}:
            raise _Refused(last)
        return None if last.status is None or last.status in REDIRECTS or last.truncated else last

    # --- notes ---

    def _note_page(self, f: Fetched) -> None:
        url = plain(without_secrets(f.url))
        if f.status is None:
            self.pages.append(PageFact(url=url, error=f.error, address=str(f.address)))
            return
        if self._certificate is None and self._site.covers(f.url):
            self._certificate = f.certificate
        html, debug = _Html(), None
        if _is_html(f):
            html.read(text := _text(f))
            self._add_links(f.url, html.links)
            if f.status >= 400 and _DJANGO.search(text):
                debug = "Django"
                html.forms = [form for form in html.forms if form.action != _DJANGO_SHARES_AT]
        location = f.header("location") if f.status in REDIRECTS else None
        target = _join(f.url, location) if location else ""
        opens = html.scripts and f.status in range(200, 300) and not f.truncated and self._site.covers(f.url)
        self.pages.append(PageFact(
            url=url, status=f.status, address=str(f.address),
            redirect_to=clean(without_secrets(target)) if location else None,
            redirect_disallowed=self._is_disallowed(target),
            headers={name: clean(value) for name in _KEPT_HEADERS if (value := f.header(name)) is not None},
            missing_security_headers=_missing_headers(f), cookies=_cookies(f),
            title=clean(html.title) if html.title else None, forms=[self._form(f.url, form) for form in html.forms],
            technologies=_technologies(f, html), truncated=f.truncated, debug=debug))
        if opens:
            self._with_scripts.append((self.pages[-1], f))

    def _form(self, page_url: str, form: _Form) -> FormFact:
        target = _join(page_url, form.action)
        scheme = urlsplit(target).scheme            # in lower case, however the page writes it
        if not target:
            target = "not a valid address"
        elif scheme not in ("http", "https", "mailto"):         # the rest is code or content, which can hold values
            target = "a script" if scheme == "javascript" else f"a {scheme}: address"
        target = without_secrets(target)
        return FormFact(action=clean(target), method=form.method, fields=form.fields,
                        elsewhere=scheme in ("http", "https") and not self._site.covers(target))

    def _note_refused_redirect(self, f: Fetched) -> None:
        self.pages[-1] = self.pages[-1].model_copy(update={"redirect_refused": f.refused.reason})
        self._note_blocked(f)

    def _note_blocked(self, f: Fetched) -> None:
        if f.refused.reason is Reason.not_registered and f.refused.hostname not in self._blocked:
            self._blocked.append(f.refused.hostname)

    def _add_links(self, page_url: str, links: Iterable[str]) -> None:
        for link in links:
            path = _path_on_site(_join(page_url, link), self._site)
            if path is not None and path not in self._links:
                self._links.append(path)

    # --- what was found ---

    def data(self) -> UrlData:
        return UrlData(base=self._base, pages=self.pages, certificate=_certificate(self._certificate),
                       robots_disallowed=[clean(d) for d in self._disallowed],
                       robots_allowed=[clean(a) for a in self._allowed], sitemap_found=self._sitemap,
                       security_txt_found=self._security_txt, absent_files=self._absent, unread_files=self._unread,
                       blocked_redirects=self._blocked, links=[clean(p) for p in self._links[:_MAX_PATHS]])

    def known_paths(self) -> frozenset[str]:
        """The pages that may be visited next: none of a public site if its robots.txt could not be read."""
        if self._is_closed():
            return frozenset()
        return frozenset([p for p in self._links if self._rules.allow(self._base + p)
                          and not self._site.left_alone.covers(self._base + p)][:_MAX_PATHS])

    def candidates(self) -> tuple[tuple[str, str], ...]:
        """Other names in the certificate that belong to the same registered domain."""
        if self._site.local:
            return ()
        found = []
        domain = registered_domain(self._site.name).name
        for raw in _certificate_names(self._certificate):
            try:
                name = parse_hostname(raw)
            except HostnameError:       # a wildcard, for example
                continue
            if name != self._site.name and (name == domain or name.endswith("." + domain)):
                found.append(("certificate", name))
        return tuple(found)


@dataclass
class _Form:
    action: str
    method: str
    fields: list[FieldFact] = field(default_factory=list)


class _Html(HTMLParser):
    """The first title, the generator, the links and the forms. Never fails on broken HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []
        self.forms: list[_Form] = []
        self._form: _Form | None = None
        self.scripts = False
        self.generator: str | None = None
        self._title: list[str] = []
        self._in_title = self._title_done = False

    @property
    def title(self) -> str:
        """Up to the first tag: if the title is not closed, the page goes on in it, with the values of its fields."""
        return " ".join(_TAG.split("".join(self._title), maxsplit=1)[0].split())

    def read(self, text: str) -> None:
        try:
            self.feed(text)
            self.close()
        except (AssertionError, ValueError):    # what was found until then still counts
            pass

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # Up to the first tag: if a quote is not closed, the page goes on in the attribute, as in the title.
        values = {name: value and _TAG.split(value, maxsplit=1)[0] for name, value in attrs}
        if tag == "title" and not self._title_done:
            self._in_title = True
        elif tag == "a" and values.get("href") and len(self.links) < 1000:
            self.links.append(values["href"].strip())
        elif tag == "script" and (values.get("type") or "").strip().lower() in _SCRIPT_TYPES:
            self.scripts = True
        elif tag == "meta" and (values.get("name") or "").lower() == "generator" and self.generator is None:
            self.generator = values.get("content")
        elif tag == "form" and self._form is None and len(self.forms) < _MAX_FORMS:     # a form in a form is ignored
            method = (values.get("method") or "").strip().lower()
            self._form = _Form((values.get("action") or "").strip(), method if method in ("post", "dialog") else "get")
            self.forms.append(self._form)
        elif tag in ("input", "select", "textarea", "button") and self._form is not None:
            self._add_field(tag, values)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "form":                   # browsers ignore the slash, so its fields still follow
            self.handle_starttag(tag, attrs)
        else:
            super().handle_startendtag(tag, attrs)

    def _add_field(self, tag: str, values: dict[str, str | None]) -> None:
        kind = (values.get("type") or "").strip().lower()
        kind = tag if tag != "input" else kind if kind in _INPUT_TYPES else "text"
        name = (values.get("name") or values.get("id") or "").strip()
        if len(self._form.fields) < _MAX_FIELDS and (kind not in _BUTTONS or values.get("name")):
            self._form.fields.append(FieldFact(name=clean(name), type=kind))

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self._in_title:
            self._in_title, self._title_done = False, True
        elif tag == "form":
            self._form = None

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title.append(data)


def _together(served: list[FormFact], shown: list[FormFact]) -> list[FormFact]:
    """The forms that the server sent and those that the scripts built. A form that they changed is one form.
    The browser itself moves fields out of a form that starts in a table, so one with fewer fields is not new."""
    def in_any(form: FormFact, others: list[FormFact]) -> bool:
        return any((form.action, form.method) == (other.action, other.method)
                   and all(f in other.fields for f in form.fields) for other in others)
    built = [form.model_copy(update={"scripted": True}) for form in shown if not in_any(form, served)]
    return ([form for form in served if not in_any(form, built)] + built)[:_MAX_FORMS]


# --- small readers ---

def front(f: Fetched) -> tuple[UntrustedText | None, list[UntrustedText]]:
    """What a home page says about itself: its title and its technology."""
    html = _Html()
    if _is_html(f):
        html.read(_text(f))
    return clean(html.title) if html.title else None, _technologies(f, html)


def _technologies(f: Fetched, html: _Html) -> list[UntrustedText]:
    return [clean(t) for t in (f.header("server"), f.header("x-powered-by"), html.generator) if t]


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
        joined = urljoin(page_url, link)
        urlsplit(joined)
        return joined
    except ValueError:
        return ""


def _file_name(path: str) -> str:
    return path.rpartition("/")[2]


def _path_on_site(url: str, site: Site) -> str | None:
    """The path of a link to another page of the same site, without its query."""
    try:
        parts = urlsplit(url)._replace(query="", fragment="")
    except ValueError:
        return None
    path = parts.path
    if (not site.covers(parts.geturl()) or path in ("", "/") or len(path) > _MAX_PATH_LENGTH or not path.isascii()):
        return None                         # `covers` also refuses spaces, backslashes and control characters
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
