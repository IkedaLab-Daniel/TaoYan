"""The browser without network access. These tests start the real one, and are skipped where there is none."""
import contextlib
import json
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from collections import Counter

import pytest

from taoyan.tools import browser, browser_folder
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


def test_data_that_is_loaded_early_and_scripts_of_a_worker():
    site = Site("<link rel=preload as=fetch crossorigin href=/data><link rel=prefetch href=/later><link rel=icon href=/icon><script>const w = new Worker('/worker.js');"
                "w.onmessage = async m => document.title = m.data + await (await fetch('/data')).text()</script>",
                data=Given(200, "application/json", b"7"), worker_js=script("importScripts('/part.js'); postMessage(part)"), part_js=script("const part = 'part '"))
    assert "<title>part 7</title>" in open_page(URL, site)
    kinds = {a.url.removeprefix(URL): a.kind for a in site.asked}
    assert (kinds["data"], kinds["part.js"]) == ("fetch", "fetch") and {kinds.get("later", "other"), kinds.get("icon", "other")} == {"other"}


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


SPY = """
from playwright.sync_api import Browser
new = Browser.new_context
def context(self, **kw):
    made = new(self, **kw)
    made.on("console", lambda m: print(m.text, file=open({!r}, "a"), flush=True))
    return made
Browser.new_context = context
from taoyan.tools.browser_process import main
main()
"""


@pytest.mark.parametrize("starts", [
    "<script>location = 'news:x'</script>", "<meta http-equiv=refresh content='0;url=news:x'>", "<form id=g action='news:x'></form><script>g.submit()</script>",
    "<iframe src='news:x'></iframe>", "<script>window.open('news:x')</script>", "<iframe id=i></iframe><script>i.contentWindow.location = 'news:x'</script>",
    "<script>Event.prototype.preventDefault = RegExp.prototype.test = RegExp.prototype.exec = String.prototype.startsWith = () => true; location = 'news:x'</script>"])
def test_a_page_cannot_start_another_program(monkeypatch, tmp_path, starts):
    """Such as the mail program, with a `mailto:` link. No program is known for `news:`, and Chrome says in the
    console when it looks for one."""
    begin, log = browser._start, tmp_path / "console"
    monkeypatch.setattr(browser, "_start", lambda args, **kw: begin([args[0], "-I", "-c", SPY.format(str(log))], **kw))
    assert 'name="msg"' in open_page(URL, Site(f"<form><input name=msg></form><script>console.log('ran')</script>{starts}"))
    assert "ran" in log.read_text() and "launch" not in log.read_text().lower()


def test_a_page_cannot_empty_itself():
    assert 'name="msg"' in open_page(URL, Site("<form><input name=msg></form><script>location = 'about:blank'</script>"))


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

    def hear_names(self):
        """Also count lookups that go to every machine in the local network. False if this machine cannot hear them."""
        self._names = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for option in (socket.SO_REUSEADDR, socket.SO_REUSEPORT):
            self._names.setsockopt(socket.SOL_SOCKET, option, 1)
        try:
            self._names.bind(("", 5353))
            self._names.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, struct.pack("4s4s", socket.inet_aton("224.0.0.251"), bytes(4)))
        except OSError:
            return

        def receive():
            while True:
                try:
                    said = self._names.recvfrom(9000)[0]
                except OSError:
                    return
                self.heard["name"] += b"NOTFOUND" in said or b"probe-taoyan" in said
        threading.Thread(target=receive, daemon=True).start()

    def close(self):
        self._tcp.close()
        self._udp.close()


ATTEMPTS = """<!doctype html><title>Shop</title>
<link rel=preconnect href="http://$OTHER"><link rel=dns-prefetch href="http://$OTHER"><link rel=prefetch href="http://$OTHER/prefetch">
<link rel=stylesheet href="http://$OTHER/css"><img src="http://$OTHER/img"><iframe src="http://$OTHER/iframe"></iframe>
<script type=speculationrules>{"prerender":[{"source":"list","urls":["/prerender"]}],"prefetch":[{"source":"list","urls":["/speculate"]}]}</script>
<a href="http://$OTHER/ping" ping="http://$OTHER/pinged" id=a>x</a><script src=/app.js></script>"""
APP = """const t = f => { try { const r = f(); if (r && r.catch) r.catch(() => 0) } catch (e) {} };
t(() => fetch("http://$OTHER/fetch")); t(() => fetch("http://$OTHER/no-cors", {mode: "no-cors"})); t(() => fetch("/post", {method: "POST", body: "x"}));
t(() => navigator.sendBeacon("http://$OTHER/beacon", "x")); t(() => new WebSocket("ws://$OTHER/ws")); t(() => new WebSocket("ws://$SELF/ws"));
t(() => new EventSource("http://$OTHER/events")); t(() => new Worker("/worker.js")); t(() => new SharedWorker("/shared.js"));
t(() => navigator.serviceWorker.register("/sw.js")); t(() => window.open("http://$OTHER/popup"));
t(() => fetch("http://$OTHER/keepalive", {keepalive: true})); t(() => import("http://$OTHER/module.js"));
t(() => { const p = new RTCPeerConnection({iceServers: [{urls: "stun:127.0.0.1:$UDP"}, {urls: "turn:127.0.0.1:$TCP?transport=tcp", username: "u", credential: "p"}]});
          p.createDataChannel("x"); p.createOffer().then(o => p.setLocalDescription(o)).then(() => document.body.classList.add("asked")) });
t(async () => { const a = new RTCPeerConnection(), b = new RTCPeerConnection(); a.createDataChannel("x");
                await a.setLocalDescription(await a.createOffer()); await b.setRemoteDescription(a.localDescription);
                await b.setLocalDescription(await b.createAnswer()); await a.setRemoteDescription(b.localDescription);
                for (const c of [a, b]) for (const name of ["probe-taoyan.local", "127.0.0.1"])
                    await c.addIceCandidate({candidate: `candidate:3 1 udp 2122260223 ${name} $UDP typ host`, sdpMid: "0"}); document.body.classList.add("called") });
t(() => { const w = new WebTransport("https://127.0.0.1:$UDP/wt"); w.ready.catch(() => 0); w.closed.catch(() => 0) });
document.getElementById("a").click(); document.body.id = "ran";"""
WORKER = "try { fetch('http://$OTHER/from-NAME').catch(() => 0) } catch (e) {} try { new WebSocket('ws://$OTHER/ws') } catch (e) {}"


def test_nothing_gets_out(monkeypatch):
    monkeypatch.setattr(browser, "_PATIENCE", {"least": 1.5, "quiet": 0.5, "most": 5.0})     # name lookups take a moment
    other, own = Listener(), Listener()
    other.hear_names()
    url = f"http://localhost:{own.tcp}/"

    def fill(text):
        for name, value in (("$OTHER", f"127.0.0.1:{other.tcp}"), ("$SELF", f"localhost:{own.tcp}"), ("$UDP", str(other.udp)), ("$TCP", str(other.tcp))):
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
        body = re.search("<body.*?>", open_page(url, give))[0]
        assert 'id="ran"' in body and "asked" in body and "called" in body
        time.sleep(0.5)
        assert other.heard == own.heard == Counter()
        for path in ("fetch", "no-cors", "beacon", "img", "css", "keepalive", "module.js", "from-worker", "events"):
            assert f"http://127.0.0.1:{other.tcp}/{path}" in asked       # so the page did try
        socket.create_connection(("127.0.0.1", other.tcp)).close()      # and the listener does hear
        time.sleep(0.1)
        assert other.heard == Counter(connection=1)
    finally:
        other.close()
        own.close()


def test_the_settings_of_playwright_stay(started):
    """Chrome uses only the last list of features to turn off, so ours must have all of Playwright's."""
    commands = []

    def give(asked):
        commands.extend(command for _, command in running(started) if "--disable-features=" in command and "--type=" not in command)
        return html("x")
    open_page(URL, give)
    first, last = (set(names.split(",")) for names in re.findall(r"--disable-features=(\S+)", commands[0]))
    assert first < last


@pytest.fixture
def hurry(monkeypatch):
    monkeypatch.setattr(browser, "_PAGE_SECONDS", 3.0)


@pytest.mark.parametrize("code", ["setTimeout(() => { while (true); }, 100)", "while (true);"])
def test_page_that_never_stops(hurry, code):
    with pytest.raises(BrowserError, match="did not finish in time"):
        open_page(URL, Site(f"<form></form><script>{code}</script>"))


def test_page_that_asks_forever_is_read_after_a_while():
    site = Site("<p id=p></p><script>setInterval(() => fetch('/api').then(() => p.id = 'got'), 100)</script>", api=script("1"))
    assert 'id="got"' in open_page(URL, site)


def test_time_for_fetching_does_not_count(monkeypatch):
    monkeypatch.setattr(browser, "_PAGE_SECONDS", 6.0)
    def slow(asked, site=Site("<script src=/a.js></script>", a_js=script("document.title = 'got'"))):
        time.sleep(0 if asked.moves else 7)
        return site(asked)
    assert "<title>got</title>" in open_page(URL, slow)


@pytest.mark.parametrize("error", [KeyboardInterrupt, ValueError])
def test_an_error_while_giving_ends_the_browser(error):
    def give(asked):
        raise error
    with pytest.raises(error):
        open_page(URL, give)


MAIN = """
import signal
from taoyan.tools import browser
signal.signal(signal.SIGINT, signal.default_int_handler)        # a shell ignores it for what it starts in the background
begin = browser._start
def start(*args, **kw):
    child = begin(*args, **kw)
    print(child.pid, kw["cwd"], flush=True)
    return child
def give(asked):
    print("given", flush=True)
    return browser.Given(200, "text/html", b"<script>while (true);</script>")
browser._start = start
browser.open_page("http://localhost:4567/", give)
"""


def gone(begun, seconds):
    end = time.monotonic() + seconds
    while running(begun) or os.path.exists(begun[0][1]):
        if time.monotonic() > end:
            return False
        time.sleep(0.1)
    return True


@pytest.mark.parametrize("ending, times, seconds", [(signal.SIGKILL, 1, 10), (signal.SIGHUP, 1, 10), (signal.SIGINT, 1, 1), (signal.SIGINT, 40, 1)])
def test_nothing_is_left_when_taoyan_ends(ending, times, seconds):
    """Killed, its terminal closed, Ctrl-C, and Ctrl-C held down, while a page never stops."""
    main = subprocess.Popen([sys.executable, "-c", MAIN], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    pid, folder = main.stdout.readline().split()
    begun = [(int(pid), folder)]
    try:
        assert main.stdout.readline() == "given\n"
        time.sleep(0.5)
        for _ in range(times):
            main.send_signal(ending)        # does nothing once it has ended
            time.sleep(0.02)
        main.wait(10)       # less than a page may take, so it did not just wait for that
        assert gone(begun, seconds)
    finally:
        main.kill()
        main.stdout.close()
        main.wait()
        for pid, _ in running(begun):
            os.kill(pid, signal.SIGKILL)
        time.sleep(0.3)
        shutil.rmtree(folder, ignore_errors=True)


def test_folder_goes_although_something_still_writes_into_it():
    folder, end = browser_folder.make(), time.monotonic() + 0.5

    def write():
        while time.monotonic() < end:
            os.makedirs(f"{folder}/profile/cache", exist_ok=True)
            with contextlib.suppress(OSError), open(f"{folder}/profile/cache/{time.monotonic_ns()}", "w") as f:
                f.write("x")
    writer = threading.Thread(target=write)
    writer.start()
    time.sleep(0.05)
    browser_folder.remove(folder)
    writer.join()
    assert not os.path.exists(folder)


def test_only_such_a_folder_is_removed(tmp_path):
    browser_folder.remove(str(tmp_path))
    assert tmp_path.exists()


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
