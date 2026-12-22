"""Recon without AI: every check once, in a fixed order."""
from __future__ import annotations

from collections.abc import Callable

from taoyan.scope.models import Check, Reason
from taoyan.tools.results import CheckResult
from taoyan.tools.run import Core, Run

FIXED_ORDER = (Check.dns_lookup, Check.url_recon, Check.osint_recon, Check.subdomain_enum)
_ENDS_RUN = frozenset({Reason.stop_file, Reason.not_active, Reason.audit_failed, Reason.internal_error})


def ends_run(result: CheckResult) -> bool:
    """True if the run was stopped. A limit does not count: what is still possible goes on."""
    return result.reason in _ENDS_RUN


def run_fixed(core: Core, run: Run, on_result: Callable[[CheckResult], None]) -> bool:
    """Run the checks that apply and are not done yet, within the limits. False if the run was stopped."""
    done = {r.check for r in run.results}
    for check in FIXED_ORDER:
        if check not in done and run.applies(check) and run.budget.has_check():
            result = core.run_check(run, check)
            on_result(result)
            if ends_run(result):
                return False
    return True
