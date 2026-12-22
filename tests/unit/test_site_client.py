import gzip
import socket
import threading
from datetime import timedelta
from ipaddress import ip_address
from types import SimpleNamespace

import pytest

from conftest import read_audit
from fakes import NOW, PUBLIC
from taoyan.audit.log import AuditLog
from taoyan.scope.budget import Budget
from taoyan.scope.gate import Gate
from taoyan.scope.models import Reason
from taoyan.scope.registry import Registry
from taoyan.state import StateDir
from taoyan.store.db import Store
from taoyan.tools.site_client import SiteClient
from web_server import Page, redirect

HOST = "a.example.com"


@pytest.fixture
def site(tmp_path, clock, resolver, web):
    state = StateDir(tmp_path)
    state.prepare()
    store = Store(state.db_path)
    registry = Registry(store, clock.now)
    for name in (HOST, "b.example.com"):
        registry.add(name, "I own it", (NOW + timedelta(days=1)).date())
    gate = Gate(registry, resolver, AuditLog(state.audit_path, clock.now), state, clock.now)

    def client(**kw):
        return SiteClient(gate, **{"connector": web.connector, "ssl_context": web.client_context,
                                   "sleep": clock.sleep, "clock": clock.monotonic, **kw})
    budget = Budget(clock.monotonic)
    c = client()
    yield SimpleNamespace(web=web, client=client, resolver=resolver, clock=clock, root=tmp_path, budget=budget,
                          get=lambda url, c=c: c.fetch("r1", url, budget),
                          follow=lambda url, c=c: c.follow("r1", url, budget))
    store.close()


def test_connects_to_the_checked_address(site):
    site.web.pages["/x"] = Page(200, "hello", [("X-A", "1"), ("X-A", "2")])
    r = site.get(f"https://{HOST}/x?q=1")
    assert (r.status, r.body, r.error, r.refused, r.truncated) == (200, b"hello", None, None, False)
    assert r.address == ip_address(PUBLIC) and site.web.connected == [(PUBLIC, 443)]
    scheme, host, path, headers = site.web.seen[0]
    assert (scheme, host, path, headers["User-Agent"]) == ("https", HOST, "/x?q=1", "TaoYan/0.1")
    assert [v for k, v in r.headers if k == "x-a"] == ["1", "2"]
    assert ("DNS", HOST) in r.certificate["subjectAltName"]


def test_plain_http_has_no_certificate(site):
    r = site.get(f"http://{HOST}/")
    assert (r.status, r.certificate, site.web.connected) == (404, None, [(PUBLIC, 80)])


def test_unregistered_host_is_never_connected_to(site):
    r = site.get("https://www.example.com/")
    assert (r.refused.reason, r.status, site.web.connected) == (Reason.not_registered, None, [])


def test_certificate_for_another_name(site):
    r = site.get("https://b.example.com/")
    assert (r.status, r.error, site.web.seen) == (None, "certificate not valid: it is for another name", [])


def test_second_host_gets_its_own_certificate_check(site):
    client = site.client()
    assert site.get(f"https://{HOST}/", client).status == 404
    assert "certificate not valid" in site.get("https://b.example.com/", client).error


def test_untrusted_certificate(site):
    r = site.get(f"https://{HOST}/", site.client(ssl_context=None))
    assert r.error == "certificate not valid: it is not from a trusted issuer"


def test_redirects_are_checked_again(site):
    site.web.pages["http", "/"] = redirect(f"https://{HOST}/new")
    site.web.pages["/new"] = redirect("/end?token=1", 302)
    site.web.pages["/end"] = Page(200, "done")
    got = site.follow(f"http://{HOST}/")
    assert [(r.url, r.status) for r in got] == [
        (f"http://{HOST}/", 301), (f"https://{HOST}/new", 302), (f"https://{HOST}/end?token=1", 200)]
    allowed = [r for r in read_audit(site.root) if r["event"] == "request_allowed"]
    assert len(allowed) == 3 and "token" not in str(allowed)


def test_redirect_to_unregistered_host(site):
    site.web.pages["/"] = redirect("https://www.example.com/")
    got = site.follow(f"https://{HOST}/")
    assert (got[-1].refused.reason, got[-1].refused.hostname) == (Reason.not_registered, "www.example.com")
    assert len(site.web.seen) == 1


@pytest.mark.parametrize("to", ["http://127.0.0.1/", "http://169.254.169.254/latest/", "file:///etc/passwd",
                                "https://a.example.com:22/", "//localhost/", "gopher://x", "http://[::1"])
def test_redirect_to_odd_places(site, to):
    site.web.pages["/"] = redirect(to)
    got = site.follow(f"https://{HOST}/")
    assert got[-1].refused is not None and len(site.web.seen) == 1


def test_redirect_to_private_address(site):
    site.resolver.names["b.example.com"] = ["10.0.0.5"]
    site.web.pages["/"] = redirect("https://b.example.com/")
    got = site.follow(f"https://{HOST}/")
    assert got[-1].refused.reason is Reason.address_refused and len(site.web.connected) == 1


def test_redirect_loop_stops_at_five(site):
    site.web.pages["/"] = redirect("/")
    assert len(site.follow(f"https://{HOST}/")) == len(site.web.seen) == 6


def test_large_body_is_cut(site):
    site.web.pages["/"] = Page(200, b"x" * 1_500_000)
    r = site.get(f"https://{HOST}/")
    assert (len(r.body), r.truncated, r.status) == (1_000_000, True, 200)


def test_compressed_answer_is_unpacked_up_to_the_limit(site):
    site.web.pages["/"] = Page(200, gzip.compress(b"hello"), [("Content-Encoding", "gzip")])
    site.web.pages["/bomb"] = Page(200, gzip.compress(b"x" * 50_000_000), [("Content-Encoding", "gzip")])
    site.web.pages["/br"] = Page(200, b"\x8b\x02", [("Content-Encoding", "br")])
    assert site.get(f"https://{HOST}/").body == b"hello"
    bomb = site.get(f"https://{HOST}/bomb")
    assert (len(bomb.body), bomb.truncated) == (1_000_000, True)
    assert site.get(f"https://{HOST}/br").body == b""


@pytest.mark.parametrize("page", [Page(200, delay=2), Page(200, chunks=[b"x"] * 40)])
def test_slow_site_times_out(site, page):
    site.web.pages["/"] = page
    r = site.get(f"https://{HOST}/", site.client(timeout=0.2))
    assert (r.status, r.error) == (None, "timed out")


def test_connection_refused(site):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    r = site.get(f"https://{HOST}/", site.client(connector=lambda ip, port: ("127.0.0.1", free)))
    assert (r.status, r.error) == (None, "could not connect")


def test_not_a_web_server(site):
    def serve():
        with server.accept()[0] as connection:
            connection.recv(4096)
            connection.sendall(b"SSH-2.0-x\r\n\r\n")
            connection.recv(4096)       # wait for the client to give up
    with socket.create_server(("127.0.0.1", 0)) as server:
        threading.Thread(target=serve, daemon=True).start()
        r = site.get(f"http://{HOST}/", site.client(connector=lambda ip, port: server.getsockname()))
    assert (r.status, r.error) == (None, "the answer was not valid")


def test_one_request_per_second(site):
    client = site.client()
    site.get(f"https://{HOST}/", client)
    site.clock.elapsed += 0.4
    site.get(f"https://{HOST}/", client)
    site.clock.elapsed += 5
    site.get(f"https://{HOST}/", client)
    assert site.clock.slept == [pytest.approx(0.6)]


def test_ignores_proxy_variables(site, monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    assert site.get(f"https://{HOST}/").status == 404


def test_sends_no_cookies_back(site):
    site.web.pages["/"] = Page(302, headers=[("Set-Cookie", "sid=s3cret"), ("Location", "/next")])
    site.follow(f"https://{HOST}/")
    assert len(site.web.seen) == 2 and "Cookie" not in site.web.seen[1][3]
