"""The browser without network access. These tests start the real one, and are skipped where there is none."""
import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections import Counter

import pytest

from taoyan.tools import browser
from taoyan.tools.browser import Asked, BrowserError, Given, NotInstalled, open_page
from taoyan.tools.run import open_core
from web_server import Page

URL = "http://localhost:4567/"


def html(text):
    return Given(200, "text/html; charset=utf-8", text.encode())


def script(text):
    return Given(200, "text/javascript", text.encode())


class Site:
    """Gives the files in `pages`, by path, and remembers what was asked for."""

    def __init__(self, first, **pages):
        self.first, self.pages, self.asked = html(first), pages, []

    def __call__(self, asked):
        self.asked.append(asked)
        if asked.moves:
            return self.first if len([a for a in self.asked if a.moves]) == 1 else None
        return self.pages.get(asked.url.removeprefix(URL).split("?")[0].replace(".", "_"))


@pytest.fixture(scope="module", autouse=True)
def chrome():
    try:
        open_page(URL, Site("x"))
    except NotInstalled:
        pytest.skip("no browser")


def running(started):
    """The processes of the browsers that were started, as (pid, command)."""
    lines = subprocess.run(["ps", "-axwwo", "pid=,pgid=,command="], capture_output=True, text=True).stdout.splitlines()
    found = [line.split(None, 2) for line in lines]
    return [(int(pid), command) for pid, group, command in found if any(int(group) == p or f in command for p, f in started)]


@pytest.fixture(autouse=True)
def started(monkeypatch):
    """(pid, folder) of each browser process. After each test nothing of them may be left."""
    begun, real = [], subprocess.Popen

    def start(*args, **kw):
        child = real(*args, **kw)
        begun.append((child.pid, kw["cwd"]))
        return child
    monkeypatch.setattr(browser, "_start", start)
    monkeypatch.setattr(browser, "_PATIENCE", {"least": 0.2, "quiet": 0.2, "most": 3.0})
    yield begun
    assert running(begun) == [] and [f for _, f in begun if os.path.exists(f)] == []


def test_form_that_a_script_builds_from_data(chrome):
    site = Site("<!doctype html><title>x</title><div id=app></div><script type=module src=/app.js></script>",
                app_js=script("import {to} from './part.js'; const d = await (await fetch('/api?x=1')).json();"
                              "document.title = d.title; document.getElementById('app').innerHTML = `<form action=${to}><input name=é></form>`"),
                part_js=script("export const to = '/hidden/feedback.php'"),
                api=Given(200, "application/json", '{"title": "Shop"}'.encode()))
    shown = open_page(URL, site)
    assert '<form action="/hidden/feedback.php"><input name="é"></form>' in shown and "<title>Shop</title>" in shown
    assert site.asked == [Asked(URL, "GET", "document", True), Asked(URL + "app.js", "GET", "script", False),
                          Asked(URL + "part.js", "GET", "script", False), Asked(URL + "api?x=1", "GET", "fetch", False)]


def test_content_policy_of_the_site_applies():
    page = Given(200, "text/html", b"<p id=p>old</p><script>document.getElementById('p').id = 'new'</script>", "script-src 'none'")
    assert 'id="p"' in open_page(URL, lambda asked: page if asked.moves else None)


@pytest.mark.parametrize("leaves", [
    "<script>alert(1); confirm(2); onbeforeunload = () => 1; window.open('/next'); location = '/next'</script>",
    "<script>document.getElementById('f').submit()</script>", "<script>location.reload()</script>",
    "<meta http-equiv=refresh content='0;url=/next'><script>setTimeout(() => location = 'http://localhost:4568/', 50)</script>"])
def test_a_page_cannot_leave(leaves):
    site = Site("<form id=f method=post action=/save><input name=msg></form>" + leaves)
    assert 'name="msg"' in open_page(URL, site)
    assert [a for a in site.asked if a.method != "GET"] == ([Asked(URL + "save", "POST", "document", True)] if "submit" in leaves else [])


class Listener:
    """Another machine. Everything that reaches it is counted."""

    def __init__(self):
        self.heard = Counter()
        self._tcp, self._udp = socket.create_server(("127.0.0.1", 0)), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._udp.bind(("127.0.0.1", 0))
        self.tcp, self.udp = self._tcp.getsockname()[1], self._udp.getsockname()[1]
        for serve in (self._accept, self._receive):
            threading.Thread(target=serve, daemon=True).start()

    def _accept(self):
        while True:
            try:
                self._tcp.accept()[0].close()
            except OSError:
                return
            self.heard["connection"] += 1

    def _receive(self):
        while True:
            try:
                self._udp.recvfrom(2000)
            except OSError:
                return
            self.heard["packet"] += 1

    def close(self):
        self._tcp.close()
        self._udp.close()


ATTEMPTS = """<!doctype html><title>Shop</title>
<link rel=preconnect href="http://OTHER"><link rel=dns-prefetch href="http://OTHER"><link rel=prefetch href="http://OTHER/prefetch">
<link rel=stylesheet href="http://OTHER/css"><img src="http://OTHER/img"><iframe src="http://OTHER/iframe"></iframe>
<script type=speculationrules>{"prerender":[{"source":"list","urls":["/prerender"]}],"prefetch":[{"source":"list","urls":["/speculate"]}]}</script>
<a href="http://OTHER/ping" ping="http://OTHER/pinged" id=a>x</a><script src=/app.js></script>"""
APP = """const t = f => { try { const r = f(); if (r && r.catch) r.catch(() => 0) } catch (e) {} };
t(() => fetch("http://OTHER/fetch")); t(() => fetch("http://OTHER/no-cors", {mode: "no-cors"})); t(() => fetch("/post", {method: "POST", body: "x"}));
t(() => navigator.sendBeacon("http://OTHER/beacon", "x")); t(() => new WebSocket("ws://OTHER/ws")); t(() => new WebSocket("ws://SELF/ws"));
t(() => new EventSource("http://OTHER/events")); t(() => new Worker("/worker.js")); t(() => new SharedWorker("/shared.js"));
t(() => navigator.serviceWorker.register("/sw.js")); t(() => window.open("http://OTHER/popup"));
t(() => fetch("http://OTHER/keepalive", {keepalive: true})); t(() => import("http://OTHER/module.js"));
t(() => { const p = new RTCPeerConnection({iceServers: [{urls: "stun:127.0.0.1:UDP"}, {urls: "turn:127.0.0.1:TCP?transport=tcp", username: "u", credential: "p"}]});
          p.createDataChannel("x"); p.createOffer().then(o => p.setLocalDescription(o)) });
t(() => { const w = new WebTransport("https://127.0.0.1:UDP/wt"); w.ready.catch(() => 0); w.closed.catch(() => 0) });
document.getElementById("a").click(); document.body.id = "ran";"""
WORKER = "try { fetch('http://OTHER/from-NAME').catch(() => 0) } catch (e) {} try { new WebSocket('ws://OTHER/ws') } catch (e) {}"


def test_nothing_gets_out():
    other, own = Listener(), Listener()
    url = f"http://localhost:{own.tcp}/"

    def fill(text):
        for name, value in (("OTHER", f"127.0.0.1:{other.tcp}"), ("SELF", f"localhost:{own.tcp}"), ("UDP", str(other.udp)), ("TCP", str(other.tcp))):
            text = text.replace(name, value)
        return text
    files = {"app.js": APP, "worker.js": WORKER.replace("NAME", "worker"), "shared.js": WORKER.replace("NAME", "shared"), "sw.js": WORKER.replace("NAME", "sw")}
    asked = []

    def give(a):
        asked.append(a.url)
        if a.moves:
            return html(fill(ATTEMPTS)) if len(asked) == 1 else None
        return script(fill(files[a.url.removeprefix(url)])) if a.url.removeprefix(url) in files else None
    try:
        assert '<body id="ran">' in open_page(url, give)
        time.sleep(0.3)
        assert other.heard == own.heard == Counter()
        for path in ("fetch", "no-cors", "beacon", "img", "css", "popup", "keepalive", "module.js", "from-worker", "events"):
            assert f"http://127.0.0.1:{other.tcp}/{path}" in asked       # so the page did try
        socket.create_connection(("127.0.0.1", other.tcp)).close()      # and the listener does hear
        time.sleep(0.1)
        assert other.heard == Counter(connection=1)
    finally:
        other.close()
        own.close()


@pytest.fixture
def hurry(monkeypatch):
    monkeypatch.setattr(browser, "_PAGE_SECONDS", 3.0)


@pytest.mark.parametrize("code", ["setTimeout(() => { while (true); }, 100)", "while (true);"])
def test_page_that_never_stops(hurry, code):
    with pytest.raises(BrowserError, match="did not finish in time"):
        open_page(URL, Site(f"<form></form><script>{code}</script>"))


def test_page_that_asks_forever_is_read_after_a_while():
    site = Site("<p id=p></p><script>setInterval(() => fetch('/api').then(() => p.id = 'got'), 100)</script>", api=script("1"))
    started = time.monotonic()
    assert 'id="got"' in open_page(URL, site) and 3 < time.monotonic() - started < 10


def test_time_for_fetching_does_not_count(hurry):
    def slow(asked, site=Site("<script src=/a.js></script>", a_js=script("document.title = 'got'"))):
        time.sleep(0 if asked.moves else 4)
        return site(asked)
    assert "<title>got</title>" in open_page(URL, slow)


@pytest.mark.parametrize("error", [KeyboardInterrupt, ValueError])
def test_an_error_while_giving_ends_the_browser(error):
    def give(asked):
        raise error
    with pytest.raises(error):
        open_page(URL, give)


def test_browser_that_is_killed(hurry, started):
    def give(asked):
        for pid, command in running(started):
            if "--user-data-dir" in command and "--type=" not in command:
                os.kill(pid, 9)
        return html("<script>1</script>")
    with pytest.raises(BrowserError):
        open_page(URL, give)


def test_the_process_gets_no_secrets(monkeypatch, started):
    monkeypatch.setenv("GROQ_API_KEY", "s3cret")
    monkeypatch.setenv("TAOYAN_ROOT", "/somewhere")
    seen = []

    def give(asked):
        pids = ",".join(str(pid) for pid, _ in running(started))
        seen.append(subprocess.run(["ps", "-Eww", "-o", "command=", "-p", pids], capture_output=True, text=True).stdout)
        return html("x")
    open_page(URL, give)
    assert "TMPDIR=" in seen[0] and "s3cret" not in seen[0] and "/somewhere" not in seen[0]


def test_not_installed(monkeypatch):
    monkeypatch.setattr(browser, "find_spec", lambda name: None)
    with pytest.raises(NotInstalled):
        open_page(URL, Site("x"))


def test_recon_of_an_app_that_scripts_build(tmp_path, clock, resolver, lab_server):
    """All of it together: the scope check, a real server and the real browser."""
    app = lab_server()
    shell = Page(200, "<!doctype html><title>App</title><div id=app></div><script type=module src=/main.js></script>", [("Content-Type", "text/html")])
    app.pages.update({"/": shell, "/hidden": shell, "/main.js": Page(200, """
        import {form} from './form.js'; const at = document.getElementById('app');
        at.innerHTML = location.pathname === '/hidden' ? form(await (await fetch('/api/form')).json()) : '<a href="/hidden">x</a>'""", [("Content-Type", "text/javascript")]),
                      "/form.js": Page(200, "export const form = d => `<form method=post action=${d.to}><input name=msg value=s3cret></form>`", [("Content-Type", "text/javascript")]),
                      "/api/form": Page(200, '{"to": "/feedback.php"}', [("Content-Type", "application/json")])})
    with open_core(tmp_path, create=True, clock=clock, resolver=resolver, browser=open_page) as core:
        core.add_local_target("localhost")
        run = core.start_run(f"localhost:{app.port}", "none")
        home = core.run_check(run, "url_recon")
        assert home.status == "ok" and run.known_paths == {"/hidden"}
        page = core.run_check(run, "url_recon", {"path": "/hidden"}).data
    assert [f.line() for f in page.pages[0].forms] == ["POST to /feedback.php: msg (text), built by a script"]
    assert [path for _, _, path, _ in app.seen if path not in ("/robots.txt", "/sitemap.xml", "/.well-known/security.txt")] == [
        "/", "/main.js", "/form.js", "/hidden", "/api/form"]
    assert all(headers["User-Agent"] == "TaoYan/0.1" for *_, headers in app.seen) and "s3cret" not in page.model_dump_json()
