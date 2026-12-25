from datetime import timedelta

import pytest

from fakes import NOW
from taoyan.agents.fixed import FIXED_ORDER, run_baseline, run_fixed
from taoyan.scope.models import Check, Reason
from taoyan.tools.results import ToolOutcome
from taoyan.tools.run import open_core
from web_server import Page, redirect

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


def test_lookups_go_on_when_the_requests_are_used_up(core):
    def last_request(run, params):
        while run.budget.has_request():
            run.budget.take_request()
        return ToolOutcome("refused", "used up", reason=Reason.budget_spent)
    core._tools[Check.url_recon] = last_request
    assert run_fixed(core, core.start_run(HOST, "none"), lambda r: None) is True
    assert core.used == [Check.dns_lookup, Check.osint_recon, Check.subdomain_enum]


def test_time_limit_is_not_a_stop(core, clock):
    core._tools[Check.url_recon] = lambda run, params: clock.sleep(400) or ToolOutcome("ok", "")
    shown = []
    assert run_fixed(core, core.start_run(HOST, "none"), shown.append) is True
    assert [r.check for r in shown] == ["dns_lookup", "url_recon"]


def test_stops_when_the_authorization_ends_mid_run(core, clock):
    core._tools[Check.dns_lookup] = lambda run, params: setattr(clock, "elapsed", 3 * 86400) or ToolOutcome("ok", "")
    core._gate._clock = clock.now
    run = core.start_run(HOST, "none")
    run.budget._limits = 12, 20, float("inf")     # so that only the date can stop it
    shown = []
    assert run_fixed(core, run, shown.append) is False
    assert shown[-1].reason is Reason.not_active and core.used == []


def test_stops_when_the_audit_log_fails_mid_run(core):
    core._tools[Check.dns_lookup] = lambda run, params: core.audit.close() or ToolOutcome("ok", "")
    shown = []
    assert run_fixed(core, core.start_run(HOST, "none"), shown.append) is False
    assert shown[-1].reason is Reason.audit_failed and core.used == []


def test_lab_machine_gets_only_the_check_that_applies(core):
    core.add_local_target("localhost")
    assert run_fixed(core, core.start_run("localhost:8000", "none"), lambda r: None) is True
    assert core.used == [Check.url_recon]


# --- linked pages ---

HTML = [("Content-Type", "text/html")]


@pytest.fixture
def shop(tmp_path, clock, resolver, lab_server):
    """A real app: shop(run) gives the paths that the fixed order opened."""
    app = lab_server()
    with open_core(tmp_path, create=True, clock=clock, resolver=resolver) as core:
        core.add_local_target("localhost")

        def go():
            go.run = core.start_run(f"localhost:{app.port}", "none")
            go.complete = run_fixed(core, go.run, lambda r: None)
            return [path for _, _, path, _ in app.seen if not path.endswith((".txt", ".xml"))]
        go.pages, go.core, go.root, go.port = app.pages, core, tmp_path, app.port
        yield go


def links(*paths):
    return Page(200, "".join(f'<a href="{p}">x</a>' for p in paths), HTML)


def test_a_form_two_links_away_is_found(shop):
    shop.pages.update({"/": links("/products.php?id=1", "/contact.php"), "/products.php": links("/hidden/feedback.php"),
                       "/hidden/feedback.php": Page(200, "<form method=post><input name=msg></form>", HTML)})
    assert shop() == ["/", "/contact.php", "/products.php", "/hidden/feedback.php"] and shop.complete
    assert [f.line() for r in shop.run.results for p in r.data.pages for f in p.forms] == [
        "POST to /hidden/feedback.php: msg (text)"]


def test_at_most_five_linked_pages_shortest_first(shop):
    shop.pages["/"] = links("/a/b/c", "/long-name", "/a/b", *(f"/{c}" for c in "gfedc"))
    assert shop() == ["/", "/c", "/d", "/e", "/f", "/g"]


def test_linked_pages_stay_within_the_requests(shop):
    shop.pages["/"] = links(*(f"/{c}" for c in "abcdef"))
    for c in "abcdef":
        shop.pages[f"/{c}"] = redirect(f"/{c}/1")
        shop.pages.update({f"/{c}/{i}": redirect(f"/{c}/{i + 1}") for i in range(1, 9)})
    assert len(shop()) == 20 - 3 and shop.complete and "20 requests" in shop.run.budget.reached()


def test_stop_file_between_linked_pages(shop):
    shop.pages["/"] = links("/a", "/b")
    check = shop.core.run_check

    def stop_after_a(run, name, params=None):
        result = check(run, name, params)
        if params:
            (shop.root / "var" / "STOP").touch()
        return result
    shop.core.run_check = stop_after_a
    assert shop() == ["/", "/a"] and shop.complete is False


def test_a_page_that_gives_nothing_is_not_tried_again(shop):
    shop.pages["/"] = links("/a", "/b")
    real = shop.core._tools[Check.url_recon]
    tried = []

    def tool(run, params):
        if params:
            tried.append(params["path"])
            raise RuntimeError
        return real(run, params)
    shop.core._tools[Check.url_recon] = tool
    shop()
    assert tried == ["/a", "/b"]


def test_baseline_opens_no_linked_pages(core):
    run = core.start_run(HOST, "mcp")
    run.known_paths.add("/about")
    assert run_baseline(core, run, lambda r: None) is True
    assert core.used == list(FIXED_ORDER)


def test_linked_pages_can_stay_closed(shop):
    shop.pages["/"] = links("/a", "/b")
    run = shop.core.start_run(f"localhost:{shop.port}", "none")
    assert run_fixed(shop.core, run, lambda r: None, pages=False) is True
    assert [r.check for r in run.results] == ["url_recon"] and run.known_paths == {"/a", "/b"}
