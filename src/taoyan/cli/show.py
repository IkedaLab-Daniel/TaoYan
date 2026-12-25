"""Showing past runs. Text from a site is printed as plain text, never as markup."""
from __future__ import annotations

import json
import shlex
from collections.abc import Iterable, Iterator
from urllib.parse import urlsplit

import typer

from taoyan.cli.common import USAGE, fail, opened
from taoyan.cli.look import PLAIN, Report, choose
from taoyan.scope.hostname import HostnameError
from taoyan.scope.models import Reason
from taoyan.scope.site import Site, as_network, parse_site, site_of
from taoyan.store.db import ResultRow, RunRow
from taoyan.tools.results import (
    NO_CHROME,
    NO_PLAYWRIGHT,
    Data,
    DeviceData,
    DnsData,
    NetworkData,
    OsintData,
    PageFact,
    SubdomainData,
    Summary,
    UntrustedText,
    UrlData,
    load_data,
)
from taoyan.tools.run import Core

_MAX_SHOWN = 30
_INSTALL = {NO_PLAYWRIGHT: "pip install -r requirements-browser.lock", NO_CHROME: "playwright install chromium"}
_FILES = {"/robots.txt", "/sitemap.xml", "/.well-known/security.txt"}      # looked at in every run


def runs(name: str = typer.Argument(None, help="Only runs of this site, machine or network.")) -> None:
    """List past runs, newest first."""
    try:
        network = as_network(name)
        site = None if name is None or network else parse_site(name)
    except HostnameError as e:
        fail(str(e), USAGE)
    with opened() as core:
        rows = (core.store.runs(network, network) if site is None
                else core.store.runs(str(site), site.name if site.port is None else None))
    for r in rows:
        typer.echo(f"{r.started_at:%Y-%m-%d %H:%M}  {r.id}  {r.status:<11}  {r.planner:<5}  {r.hostname}")
    if not rows:
        typer.echo("No runs yet.")


def show(run_id: str = typer.Argument(help="The run's id, or the start of it."),
         as_json: bool = typer.Option(False, "--json", help="Everything that was saved, as JSON."),
         plain: bool = PLAIN) -> None:
    """Show what one run found."""
    with opened() as core:
        matches = [r for r in core.store.runs() if run_id and r.id.startswith(run_id)]
        if len(matches) != 1:
            fail("more than one run starts with that id" if matches else "there is no such run")
        found = _as_json(core, matches[0]) if as_json else report_of(core, matches[0].id)
    # Not before the data is free again: whoever reads this can wait for long, such as `less`.
    if isinstance(found, str):
        typer.echo(found)
    else:
        choose(plain).report(found)


def _as_json(core: Core, run: RunRow) -> str:
    return json.dumps({
        "id": run.id, "hostname": run.hostname, "planner": run.planner, "status": run.status, "note": run.note,
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "summary": json.loads(run.summary_json) if run.summary_json else None,
        "results": [{"number": r.number, "check": r.check, "params": r.params, "status": r.status,
                     "detail": r.detail, "data": json.loads(r.data_json) if r.data_json else None}
                    for r in core.store.results(run.id)],
        "candidates": [{"hostname": c.hostname, "source": c.source} for c in core.store.candidates(run.id)],
    }, indent=2)


def report_of(core: Core, run_id: str) -> Report:
    """All that was saved of a run."""
    run = core.store.run(run_id)
    results = [(r, load_data(r.data_json) if r.data_json else None) for r in core.store.results(run_id)]
    blocks = [list(_result(r, data)) for r, data in results if not isinstance(data, (NetworkData, DeviceData))]
    if left := _not_opened([d for _, d in results if isinstance(d, UrlData)]):
        more = f" and {len(left) - _MAX_SHOWN} more" if len(left) > _MAX_SHOWN else ""
        blocks.append([f"Linked pages that were not opened: {', '.join(left[:_MAX_SHOWN])}{more}"])
    blocks.append(browser_notes(data for _, data in results))
    if found := core.store.candidates(run_id):
        blocks.append(["Other hostnames found, not contacted. Add one only if it is yours: taoyan target add NAME",
                       *(f"  {c.hostname}  ({c.source})" for c in found)])
    if run.summary_json:
        blocks.append(summary_lines(Summary.model_validate_json(run.summary_json)))
    head = [f"{run.started_at:%Y-%m-%d %H:%M}  {run.status}", *([f"Note: {run.note}"] if run.note else [])]
    devices = [data for _, data in results if isinstance(data, (NetworkData, DeviceData))]
    return Report(run.id, run.hostname, head, devices, blocks, len(results))


def summary_lines(summary: Summary) -> list[str]:
    return ["AI-written summary. Check it against the numbered results.",
            *(f"  - {p.text} [{', '.join(map(str, p.results))}]" for p in summary.points)]


def closed_notes(results: Iterable[Data | None]) -> list[str]:
    """Why a recon ended at the home page, for a report that does not show each result."""
    return ["Linked pages were not opened, because robots.txt could not be read."] if any(
        isinstance(d, UrlData) and d.closed for d in results) else []


def debug_notes(results: Iterable[Data | None]) -> list[str]:
    """Pages that show an error to every visitor as only the developer should see it."""
    return [f"{urlsplit(p.url).path}: {p.debug_note()}" for d in results if isinstance(d, UrlData) for p in d.pages if p.debug]


def browser_notes(results: Iterable[Data | None]) -> list[str]:
    """What the scripts of the pages may have shown to a visitor, but not to TaoYan."""
    pages = [(urlsplit(p.url).path or "/", p.browser) for d in results if isinstance(d, UrlData)
             for p in d.pages if p.browser]
    notes = [f"Some pages build their content with scripts. Those did not run, because {problem}. "
             f"To see it too: .venv/bin/{command}"
             for problem, command in _INSTALL.items() if any(b.problem == problem for _, b in pages)]
    elsewhere = list(dict.fromkeys(name for _, b in pages for name in b.elsewhere))
    if elsewhere:
        notes.append(f"Files of other sites were not loaded, so parts of a page can be missing: {', '.join(elsewhere)}")
    for path, b in pages:
        if b.problem and b.problem not in _INSTALL:
            notes.append(f"{path}: its scripts gave no result, because {b.problem}.")
        elif b.missing:
            notes.append(f"{path}: {b.missing} of its files were not loaded (a limit, robots.txt or an error), so "
                         "parts can be missing.")
        if b.sends:
            notes.append(f"{path} tried to send something when it opened. TaoYan does not allow that.")
    return notes


def _not_opened(results: list[UrlData]) -> list[str]:
    opened = _FILES | {urlsplit(p.url).path for d in results for p in d.pages}
    return [path for path in dict.fromkeys(x.value for d in results for x in d.links) if path not in opened]


def _result(r: ResultRow, data: Data | None) -> Iterator[str]:
    about = r.params.get("path") or r.params.get("address")
    page = f" {about}" if about else ""
    yield f"[{r.number}] {r.check}{page}: {r.status}" + (f" ({r.detail})" if r.detail else "")
    if isinstance(data, DnsData):
        yield from _dns(data)
    elif isinstance(data, UrlData):
        yield from _url(data)
    elif isinstance(data, OsintData):
        yield from _osint(data)
    elif isinstance(data, SubdomainData):
        yield f"    {data.total} names below this one" + (f", first {len(data.names)} kept" if data.truncated else "")


def _osint(data: OsintData) -> Iterator[str]:
    for label, value in (("registrar", data.registrar), ("created", data.created), ("updated", data.updated),
                         ("expires", data.expires)):
        if value:
            yield f"    {label}: {value.value}"
    if data.name_servers:
        yield f"    name servers: {_joined(data.name_servers)}"
    if data.statuses:
        yield f"    status: {_joined(data.statuses)}"


def _dns(data: DnsData) -> Iterator[str]:
    for kind, records in data.host.items():
        yield f"    {kind:<6} {_joined(records)}"
    if data.zone:
        yield f"    {data.zone_name}:"
        for kind, records in data.zone.items():
            yield f"      {kind:<4} {_joined(records)}"


def _there(url: str) -> Site | None:
    try:
        return site_of(url)
    except HostnameError:
        return None


def _url(data: UrlData) -> Iterator[str]:
    here = _there(data.base)
    for page in data.pages:
        yield from _page(page)
    if data.certificate:
        c = data.certificate
        yield f"    certificate: from {c.issuer.value}, valid until {c.not_after[:10]}, for {', '.join(c.names)}"
    elif here and here.local and data.base.startswith("https:"):
        yield "    certificate: not checked, because this is a machine of your own"
    if data.robots_disallowed:
        yield f"    robots.txt disallows: {_joined(data.robots_disallowed)}"
    files = [name for name, found in (("sitemap.xml", data.sitemap_found),
                                      ("security.txt", data.security_txt_found)) if found]
    if files:
        yield f"    also found: {', '.join(files)}"
    if data.absent_files:
        yield f"    not published: {', '.join(data.absent_files)}"
    if data.unread_files:
        yield (f"    could not be read: {', '.join(data.unread_files)}"
               + (". Without robots.txt, no linked pages are visited" if data.closed else ""))
    for host in data.blocked_redirects:
        yield f"    It redirects to {host}, which is not registered. If it is yours: taoyan target add {host}"
    others = {there.name for p in data.pages if (there := _there(p.url))} - {here.name if here else None}
    for host in sorted(others):
        yield f"    It redirects to {host}, which has its own entry. To map that site: taoyan recon {host}"
    if here and here.local:
        away = {there for p in data.pages if p.redirect_refused is Reason.outside_run
                and (there := _there(p.redirect_to.value))}
        for name in sorted(str(there if there.local else there.name) for there in away):
            yield f"    It redirects to {name}. To map that: taoyan recon {shlex.quote(name)}"


def _why_refused(p: PageFact) -> str | None:
    if p.redirect_disallowed:
        return "robots.txt disallows it"
    if p.redirect_refused is Reason.left_alone:
        return "you asked to leave it alone"
    if p.redirect_refused is Reason.outside_run:
        here = _there(p.url)
        return ("it leads away from this machine and port" if here and here.local
                else "a public site may not lead to a machine of your own")
    return p.redirect_refused and p.redirect_refused.value


def _page(p: PageFact) -> Iterator[str]:
    yield f"    {p.url}  {p.error if p.status is None else p.status}" + (f"  {p.title.value}" if p.title else "")
    if p.redirect_to:
        why = _why_refused(p)
        refused = f"  (not followed: {why})" if why else ""
        yield f"      redirects to {p.redirect_to.value}{refused}"
    if p.debug:
        yield f"      {p.debug_note()}"
    if p.technologies:
        yield f"      technology: {_joined(p.technologies)}"
    if p.missing_security_headers:
        yield f"      missing security headers: {', '.join(p.missing_security_headers)}"
    for c in p.cookies:
        flags = [name for name, on in (("Secure", c.secure), ("HttpOnly", c.http_only),
                                       (f"SameSite={c.same_site}", c.same_site)) if on]
        yield f"      cookie {c.name.value}: {', '.join(flags) or 'no protection flags'}"
    if p.browser and not p.browser.problem:
        yield f"      opened in a browser, with {p.browser.files} of its files"
    for form in p.forms:
        yield f"      form: {form.line()}"


def _joined(texts: list[UntrustedText]) -> str:
    return ", ".join(t.value for t in texts)
