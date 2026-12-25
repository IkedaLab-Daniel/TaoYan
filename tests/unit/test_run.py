import json
import threading

import pytest

from conftest import read_audit
from fakes import NET, NOW, OTHER_ROUTER, FakeNetwork, link
from taoyan.scope.left_alone import LeftAlone
from taoyan.scope.models import Check, Denied, Reason
from taoyan.tools import run as run_module
from taoyan.tools.results import PageFact, Summary, SummaryPoint, ToolOutcome, UrlData, clean
from taoyan.tools.run import open_core

HOST = "a.example.com"


@pytest.fixture
def opened(tmp_path, clock, resolver):
    resolver.record_sets[HOST, "A"] = ["93.184.215.14"]

    def open_(**kw):
        return open_core(tmp_path, clock=clock, resolver=resolver, **kw)
    return open_


@pytest.fixture
def core(opened):
    with opened(create=True) as c:
        c.add_target(HOST, "I own it", NOW.date())
        yield c


def replace_tool(core, check, tool):
    core._tools[check] = tool


def test_start_refused(core):
    with pytest.raises(Denied) as e:
        core.start_run("www.example.com", "none")
    assert e.value.reason is Reason.not_registered and core.store.runs() == []


def test_check_is_saved_and_numbered(core):
    run = core.start_run("A.Example.com", "none")
    first, second = core.run_check(run, "dns_lookup"), core.run_check(run, "dns_lookup")
    assert [first.number, second.number] == [1, 2] and run.results == [first, second]
    rows = core.store.results(run.id)
    assert [(r.number, r.check, r.status) for r in rows] == [(1, "dns_lookup", "ok"), (2, "dns_lookup", "ok")]
    assert json.loads(rows[0].data_json)["host"]["A"][0]["value"] == "93.184.215.14"


def test_refused_check_runs_nothing(core):
    run = core.start_run(HOST, "none")
    called = []
    replace_tool(core, Check.url_recon, lambda *a: called.append(a))
    r = core.run_check(run, "url_recon", {"path": "/never-linked"})
    assert (r.status, r.reason, called) == ("refused", Reason.params_invalid, [])
    assert core.store.results(run.id)[0].status == "refused"


def test_a_run_hears_which_check_begins(core):
    run, heard = core.start_run(HOST, "none"), []
    replace_tool(core, Check.url_recon, lambda run, params: heard.append("asked") or ToolOutcome("ok", "", known_paths=frozenset({"/a"})))
    run.on_check = lambda check, params: heard.append((check, params))
    for params in ({}, {"path": "/a"}, {"path": "/never-linked"}):      # the last one is refused, so it does not begin
        core.run_check(run, "url_recon", params)
    assert heard == [(Check.url_recon, {}), "asked", (Check.url_recon, {"path": "/a"}), "asked"]


@pytest.mark.parametrize("check, params", [("nmap", {}), (None, {}), ("x\x1b" * 500, {}), ("dns_lookup", "x"),
                                           ("dns_lookup", {"a": object()})])
def test_nonsense_from_a_model_is_refused_and_saved(core, check, params):
    run = core.start_run(HOST, "groq")
    r = core.run_check(run, check, params)
    assert r.status == "refused" and "\x1b" not in r.check
    assert len(core.store.results(run.id)) == 1


def test_tool_crash_is_a_failed_result(core):
    run = core.start_run(HOST, "none")
    replace_tool(core, Check.dns_lookup, lambda *a: {}["secret"])
    r = core.run_check(run, "dns_lookup")
    assert r.status == "failed" and "secret" not in r.detail
    assert core.run_check(run, "dns_lookup").number == 2


def test_known_paths_and_candidates_are_kept(core):
    run = core.start_run(HOST, "none")
    replace_tool(core, Check.url_recon, lambda *a: ToolOutcome(
        "ok", "", None, frozenset({"/about"}), (("certificate", "x.example.com"),)))
    core.run_check(run, "url_recon")
    assert run.known_paths == {"/about"}
    assert [(c.hostname, c.source) for c in core.store.candidates(run.id)] == [("x.example.com", "certificate")]
    assert core.run_check(run, "url_recon", {"path": "/about"}).status == "ok"


def test_ctrl_c_marks_run_interrupted(opened):
    def press(*a):
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        with opened(create=True) as core:
            core.add_target(HOST, "mine", NOW.date())
            run = core.start_run(HOST, "none")
            replace_tool(core, Check.dns_lookup, press)
            core.run_check(run, "dns_lookup")
    with opened() as core:
        assert core.store.run(run.id).status == "interrupted"


def test_crashed_run_is_marked_on_next_open(opened, monkeypatch):
    with opened(create=True) as core:
        core.add_target(HOST, "mine", NOW.date())
        run = core.start_run(HOST, "none")
        monkeypatch.setattr(core.store, "interrupt_open_runs", lambda at: 0)    # the program died here
    with opened() as core:
        assert core.store.run(run.id).status == "interrupted"


def test_budget_is_per_run(core):
    run = core.start_run(HOST, "none")
    statuses = [core.run_check(run, "dns_lookup").status for _ in range(13)]
    assert statuses == ["ok"] * 12 + ["refused"]
    assert core.run_check(core.start_run(HOST, "none"), "dns_lookup").status == "ok"


# --- finishing ---

def point(text, *results):
    return SummaryPoint(text=text, results=list(results))


def test_finish_saves_status_note_and_audit(core, tmp_path):
    run = core.start_run(HOST, "none")
    assert core.finish_run(run, note="ran without AI") is None
    row = core.store.run(run.id)
    assert (row.status, row.note, row.summary_json, row.finished_at) == ("completed", "ran without AI", None, NOW)
    assert (read_audit(tmp_path)[-1]["event"], read_audit(tmp_path)[-1]["status"]) == ("run_finished", "completed")


def test_finish_drops_unsupported_points(core):
    run = core.start_run(HOST, "groq")
    core.run_check(run, "dns_lookup")
    kept = core.finish_run(run, Summary(points=[point("good", 1, 99, 1), point("bad", 99), point("none")]))
    assert [(p.text, p.results) for p in kept.points] == [("good", [1])]
    assert Summary.model_validate_json(core.store.run(run.id).summary_json) == kept


def test_finish_cleans_the_text(core):
    run = core.start_run(HOST, "groq")
    core.run_check(run, "dns_lookup")
    kept = core.finish_run(run, Summary(points=[point("a\x1b[31m" + "x" * 900, 1)] * 30))
    assert len(kept.points) == 10 and len(kept.points[0].text) == 500 and "\x1b" not in kept.points[0].text


def test_summary_without_any_supported_point_is_none(core):
    run = core.start_run(HOST, "groq")
    assert core.finish_run(run, Summary(points=[point("x", 1)])) is None


def test_finished_run_takes_no_more_checks(core):
    run = core.start_run(HOST, "none")
    core.finish_run(run)
    with pytest.raises(run_module.RunClosed):
        core.run_check(run, "dns_lookup")
    with pytest.raises(run_module.RunClosed):
        core.finish_run(run)


def test_lookups_never_contact_what_they_find(tmp_path, clock, resolver):
    from fakes import PUBLIC
    from web_server import Page, WebServer
    web = WebServer("crt.sh", "rdap.org")
    resolver.names.update({"crt.sh": [PUBLIC], "rdap.org": [PUBLIC], "x.a.example.com": [PUBLIC]})
    web.pages["/"] = Page(200, '[{"common_name": "x.a.example.com", "name_value": "x.a.example.com"}]')
    web.pages["/domain/example.com"] = Page(200, '{"ldhName": "example.com"}')
    with open_core(tmp_path, create=True, clock=clock, resolver=resolver, connector=web.connector,
                   ssl_context=web.client_context) as core:
        core.add_target(HOST, "mine", NOW.date())
        run = core.start_run(HOST, "none")
        assert [core.run_check(run, c).status for c in ("subdomain_enum", "osint_recon")] == ["ok", "ok"]
        assert [c.hostname for c in core.store.candidates(run.id)] == ["x.a.example.com"]
    web.close()
    records = read_audit(tmp_path)
    assert {r["hostname"] for r in records if r["event"] in ("request_allowed", "lookup")} == {"crt.sh", "rdap.org"}
    assert "x.a.example.com" not in resolver.asked and {h for _, h, _, _ in web.seen} == {"crt.sh", "rdap.org"}


# --- machines of the owner's own ---

def test_lab_target_is_recorded_before_it_is_saved(core, tmp_path, monkeypatch):
    assert core.add_local_target("127.0.0.1").hostname == "localhost"
    entry = read_audit(tmp_path)[-1]
    assert (entry["event"], entry["hostname"], entry["valid_until"]) == ("target_added", "localhost", None)
    monkeypatch.setattr(core.audit, "append", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        core.add_local_target("10.0.0.5")
    assert core.registry.find("10.0.0.5") is None


def test_lab_run_is_saved_with_its_port(core, tmp_path):
    core.add_local_target("localhost")
    run = core.start_run("127.0.0.1:8000", "none")
    assert str(run.site) == "localhost:8000" and core.store.run(run.id).hostname == "localhost:8000"
    core.finish_run(run)
    assert read_audit(tmp_path)[-1]["hostname"] == "localhost:8000"


def test_public_lookups_do_not_apply_to_a_lab_machine(core, resolver):
    core.add_local_target("localhost")
    run = core.start_run("localhost:8000", "none")
    asked = len(resolver.asked)
    for check in (Check.dns_lookup, Check.osint_recon, Check.subdomain_enum):
        r = core.run_check(run, check)
        assert not run.applies(check) and (r.status, r.detail) == ("unavailable", "only for public sites")
    assert run.applies(Check.url_recon) and len(resolver.asked) == asked
    assert all(core.start_run(HOST, "none").applies(check) for check in Check)


# --- going on with a finished run ---

def finished(core, name=HOST, checks=("dns_lookup",)):
    run = core.start_run(name, "mcp")
    for check in checks:
        core.run_check(run, check)
    core.finish_run(run)
    return run


def test_a_finished_run_goes_on_with_what_is_left(core, clock, tmp_path):
    run = finished(core, checks=["dns_lookup"] * 10)
    run.known_paths.add("/about")
    replace_tool(core, Check.url_recon, lambda *a: ToolOutcome("ok", ""))
    clock.elapsed += 600
    core.continue_run(run)
    row = core.store.run(run.id)
    assert (row.status, row.finished_at) == ("running", None)
    results = [core.run_check(run, "url_recon", {"path": "/about"}) for _ in range(3)]
    assert [(r.number, r.status, r.reason) for r in results] == [
        (11, "ok", None), (12, "ok", None), (13, "refused", Reason.budget_spent)]
    core.finish_run(run, note="reached a limit")
    row = core.store.run(run.id)
    assert (row.status, row.note, row.finished_at) == ("completed", "reached a limit", clock.now())
    assert [r["event"] for r in read_audit(tmp_path)].count("run_allowed") == 2


@pytest.mark.parametrize("change, reason", [
    (lambda core, clock, root: core.remove_target(HOST), Reason.not_registered),
    (lambda core, clock, root: setattr(clock, "elapsed", 2 * 86400), Reason.not_active),
    (lambda core, clock, root: (root / "var" / "STOP").touch(), Reason.stop_file)])
def test_going_on_needs_the_scope_check_again(core, clock, tmp_path, change, reason):
    run = finished(core)
    change(core, clock, tmp_path)
    with pytest.raises(Denied) as e:
        core.continue_run(run)
    assert e.value.reason is reason and run.closed and core.store.run(run.id).status == "completed"
    with pytest.raises(run_module.RunClosed):
        core.run_check(run, "dns_lookup")


def test_only_a_finished_run_can_go_on(core):
    with pytest.raises(ValueError):
        core.continue_run(core.start_run(HOST, "mcp"))


def test_a_run_goes_on_after_the_data_was_closed(opened):
    with opened(create=True) as core:
        core.add_target(HOST, "mine", NOW.date())
        run = finished(core)
    with opened() as core:
        assert core.store.run(run.id).status == "completed"
        core.continue_run(run)
        assert core.run_check(run, "dns_lookup").number == 2
    with opened() as core:                      # it was not finished again
        assert core.store.run(run.id).status == "interrupted"


def test_stop_refuses_everything_that_follows(opened):
    with opened(create=True) as core:
        core.add_target(HOST, "mine", NOW.date())
        run = core.start_run(HOST, "mcp")
        threading.Thread(target=core.stop).start()
        while core.run_check(run, "dns_lookup").status == "ok":
            assert len(run.results) < 12
        assert run.results[-1].reason is Reason.stop_file
        core.finish_run(run, status="interrupted")
    with opened() as core:                      # only that one core was stopped
        core.start_run(HOST, "mcp")


def test_saved_results_are_the_results(core):
    run = finished(core, checks=["dns_lookup", "nonsense"])
    first, second = core.saved_results(run.id)
    assert first == run.results[0] and first.data.host["A"][0].value == "93.184.215.14"
    assert (second.number, second.status, second.data) == (2, "refused", None)


# --- networks of the owner's own ---

def test_recon_of_a_device_in_a_registered_network(tmp_path, clock, resolver, lab_server):
    app, network = lab_server(), FakeNetwork(link())
    asked = []

    def connector(address, port):
        asked.append((str(address), port))
        return "127.0.0.1", app.port
    with open_core(tmp_path, create=True, clock=clock, resolver=resolver, connector=connector, surroundings=network) as core:
        assert not core.covered("10.9.8.20")
        core.add_network(core.new_network(NET))
        assert core.covered("10.9.8.20") and not core.covered("10.9.7.20") and core.counts(core.registry.find(NET))
        run = core.start_run("10.9.8.20:8000", "none")
        assert core.run_check(run, "url_recon").status == "ok" and set(asked) == {("10.9.8.20", 8000)}
        network.here, n = [link(router_id=OTHER_ROUTER)], len(asked)
        refused = core.run_check(run, "url_recon")
        assert refused.reason is Reason.wrong_network and len(asked) == n
        assert not core.covered("10.9.8.20")
        core.finish_run(run)
        assert [r.hostname for r in core.store.runs("10.9.8.20", "10.9.8.20")] == ["10.9.8.20:8000"]


def test_a_network_is_in_the_log_before_it_counts(opened, monkeypatch):
    with opened(create=True, surroundings=FakeNetwork(link())) as core:
        new = core.new_network(NET)
        monkeypatch.setattr(core.audit, "append", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("disk full")))
        with pytest.raises(RuntimeError):
            core.add_network(new)
        assert core.registry.find(NET) is None


# --- pages that the owner typed ---

def allowing(core, robots=(), unread=(), base=f"https://{HOST}", links=(), left_alone=LeftAlone()):
    data = UrlData(base=base, pages=[PageFact(url=base + "/", status=200)], robots_disallowed=[clean(r) for r in robots], unread_files=list(unread))
    replace_tool(core, Check.url_recon, lambda run, params: ToolOutcome("ok", "", data, frozenset(links)))
    run = core.start_run(HOST, "none", left_alone)
    core.run_check(run, "url_recon")
    return run


def test_a_page_that_the_owner_typed_can_be_opened(core):
    run = allowing(core, links=["/about"])
    assert core.allow_page(run, "/login") is None and core.allow_page(run, "/about") is None
    assert run.known_paths == {"/about", "/login"} and core.run_check(run, "url_recon", {"path": "/login"}).status == "ok"


@pytest.mark.parametrize("path, state, why", [
    ("/admin/x", {"robots": ["/admin"]}, "robots.txt disallows it"),
    ("/login", {"unread": ["robots.txt"]}, "robots.txt could not be read"),
    ("//evil.example.net/x", {}, "not a page"), ("/a b", {}, "not a page"), ("/" + "x" * 300, {}, "not a page"), ("/é", {}, "not a page"),
    ("login", {}, "not a page"), ("/", {}, "not a page"), ("/a\\b", {}, "not a page"),
    # the site would take these for `/admin`, and robots.txt would not
    ("/shop/../admin", {"robots": ["/admin"]}, "not a page"), ("/shop/%2e%2E/admin", {"robots": ["/admin"]}, "not a page"),
    ("/./admin", {"robots": ["/admin"]}, "not a page"), ("/shop/..", {}, "not a page")])
def test_a_page_that_stays_closed(core, path, state, why):
    run = allowing(core, **state)
    assert why in core.allow_page(run, path) and run.known_paths == set()


def test_a_typed_page_that_is_left_alone(core):
    run = allowing(core, left_alone=LeftAlone(("/admin",), ("/admin/login",)))
    assert "you asked to leave it alone" in core.allow_page(run, "/admin/users") and run.known_paths == set()
    assert core.allow_page(run, "/admin/login") is None and run.known_paths == {"/admin/login"}


def test_only_the_run_that_it_was_said_for_leaves_a_page_alone(core):
    first, second = core.start_run(HOST, "none", LeftAlone(("/reset",))), core.start_run(HOST, "none")
    assert first.site.left_alone.covers("/reset") and not second.site.left_alone.covers("/reset")
    assert str(first.site) == HOST and first.site == second.site


def test_names_with_dots_are_pages(core):
    assert core.allow_page(allowing(core), "/.well-known/x..y/...") is None


def test_no_page_if_the_first_check_ended_before_robots_txt(core):
    """The home page answered, and then the site's name could not be looked up."""
    run = allowing(core)
    run.results[0] = run.results[0].model_copy(update={"status": "refused"})
    assert "robots.txt could not be read" in core.allow_page(run, "/login") and run.known_paths == set()


def test_no_page_before_the_home_page(core):
    assert "did not answer" in core.allow_page(core.start_run(HOST, "none"), "/login")
