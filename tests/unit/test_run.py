import json

import pytest

from conftest import read_audit
from fakes import NOW
from taoyan.scope.models import Check, Denied, Reason
from taoyan.tools import run as run_module
from taoyan.tools.results import Summary, SummaryPoint, ToolOutcome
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
