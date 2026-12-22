from datetime import timedelta

import pytest

from fakes import NOW
from taoyan.agents.fixed import FIXED_ORDER, run_fixed
from taoyan.scope.models import Check
from taoyan.tools.results import ToolOutcome
from taoyan.tools.run import open_core

HOST = "a.example.com"


@pytest.fixture
def core(tmp_path, clock, resolver):
    with open_core(tmp_path, create=True, clock=clock, resolver=resolver) as c:
        c.add_target(HOST, "I own it", (NOW + timedelta(days=1)).date())
        c.used = []
        for check in Check:
            c._tools[check] = lambda run, params, check=check: c.used.append(check) or ToolOutcome("ok", "")
        yield c


def test_every_check_once_in_order(core):
    shown = []
    assert run_fixed(core, core.start_run(HOST, "none"), shown.append) is True
    assert core.used == [r.check for r in shown] == list(FIXED_ORDER) and set(FIXED_ORDER) == set(Check)


def test_skips_what_was_done(core):
    run = core.start_run(HOST, "groq")
    core.run_check(run, "dns_lookup")
    core.run_check(run, "osint_recon")
    core.used.clear()
    run_fixed(core, run, lambda r: None)
    assert core.used == [Check.url_recon, Check.subdomain_enum]


def test_failed_check_does_not_stop_the_rest(core):
    core._tools[Check.url_recon] = lambda run, params: ToolOutcome("failed", "down")
    assert run_fixed(core, core.start_run(HOST, "none"), lambda r: None) is True
    assert core.used == [Check.dns_lookup, Check.osint_recon, Check.subdomain_enum]


def test_stops_when_the_run_may_not_go_on(core, tmp_path):
    def stop(run, params):
        (tmp_path / "var" / "STOP").touch()
        return ToolOutcome("ok", "")
    core._tools[Check.dns_lookup] = stop
    shown = []
    assert run_fixed(core, core.start_run(HOST, "none"), shown.append) is False
    assert [r.status for r in shown] == ["ok", "refused"] and core.used == []
