"""Recon without AI: every check once in a fixed order, then a few linked pages."""
from __future__ import annotations

from collections.abc import Callable
from urllib.parse import urlsplit

from taoyan.scope.models import Check, Reason
from taoyan.tools.results import CheckResult, UrlData
from taoyan.tools.run import Core, Run

FIXED_ORDER = (Check.dns_lookup, Check.url_recon, Check.osint_recon, Check.subdomain_enum)
MAX_PAGES = 5
_ENDS_RUN = frozenset({Reason.stop_file, Reason.not_active, Reason.audit_failed, Reason.internal_error})


def ends_run(result: CheckResult) -> bool:
    """True if the run was stopped. A limit does not count: what is still possible goes on."""
    return result.reason in _ENDS_RUN


def visited(run: Run) -> set[str]:
    """The paths that this run opened."""
    return {urlsplit(p.url).path for r in run.results if isinstance(r.data, UrlData) for p in r.data.pages}


def unvisited(run: Run) -> list[str]:
    """The linked pages that this run has not opened yet, those with the shortest paths first."""
    return sorted(run.known_paths - visited(run), key=lambda p: (p.count("/"), len(p), p))


def run_baseline(core: Core, run: Run, on_result: Callable[[CheckResult], None]) -> bool:
    """Run the checks that apply and are not done yet, within the limits. A check that ended because the run was
    stopped is not done. False if the run was stopped now."""
    done = {r.check for r in run.results if not ends_run(r)}
    for check in FIXED_ORDER:
        if check not in done and run.applies(check) and run.budget.has_check():
            result = core.run_check(run, check)
            on_result(result)
            if ends_run(result):
                return False
    return True


def run_fixed(core: Core, run: Run, on_result: Callable[[CheckResult], None], pages: bool = True) -> bool:
    """The baseline, and then up to five linked pages, unless these are to stay closed. False if the run was stopped."""
    if not run_baseline(core, run, on_result):
        return False
    tried: set[str] = set()
    while pages and len(tried) < MAX_PAGES and run.budget.has_check() and run.budget.has_request():
        path = next((p for p in unvisited(run) if p not in tried), None)
        if path is None:
            break
        tried.add(path)
        result = core.run_check(run, Check.url_recon, {"path": path})
        on_result(result)
        if ends_run(result):
            return False
    return True
