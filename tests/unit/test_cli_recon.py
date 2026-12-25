import json
import sqlite3
import subprocess
import sys
from functools import partial

import pytest
from typer.testing import CliRunner

from taoyan.agents.recon.state import NextStep
from taoyan.cli import common, recon, show, target
from taoyan.cli.crew import DANDELION
from taoyan.cli.main import app
from taoyan.cli.show import report_of
from taoyan.llm.provider import ModelUnavailable
from taoyan.tools.browser import Asked, BrowserError, NotInstalled
from taoyan.tools.results import NO_CHROME, NO_PLAYWRIGHT, Summary, SummaryPoint
from taoyan.tools.run import open_core
from terminal import Stage, bare
from web_server import Page, closed_port, redirect

HOST = "a.example.com"
HTML = [("Content-Type", "text/html")]


@pytest.fixture
def cli(tmp_path, clock, resolver, web, monkeypatch):
    resolver.record_sets.update({(HOST, "A"): ["93.184.215.14"], ("example.com", "NS"): ["ns1.example.net."]})
    monkeypatch.setenv("TAOYAN_ROOT", str(tmp_path))
    monkeypatch.setattr(common, "open_core", partial(
        open_core, clock=clock, resolver=resolver, connector=web.connector, ssl_context=web.client_context))
    monkeypatch.setattr(target, "is_interactive", lambda: True)
    runner = CliRunner()

    def run(*args, answers=""):
        return runner.invoke(app, args, input=answers)
    run.root, run.web, run.clock = tmp_path, web, clock
    web.pages["/"] = Page(200, "<title>My shop</title>", HTML + [("Server", "nginx"), ("Set-Cookie", "sid=1")])
    assert run("target", "add", HOST, answers=f"I own it\n2026-12-31\n{HOST}\n").exit_code == 0
    return run


def runs(cli):
    return cli("runs").output.splitlines()


def test_recon_no_ai(cli):
    r = cli("recon", HOST, "--no-ai")
    assert r.exit_code == 0, r.output
    for text in ("dns_lookup", "url_recon", "osint_recon", "subdomain_enum", "My shop", "nginx", "93.184.215.14",
                 "content-security-policy", "sid", "ns1.example.net", "taoyan show"):
        assert text in r.output
    assert "completed" in runs(cli)[0]


@pytest.mark.parametrize("width", [60, 80, 200])
def test_the_lab_says_the_same(cli, width):
    form = '<form method=post action="/send"><input name=msg></form><script src="https://cdn.example.net/x.js"></script>'
    cli.web.pages["/"] = Page(200, f'<title>[bold]My[/] shop</title><a href="/a">1</a><a href="/b">2</a>{form}', HTML + [("Set-Cookie", "sid=1")])
    cli.web.pages["/a"] = redirect("https://www.example.com/")
    run_id = cli("recon", HOST, "--no-ai").output.split("taoyan show ")[1].strip()
    stage = Stage(width)
    with common.open_core(cli.root) as core:
        report = report_of(core, core.store.runs()[0].id)
    stage.lab.report(report)
    shown = bare("\n".join(stage.lines))
    lines = [line for block in (report.head, *report.blocks) for line in block]
    assert len(lines) > 25 and report.name == HOST and run_id in shown
    for text in (HOST, "[bold]My[/] shop", *lines):
        assert bare(text) in shown, text


@pytest.fixture
def stage(monkeypatch):
    """What `recon` and `show` say in the lab."""
    stage = Stage()
    for command in (recon, show):
        monkeypatch.setattr(command, "choose", lambda plain: stage.lab)
    return stage


OFF, BACK = (f"  ❋ Dandelion (^▽^)   {says.lines[0]}" for says in (DANDELION.begins, DANDELION.ends))


def test_dandelion_goes_and_comes_back(cli, stage):
    assert cli("recon", HOST, "--no-ai").exit_code == 0
    frame = next(i for i, line in enumerate(stage.lines) if "SPECIMEN" in line)
    assert stage.lines[:2] == ["", OFF] and stage.lines[frame - 2:frame] == [BACK, ""]
    assert len([line for line in stage.lines if line.startswith("  ❋ Dandelion")]) == 2 + 4       # and a result for each check
    said, run_id = len(stage.lines), stage.lines[-1].rpartition(" ")[2]
    assert cli("show", run_id).exit_code == 0 and len(stage.lines) > said + 10
    assert OFF not in stage.lines[said:] and BACK not in stage.lines[said:]


def test_nobody_goes_where_the_scope_check_says_no(cli, stage):
    assert cli("recon", "other.example.com", "--no-ai").exit_code == 3 and stage.lines == []


@pytest.mark.parametrize("how", ["stop file", "ctrl-c", "site down"])
def test_nobody_jokes_about_trouble(cli, stage, how):
    send = cli.web.connector

    def end(address, port):
        if how == "ctrl-c":
            raise KeyboardInterrupt
        (cli.root / "var" / "STOP").touch()
        return send(address, port)
    if how == "site down":
        cli.web.ports.update({80: 1, 443: 1})
    else:
        common.open_core.keywords["connector"] = end
    cli("recon", HOST, "--no-ai")
    assert stage.lines[:2] == ["", OFF] and BACK not in stage.lines and stage.screen.cursor


def test_unregistered_host(cli):
    r = cli("recon", "other.example.com", "--no-ai")
    assert r.exit_code == 3 and "taoyan target add other.example.com" in r.output
    assert cli.web.seen == [] and runs(cli) == ["No runs yet."]


def test_blocked_redirect_is_explained(cli):
    cli.web.pages["/"] = redirect("https://www.example.com/")
    r = cli("recon", HOST, "--no-ai")
    assert r.exit_code == 0 and "taoyan target add www.example.com" in r.output


def test_other_refused_redirect_is_explained(cli):
    cli.web.pages["/"] = redirect("http://127.0.0.1/")
    r = cli("recon", HOST, "--no-ai")
    assert "not followed" in r.output and "target add 127" not in r.output


def test_stop_file_mid_run(cli):
    send = cli.web.connector

    def stop(address, port):
        (cli.root / "var" / "STOP").touch()
        return send(address, port)
    cli.web.connector = stop
    common.open_core.keywords["connector"] = stop
    r = cli("recon", HOST, "--no-ai")
    assert r.exit_code == 1 and "stop_file" in r.output and "osint_recon" not in r.output
    assert "interrupted" in runs(cli)[0]


def test_ctrl_c(cli):
    def press(address, port):
        raise KeyboardInterrupt
    common.open_core.keywords["connector"] = press
    r = cli("recon", HOST, "--no-ai")
    assert r.exit_code != 0 and "interrupted" in runs(cli)[0]


def test_site_down_still_completes(cli):
    cli.web.ports.update({80: 1, 443: 1})
    r = cli("recon", HOST, "--no-ai")
    assert r.exit_code == 0 and "could not connect" in r.output


def test_missing_files_are_named(cli):
    r = cli("recon", HOST, "--no-ai")
    assert "not published: robots.txt, sitemap.xml, security.txt" in r.output


def test_unreadable_robots_is_explained(cli):
    cli.web.pages["/robots.txt"] = Page(503, "busy")
    r = cli("recon", HOST, "--no-ai")
    assert "could not be read: robots.txt" in r.output and "no linked pages" in r.output


def test_redirect_to_a_registered_site_suggests_recon_there(cli):
    assert cli("target", "add", "www.example.com", answers="I own it\n2026-12-31\nwww.example.com\n").exit_code == 0
    cli.web.pages["/"] = redirect("https://www.example.com/home")
    cli.web.pages["/home"] = Page(200, "x", HTML)
    r = cli("recon", HOST, "--no-ai")
    assert r.exit_code == 0 and r.output.count("taoyan recon www.example.com") == 1
    assert "taoyan recon" not in cli("recon", "www.example.com", "--no-ai").output


def test_a_limit_is_a_note_not_a_failure(cli):
    send = common.open_core.keywords["connector"]

    def slow(address, port):
        cli.clock.elapsed += 400
        return send(address, port)
    common.open_core.keywords["connector"] = slow
    r = cli("recon", HOST, "--no-ai")
    assert r.exit_code == 0 and "reached the limit of 5 minutes" in r.output and "completed" in runs(cli)[0]


def test_runs_and_show(cli):
    assert runs(cli) == ["No runs yet."]
    cli("recon", HOST, "--no-ai")
    cli.clock.elapsed += 60
    cli("recon", HOST, "--no-ai")
    newest, oldest = runs(cli)
    assert newest > oldest and HOST in newest
    run_id = newest.split()[2]
    shown = cli("show", run_id)
    assert shown.exit_code == 0 and "My shop" in shown.output
    data = json.loads(cli("show", run_id, "--json").output)
    assert data["hostname"] == HOST and [r["number"] for r in data["results"]] == [1, 2, 3, 4]
    assert data["results"][1]["data"]["pages"][0]["title"]["value"] == "My shop"
    assert cli("runs", "b.example.com").output == "No runs yet.\n"


def test_show_unknown_and_short_ids(cli):
    cli("recon", HOST, "--no-ai")
    run_id = runs(cli)[0].split()[2]
    assert cli("show", run_id[:8]).exit_code == 0
    assert cli("show", "zzzz").exit_code == 1 and cli("show", "").exit_code == 1


def test_candidates_shown_as_not_contacted(cli):
    r = cli("recon", HOST, "--no-ai")
    line = next(x for x in r.output.splitlines() if "www.example.com" in x)
    assert "not contacted" in r.output and "certificate" in line


def test_markup_from_the_site_is_plain_text(cli):
    cli.web.pages["/"] = Page(200, "<title>[red]x[/red] [link=http://e]</title>", HTML)
    assert "[red]x[/red] [link=http://e]" in cli("recon", HOST, "--no-ai").output


def test_works_without_ai_packages():
    code = ("import sys\n"
            "for name in ('langgraph', 'langchain_core', 'langchain_groq', 'groq', 'langsmith', 'dotenv'):\n"
            "    sys.modules[name] = None\n"
            "from taoyan.cli.main import app\n"
            "from typer.testing import CliRunner\n"
            "sys.exit(CliRunner().invoke(app, ['chat', '--help']).exit_code)\n")
    assert subprocess.run([sys.executable, "-c", code], timeout=30).returncode == 0


# --- with AI ---

class ScriptedModel:
    calls_left = 8

    def ask(self, system, user, schema, max_output):
        self.calls_left -= 1
        if schema is Summary:
            return Summary(points=[SummaryPoint(text="No security headers.", results=[2]),
                                   SummaryPoint(text="Invented.", results=[42])])
        return NextStep(action="finish", path=None)


def with_model(monkeypatch, model):
    monkeypatch.setattr(recon, "load_model", lambda look: (model, None))


def test_recon_shows_ai_summary_apart(cli, monkeypatch):
    with_model(monkeypatch, ScriptedModel())
    r = cli("recon", HOST)
    assert r.exit_code == 0, r.output
    facts, summary = r.output.split("AI-written")
    assert "My shop" in facts and "No security headers. [2]" in summary
    assert "Invented" not in r.output and "2 of 8" in r.output and "groq" in runs(cli)[0]


def test_no_ai_never_loads_a_model(cli, monkeypatch):
    monkeypatch.setattr(recon, "load_model", lambda look: 1 / 0)
    r = cli("recon", HOST, "--no-ai")
    assert r.exit_code == 0 and "AI" not in r.output


def test_recon_without_key(cli):
    r = cli("recon", HOST)
    assert r.exit_code == 0 and "ran without AI" in r.output and "GROQ_API_KEY" in r.output
    assert "subdomain_enum" in r.output and "none" in runs(cli)[0]


def test_recon_with_a_bad_setting(cli):
    (cli.root / ".env").write_text("GROQ_API_KEY=gsk_secret\nTAOYAN_LLM_CALLS_PER_RUN=lots\n")
    r = cli("recon", HOST)
    assert r.exit_code == 0 and "TAOYAN_LLM_CALLS_PER_RUN" in r.output and "gsk_secret" not in r.output


def test_recon_with_a_rejected_key(cli, monkeypatch):
    class Rejected(ScriptedModel):
        def ask(self, *a):
            raise ModelUnavailable("Groq rejected the API key")
    with_model(monkeypatch, Rejected())
    r = cli("recon", HOST)
    assert r.exit_code == 0 and "Groq rejected the API key" in r.output and "subdomain_enum" in r.output


def test_recon_without_the_ai_packages(cli, monkeypatch):
    (cli.root / ".env").write_text("GROQ_API_KEY=gsk_secret\n")
    for name in [m for m in sys.modules if m.startswith("taoyan.llm")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "langchain_groq", None)
    r = cli("recon", HOST)
    assert r.exit_code == 0 and "not installed" in r.output


# --- machines of the owner's own ---

VM = "192.168.64.5"


@pytest.fixture
def lab(cli):
    """These tests connect for real, on this computer."""
    common.open_core.keywords["connector"] = None
    assert cli("target", "add", "localhost", answers="y\n").exit_code == 0
    return cli


def test_recon_of_a_lab_app(lab, lab_server):
    app = lab_server()
    app.pages["/"] = Page(200, "<title>Lab shop</title>", HTML)
    r = lab("recon", f"127.0.0.1:{app.port}", "--no-ai")
    assert r.exit_code == 0, r.output
    assert "Lab shop" in r.output and f"localhost:{app.port}" in r.output and "own entry" not in r.output
    assert "dns_lookup" not in r.output and "certificate" not in r.output
    [row] = runs(lab)
    assert row.endswith(f"localhost:{app.port}") and "completed" in row
    for name in ("localhost", "127.0.0.1", f"localhost:{app.port}"):
        assert lab("runs", name).output == row + "\n"
    assert lab("runs", "localhost:1").output == lab("runs", HOST).output == "No runs yet.\n"


def test_lab_certificate_is_said_to_be_unchecked(lab, lab_server):
    r = lab("recon", f"localhost:{lab_server(secure=True).port}", "--no-ai")
    assert r.exit_code == 0 and "certificate: not checked" in r.output


def test_lab_redirect_to_another_port_says_how_to_go_on(lab, lab_server):
    app, other = lab_server(), lab_server()
    app.pages["/"] = redirect(f"http://localhost:{other.port}/admin")
    r = lab("recon", f"localhost:{app.port}", "--no-ai")
    assert "not followed: it leads away from this machine and port" in r.output and "outside_run" not in r.output
    assert r.output.count(f"taoyan recon localhost:{other.port}\n") == 1 and other.seen == []


def test_lab_alias_is_not_shown_as_another_site(lab, lab_server):
    app = lab_server()
    app.pages["/"] = redirect(f"http://127.0.0.1:{app.port}/home")
    app.pages["/home"] = Page(200, "x", HTML)
    r = lab("recon", f"localhost:{app.port}", "--no-ai")
    assert f"127.0.0.1:{app.port}/home  200" in r.output and "own entry" not in r.output


def test_public_site_that_leads_to_a_lab_machine_is_explained(cli):
    cli("target", "add", "localhost", answers="y\n")
    cli.web.pages["/"] = redirect("http://localhost:9200/")
    r = cli("recon", HOST, "--no-ai")
    assert "not followed: a public site may not lead to a machine of your own" in r.output
    assert "taoyan recon localhost" not in r.output and "target add localhost" not in r.output


def test_nothing_on_the_port(lab):
    r = lab("recon", f"localhost:{closed_port()}", "--no-ai")
    assert r.exit_code == 0 and "could not connect" in r.output and "add the port" not in r.output


def test_no_port_given_and_nothing_there(cli):
    cli("target", "add", VM, answers="y\n")
    cli.web.ports.update({80: 1, 443: 1})
    r = cli("recon", VM, "--no-ai")
    assert "could not connect" in r.output and f"add the port, such as {VM}:8000" in r.output


@pytest.mark.parametrize("raw, hint", [("http://localhost:8000/", "use localhost:8000"), ("localhost:8000", "target add localhost\n")])
def test_recon_of_a_wrong_or_new_lab_name(cli, raw, hint):
    r = cli("recon", raw, "--no-ai")
    assert r.exit_code == 3 and hint in r.output


def test_ipv6_machine_in_the_commands(cli):
    r = cli("target", "add", "fd00::5", answers="y\n")
    assert "taoyan recon '[fd00::5]:8000'" in r.output      # zsh reads bare brackets as a pattern
    cli("recon", "[fd00::5]:80", "--no-ai")
    for name in ("fd00::5", "[fd00::5]", "[fd00::5]:80"):
        assert cli("runs", name).output.endswith("[fd00::5]:80\n")
    assert cli("runs", "[fd00::5]:81").output == "No runs yet.\n"


def test_old_redirecting_port_says_that_the_certificate_is_unchecked(lab, lab_server):
    app = lab_server(both=True)
    app.pages["http", "/"] = redirect(f"https://localhost:{app.port}/")
    assert "certificate: not checked" in lab("recon", f"localhost:{app.port}", "--no-ai").output


def test_forms_and_links_are_shown(cli):
    cli.web.pages["/"] = Page(200, "".join(f'<a href="/{c}">x</a>' for c in "gfedcba") + '<a href="/robots.txt">x</a><form method=post action=/save?x=1><input name="[red]m"></form>', HTML)
    out = cli("recon", HOST, "--no-ai").output
    assert "form: POST to /save: [red]m (text)" in out
    assert "Linked pages that were not opened: /g, /f\n" in out


def test_a_run_saved_before_forms_can_be_shown(cli):
    cli("recon", HOST, "--no-ai")
    db = sqlite3.connect(cli.root / "var" / "taoyan.db")
    [[text]] = db.execute("SELECT data_json FROM results WHERE check_name = 'url_recon'").fetchall()
    data = json.loads(text)
    del data["links"]
    for page in data["pages"]:
        del page["forms"]
    with db:
        db.execute("UPDATE results SET data_json = ? WHERE check_name = 'url_recon'", [json.dumps(data)])
    db.close()
    r = cli("show", runs(cli)[0].split()[2])
    assert r.exit_code == 0 and "My shop" in r.output and "form" not in r.output


# --- pages with scripts ---

SHELL = '<title>App</title><script src="/app.js"></script>'
BUILT = '<form method=post action=/save><input name=msg></form>'


def shown_by(lab, lab_server, browser):
    """What recon says about an app whose page has scripts, and that `show` says the same."""
    app = lab_server()
    app.pages.update({"/": Page(200, SHELL, HTML), "/app.js": Page(200, "1")})
    common.open_core.keywords["browser"] = lambda url, give: browser(url.rstrip("/"), give)
    out = lab("recon", f"localhost:{app.port}", "--no-ai").output
    assert out.split("\n\n", 1)[1].split("\n\nSaved.")[0] in lab("show", runs(lab)[0].split()[2]).output
    return out


def test_what_the_browser_found_is_shown(lab, lab_server):
    def browser(url, give):
        for asked in (Asked(url + "/", "GET", "document", True), Asked(url + "/app.js", "GET", "script", False),
                      Asked("https://cdn.example.com/x.js", "GET", "script", False), Asked("http://localhost:1/api", "GET", "fetch", False),
                      Asked(url + "/save", "POST", "fetch", False), Asked(url + "/gone.js?big", "GET", "script", False)):
            give(asked)
        return BUILT
    out = shown_by(lab, lab_server, browser)
    assert "form: POST to /save: msg (text), built by a script\n" in out and "opened in a browser, with 2 of its files" in out
    assert "Files of other sites were not loaded, so parts of a page can be missing: cdn.example.com, localhost:1" in out
    assert "/ tried to send something when it opened. TaoYan does not allow that." in out and "pip install" not in out


@pytest.mark.parametrize("error, text", [
    (BrowserError("the page did not finish in time"), "/: its scripts gave no result, because the page did not finish in time."),
    (NotInstalled(NO_PLAYWRIGHT), "because Playwright is not installed. To see it too: .venv/bin/pip install -r requirements-browser.lock"),
    (NotInstalled(NO_CHROME), "because Chrome is not installed. To see it too: .venv/bin/playwright install chromium")])
def test_when_the_scripts_did_not_run(lab, lab_server, error, text):
    def browser(url, give):
        raise error
    out = shown_by(lab, lab_server, browser)
    assert out.count(text) == 1 and "opened in a browser" not in out


def test_files_that_were_not_loaded(lab, lab_server):
    def browser(url, give):
        give(Asked(url + "/", "GET", "document", True))
        for i in range(42):
            give(Asked(f"{url}/app.js?{i}", "GET", "script", False))
        return BUILT
    assert "/: 2 of its files were not loaded (a limit, robots.txt or an error), so parts can be missing." in shown_by(lab, lab_server, browser)
