"""Which files a page in the browser gets, and what is made of the page. The browser is a script here."""
import json
from datetime import timedelta

import pytest

from conftest import read_audit
from fakes import NOW
from taoyan.scope.left_alone import LeftAlone
from taoyan.scope.models import Reason
from taoyan.tools.browser import Asked, BrowserError, Given, NotInstalled
from taoyan.tools.results import NO_CHROME, NO_PLAYWRIGHT, load_data
from taoyan.tools.run import open_core
from web_server import Page, redirect

HTML, JS, JSON = [("Content-Type", "text/html")], [("Content-Type", "text/javascript")], [("Content-Type", "application/json")]
SHELL = '<title>App</title><div id=app></div><script type=module src="/app.js"></script>'
FORM = '<title>Feedback</title><form method=post action="/hidden/feedback.php"><input name=msg value="s3cret"></form><a href="/about">x</a>'


class Browser:
    """Opens each page, asks for `wants` as (kind, url) or (kind, url, method), and then shows `shows`."""

    def __init__(self, *wants, shows=FORM):
        self.wants, self.shows, self.opened, self.got = wants, shows, [], []

    def __call__(self, url, give):
        self.opened.append(url)
        self.got.append(give(Asked(url, "GET", "document", True)))
        for kind, wanted, *method in self.wants:
            self.got.append(give(Asked(wanted, *(method or ["GET"]), kind.removesuffix("!"), kind.endswith("!"))))
        if isinstance(self.shows, Exception):
            raise self.shows
        return self.shows


@pytest.fixture
def lab(tmp_path, clock, resolver, lab_server):
    app = lab_server()
    app.pages.update({"/": Page(200, SHELL, HTML), "/app.js": Page(200, "1", JS), "/api": Page(200, "{}", JSON)})
    app.at, app.root, app.clock = f"http://localhost:{app.port}", tmp_path, clock
    app.paths = lambda: [path for _, _, path, _ in app.seen if path not in ("/robots.txt", "/sitemap.xml", "/.well-known/security.txt")]
    opened = []

    def start(browser):
        cm = open_core(tmp_path, create=True, clock=clock, resolver=resolver, browser=browser)
        app.core = cm.__enter__()
        opened.append(cm)
        app.core.add_local_target("localhost")
        app.run = app.core.start_run(f"localhost:{app.port}", "none")
        return lambda **params: app.core.run_check(app.run, "url_recon", params)
    app.start = start
    yield app
    for cm in opened:
        cm.__exit__(None, None, None)


def lines(page):
    return [form.line() for form in page.forms]


def test_a_script_cannot_reach_a_page_that_is_left_alone(lab):
    lab.pages.update({"/reset": Page(200, "{}", JSON), "/go": redirect("/reset")})
    browser = Browser(("script", f"{lab.at}/app.js"), ("fetch", f"{lab.at}/reset"), ("xhr", f"{lab.at}/x/../Reset/?now=1"),
                      ("fetch", f"{lab.at}/go"), ("script", f"{lab.at}/reset/now.js"), ("document!", f"{lab.at}/reset"))
    recon = lab.start(browser)
    lab.run = lab.core.start_run(f"localhost:{lab.port}", "none", LeftAlone(("/reset",)))
    page = recon().data.pages[0]
    assert (page.browser.files, page.browser.missing, page.browser.problem) == (1, 4, None) and lines(page)
    assert lab.paths() == ["/", "/app.js", "/go"] and lab.run.known_paths == {"/about"}
    assert [e["reason"] for e in read_audit(lab.root) if e["event"] == "request_denied"] == ["left_alone"] * 4


def test_form_that_a_script_builds(lab):
    browser = Browser(("script", lab.at + "/app.js"), ("fetch", lab.at + "/api?token=s3cret"))
    page = lab.start(browser)().data.pages[0]
    assert browser.opened == [lab.at + "/"] and lab.paths() == ["/", "/app.js", "/api?token=s3cret"]
    assert browser.got == [Given(200, "text/html", SHELL.encode()), Given(200, "text/javascript", b"1"), Given(200, "application/json", b"{}")]
    assert lines(page) == ["POST to /hidden/feedback.php: msg (text), built by a script"] and page.title.value == "Feedback"
    assert page.browser.model_dump() == {"files": 2, "missing": 0, "sends": 0, "elsewhere": [], "problem": None}
    assert lab.run.known_paths == {"/about"}
    saved = lab.core.store.results(lab.run.id)[0].data_json
    assert load_data(saved).pages[0] == page and "s3cret" not in saved + json.dumps(read_audit(lab.root))
    assert [e["url"] for e in read_audit(lab.root) if e["event"] == "request_allowed"][-2:] == [lab.at + "/app.js", lab.at + "/api"]


@pytest.mark.parametrize("first", [
    Page(200, "<title>Plain</title><form><input name=a></form>", HTML), Page(200, '<script type="application/ld+json">{}</script>', HTML),
    Page(404, SHELL, HTML), Page(500, SHELL, HTML), Page(200, SHELL, JSON), Page(200, SHELL + "x" * 1_000_000, HTML)])
def test_pages_that_need_no_browser(lab, first):
    browser = Browser()
    lab.pages["/"] = first
    assert lab.start(browser)().data.pages[0].browser is None and browser.opened == []


def test_what_a_page_does_not_get(lab):
    other = "https://cdn.example.com/lib.js"
    lab.pages["/robots.txt"] = Page(200, "User-agent: *\nDisallow: /private", [("Content-Type", "text/plain")])
    lab.pages["/away.js"] = redirect("https://cdn2.example.com/x.js")
    lab.pages["/loop.js"] = redirect("/private/x.js")
    browser = Browser(
        ("script", other), ("script", other), ("fetch", "http://localhost:1/api"), ("fetch", "http://10.0.0.5/"), ("script", lab.at + "/private/a.js"),
        ("script", lab.at + "/away.js"), ("script", lab.at + "/loop.js"), ("image", lab.at + "/a.png"), ("font", lab.at + "/a.woff"), ("media", lab.at + "/a.mp4"),
        ("document", lab.at + "/frame"), ("eventsource", lab.at + "/events"), ("other", lab.at + "/favicon.ico"), ("fetch", lab.at + "/save", "POST"),
        ("ping", "https://x.example.com/", "POST"), ("document!", lab.at + "/save", "POST"), ("document!", lab.at + "/next?a=b"), ("document!", "https://x.example.com/"),
        ("fetch", "http://[bad"), ("fetch", "data:,x"))
    page = lab.start(browser)().data.pages[0]
    assert browser.got[1:] == [None] * 20 and lab.paths() == ["/", "/away.js", "/loop.js"]
    assert page.browser.model_dump() == {"files": 0, "missing": 3, "sends": 3, "problem": None,
                                         "elsewhere": ["cdn.example.com", "localhost:1", "10.0.0.5"]}
    assert lab.run.known_paths == {"/about", "/next"}


def test_stylesheets_are_empty_and_cost_nothing(lab):
    browser = Browser(("stylesheet", lab.at + "/a.css"), ("stylesheet", "https://cdn.example.com/a.css"))
    lab.start(browser)()
    assert browser.got[1:] == [Given(200, "text/css", b"")] * 2 and lab.paths() == ["/"]


def test_a_file_is_fetched_once_in_a_run(lab):
    lab.pages["/about"] = Page(200, SHELL, HTML)
    look = lab.start(Browser(("script", lab.at + "/app.js"), ("script", lab.at + "/app.js"), ("script", lab.at + "/gone.js")))
    look()
    page = look(path="/about").data.pages[0]
    assert lab.paths() == ["/", "/app.js", "/gone.js", "/about"] and page.browser.files == 3


def test_limit_of_files(lab):
    look = lab.start(Browser(*(("script", f"{lab.at}/app.js?{i}") for i in range(45))))
    r = look()
    assert r.status == "ok" and (r.data.pages[0].browser.files, r.data.pages[0].browser.missing) == (40, 5) and lines(r.data.pages[0])
    assert lab.run.budget.has_request() and lab.clock.slept == [1.0] * 3      # only between the page and the three files


def test_failing_files_are_missing(lab):
    lab.pages.update({"/big.js": Page(200, b"x" * 5_000_001, JS), "/error.js": Page(500, "no", JS)})
    browser = Browser(("script", lab.at + "/big.js"), ("script", lab.at + "/error.js"))
    page = lab.start(browser)().data.pages[0]
    assert browser.got[1:] == [None, Given(500, "text/javascript", b"no")] and (page.browser.files, page.browser.missing) == (1, 1)


@pytest.mark.parametrize("error, problem", [(BrowserError("the page did not finish in time"), "the page did not finish in time"),
                                            (NotInstalled(NO_CHROME), "Chrome is not installed"), (NotInstalled(NO_PLAYWRIGHT), "Playwright is not installed")])
def test_browser_that_fails(lab, error, problem):
    lab.pages["/"] = Page(200, SHELL + "<form action=/a></form>", HTML)
    r = lab.start(Browser(shows=error))()
    assert r.status == "ok" and lines(r.data.pages[0]) == ["GET to /a: no fields"] and r.data.pages[0].browser.problem == problem


def test_stop_file_ends_the_browser_and_the_check(lab):
    class Stops(Browser):
        def __call__(self, url, give):
            (lab.root / "var" / "STOP").touch()
            return super().__call__(url, give)
    browser = Stops(("script", lab.at + "/app.js"), ("script", lab.at + "/b.js"))
    r = lab.start(browser)()
    assert (r.status, r.reason) == ("refused", Reason.stop_file) and len(browser.got) == 1 and lab.paths() == ["/"]
    assert r.data.pages[0].title.value == "App"


def test_ctrl_c_goes_through(lab):
    look = lab.start(Browser(shows=None))

    def pressed(url, give):
        raise KeyboardInterrupt
    lab.core._browser = pressed
    with pytest.raises(KeyboardInterrupt):
        look()


def test_robots_that_cannot_be_read_on_an_own_machine(lab):
    lab.pages["/robots.txt"] = Page(500, "x")
    browser = Browser(("script", lab.at + "/app.js"))
    assert lab.start(browser)().data.pages[0].browser.missing == 0 and lab.paths() == ["/", "/app.js"]


def test_robots_that_cannot_be_read_allows_no_files_of_a_public_site(tmp_path, clock, resolver, web):
    web.pages |= {"/": Page(200, SHELL, HTML), "/robots.txt": Page(500, "x"), "/app.js": Page(200, "1", JS)}
    with open_core(tmp_path, create=True, clock=clock, resolver=resolver, connector=web.connector, ssl_context=web.client_context,
                   browser=Browser(("script", "https://a.example.com/app.js"))) as core:
        core.add_target("a.example.com", "I own it", (NOW + timedelta(days=1)).date())
        page = core.run_check(core.start_run("a.example.com", "none"), "url_recon", {}).data.pages[0]
    assert page.browser.missing == 1 and "/app.js" not in [path for _, _, path, _ in web.seen]


@pytest.mark.parametrize("served, shown, expected", [
    ("<form action=/a><input name=x></form>", "<form action=/a><input name=x></form>", ["GET to /a: x (text)"]),
    ("<form action=/a><input name=x></form>", "<form action=/a><input name=x><input name=y></form>", ["GET to /a: x (text), y (text), built by a script"]),
    ("<form action=/a><input name=x></form>", "", ["GET to /a: x (text)"]),
    ("<table><form method=post action=/login><tr><td><input name=user></td></tr></form></table>",      # as Chrome shows it, without any script:
     "<table><form method=post action=/login></form><tbody><tr><td><input name=user></td></tr></tbody></table>", ["POST to /login: user (text)"]),
    ("<form action=/a><input name=x></form>", "<form action=/a><input name=y></form>", ["GET to /a: x (text)", "GET to /a: y (text), built by a script"]),
    ("<form action=/a></form>", "<form action=/b></form>" * 12, ["GET to /a: no fields"] + ["GET to /b: no fields, built by a script"] * 9)])
def test_forms_of_the_server_and_of_the_scripts(lab, served, shown, expected):
    lab.pages["/"] = Page(200, SHELL + served, HTML)
    assert lines(lab.start(Browser(shows=shown))().data.pages[0]) == expected


def test_public_site_is_opened_once_on_the_scheme_that_answers(tmp_path, clock, resolver, web):
    web.default = Page(200, SHELL, HTML)
    web.pages["/app.js"] = Page(200, "1", JS)
    browser = Browser(("script", "https://a.example.com/app.js"), ("script", "https://www.example.com/app.js"))
    with open_core(tmp_path, create=True, clock=clock, resolver=resolver, connector=web.connector, ssl_context=web.client_context, browser=browser) as core:
        for name in ("a.example.com", "www.example.com"):
            core.add_target(name, "I own it", (NOW + timedelta(days=1)).date())
        run = core.start_run("a.example.com", "none")
        secure, insecure = core.run_check(run, "url_recon").data.pages
        assert browser.opened == ["https://a.example.com/"] and insecure.browser is None
        assert (secure.browser.files, secure.browser.elsewhere) == (1, ["www.example.com"])     # registered, but not this run
        assert set(clock.slept) == {1.0} and len(clock.slept) == 5


def test_other_spellings_of_the_same_site_are_opened(lab, tmp_path, clock, resolver, web):
    there = f"http://127.0.0.1:{lab.port}/app"
    lab.pages.update({"/": redirect(there), "/app": Page(200, SHELL, HTML)})
    browser = Browser(("script", f"http://127.0.0.1:{lab.port}/app.js"))
    page = lab.start(browser)().data.pages[-1]
    assert browser.opened == [there] and page.browser.files == 1

    web.pages.update({"/": redirect("https://a.example.com:443/home"), "/home": Page(200, SHELL, HTML)})
    browser, public = Browser(), tmp_path / "public"
    public.mkdir()
    with open_core(public, create=True, clock=clock, resolver=resolver, connector=web.connector, ssl_context=web.client_context, browser=browser) as core:
        core.add_target("a.example.com", "I own it", (NOW + timedelta(days=1)).date())
        core.run_check(core.start_run("a.example.com", "none"), "url_recon")
        web.pages.update({"/": redirect("http://a.example.com/plain"), "/plain": Page(200, SHELL, HTML)})
        core.run_check(core.start_run("a.example.com", "none"), "url_recon")
    assert browser.opened == ["https://a.example.com:443/home", "http://a.example.com/plain"]


def test_result_from_before_there_was_a_browser():
    old = '{"kind":"url","base":"http://localhost","pages":[{"url":"http://localhost/","status":200,"forms":[{"action":{"value":"/a"},"elsewhere":false,"method":"get","fields":[]}]}]}'
    page = load_data(old).pages[0]
    assert page.browser is None and page.forms[0].scripted is False
