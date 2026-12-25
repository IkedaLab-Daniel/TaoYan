import gzip
import socket
import ssl
import struct
import threading
from datetime import timedelta
from ipaddress import ip_address
from types import SimpleNamespace

import pytest

from conftest import read_audit
from fakes import NOW, PUBLIC, FakeNetwork
from taoyan.audit.log import AuditLog
from taoyan.scope.budget import Budget
from taoyan.scope.gate import Gate
from taoyan.scope.models import Reason
from taoyan.scope.registry import Registry
from taoyan.scope.site import Site
from taoyan.state import StateDir
from taoyan.store.db import Store
from taoyan.tools.site_client import SiteClient
from web_server import Page, closed_port, redirect

HOST = "a.example.com"


@pytest.fixture
def site(tmp_path, clock, resolver, web):
    state = StateDir(tmp_path)
    state.prepare()
    store = Store(state.db_path)
    registry = Registry(store, clock.now)
    for name in (HOST, "b.example.com"):
        registry.add(name, "I own it", (NOW + timedelta(days=1)).date())
    gate = Gate(registry, resolver, AuditLog(state.audit_path, clock.now), state, clock.now, FakeNetwork())

    def client(**kw):
        return SiteClient(gate, **{"connector": web.connector, "ssl_context": web.client_context,
                                   "sleep": clock.sleep, "clock": clock.monotonic, **kw})
    budget = Budget(clock.monotonic)
    c = client()
    yield SimpleNamespace(web=web, client=client, registry=registry, resolver=resolver, clock=clock, root=tmp_path, budget=budget,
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


# --- machines of the owner's own; these tests connect for real, on this computer ---

@pytest.fixture
def lab(site):
    site.registry.add_local("localhost")
    client = site.client(connector=None, ssl_context=None)
    site.get = lambda url, port: client.fetch("r1", url, site.budget, Site("localhost", port))
    site.follow = lambda url, port: client.follow("r1", url, site.budget, site=Site("localhost", port))
    return site


@pytest.mark.parametrize("host", ["127.0.0.1", "::1"])
@pytest.mark.parametrize("secure", [False, True])
def test_lab_app_on_either_address(lab, lab_server, host, secure):
    app = lab_server(host, secure=secure)
    app.pages["/x"] = Page(200, "hello")
    r = lab.get(f"http{'s' if secure else ''}://localhost:{app.port}/x?q=1", app.port)
    assert (r.status, r.body, r.error, r.address) == (200, b"hello", None, ip_address(host))
    assert app.seen[0][1:3] == (f"localhost:{app.port}", "/x?q=1")
    assert len([e for e in read_audit(lab.root) if e["event"] == "request_allowed"]) == 1


@pytest.mark.parametrize("name", ["127.0.0.1", "[::1]"])
def test_lab_app_is_asked_by_the_name_in_the_url(lab, lab_server, name):
    app = lab_server()
    assert lab.get(f"http://{name}:{app.port}/", app.port).status == 404
    assert app.seen[0][1] == f"{name}:{app.port}"


def test_standard_port_is_left_out_of_the_host_header(site):
    site.registry.add_local("192.168.64.5")
    site.client().fetch("r1", "http://192.168.64.5:80/", site.budget, Site("192.168.64.5", 80))
    assert site.web.connected == [("192.168.64.5", 80)] and site.web.seen[0][1] == "192.168.64.5"


def test_lab_certificate_is_not_checked_but_a_public_one_is(site):
    site.registry.add_local("192.168.64.5")
    client = site.client(ssl_context=None)
    assert client.fetch("r1", "https://192.168.64.5/", site.budget, Site("192.168.64.5")).status == 404
    assert "certificate not valid" in client.fetch("r1", f"https://{HOST}/", site.budget, Site(HOST)).error


def test_nothing_listens_on_the_port(lab):
    port = closed_port()
    r = lab.get(f"http://localhost:{port}/", port)
    assert (r.status, r.error, r.address) == (None, "could not connect", ip_address("127.0.0.1"))


def test_only_a_closed_port_moves_on_to_the_other_address(lab, lab_server):
    app = lab_server()                      # speaks http, so https fails after connecting
    r = lab.get(f"https://localhost:{app.port}/", app.port)
    assert (r.error, r.address) == ("the secure connection failed", ip_address("127.0.0.1"))


def test_lab_redirects_stay_on_the_port(lab, lab_server):
    app, other = lab_server(), lab_server()
    app.pages["/"] = redirect("/home")
    app.pages["/home"] = redirect(f"http://localhost:{other.port}/admin")
    got = lab.follow(f"http://localhost:{app.port}/", app.port)
    assert [r.status for r in got] == [301, 301, None] and got[-1].refused.reason is Reason.outside_run
    assert other.seen == []


def test_public_site_cannot_lead_to_a_registered_lab_app(site, lab_server):
    app = lab_server()
    site.registry.add_local("localhost")
    site.web.pages["/"] = redirect(f"http://localhost:{app.port}/")
    got = site.client().follow("r1", f"https://{HOST}/", site.budget, site=Site(HOST))
    assert got[-1].refused.reason is Reason.outside_run and app.seen == []


def test_after_an_answer_the_other_address_is_not_asked(lab, lab_server):
    app = lab_server()
    other = lab_server("::1", secure=True, port=app.port)
    r = lab.get(f"https://localhost:{app.port}/", app.port)
    assert r.error == "the secure connection failed" and other.seen == []


def test_the_address_in_the_url_is_asked_first(lab, lab_server):
    four = lab_server()
    six = lab_server("::1", port=four.port)
    lab.get(f"http://[::1]:{four.port}/", four.port)
    lab.get(f"http://127.0.0.1:{four.port}/", four.port)
    assert len(six.seen) == len(four.seen) == 1


def test_reset_during_the_handshake_is_not_a_closed_port(lab):
    def serve():
        with server.accept()[0] as connection:
            connection.recv(4096)
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))     # close with a reset
    with socket.create_server(("127.0.0.1", 0)) as server:
        threading.Thread(target=serve, daemon=True).start()
        port = server.getsockname()[1]
        assert lab.get(f"https://localhost:{port}/", port).error == "the secure connection failed"


@pytest.mark.parametrize("old", [(ssl.TLSVersion.TLSv1, "ALL"), (ssl.TLSVersion.TLSv1_2, "AES128-SHA")])
def test_lab_machine_with_old_https(lab, lab_server, old):
    app = lab_server(secure=True, old=old)
    r = lab.get(f"https://localhost:{app.port}/", app.port)
    assert (r.status, r.error) == (404, None)


# --- files of a page that is opened in a browser ---

def files_of(site, url, place=None):
    return site.client().follow("r1", url, site.budget, site=place, files=True)[-1]


def test_page_files_have_their_own_count_and_size(site):
    site.web.pages["/app.js"] = Page(200, b"x" * 3_000_000)
    site.web.pages["/big.js"] = Page(200, b"x" * 5_000_001)
    got, big = files_of(site, f"https://{HOST}/app.js"), files_of(site, f"https://{HOST}/big.js")
    assert (len(got.body), got.truncated, len(big.body), big.truncated) == (3_000_000, False, 5_000_000, True)
    for _ in range(38):
        site.budget.files.take_request()
    assert files_of(site, f"https://{HOST}/app.js").refused.reason is Reason.budget_spent
    assert site.get(f"https://{HOST}/app.js").status == 200
    assert [e["event"] for e in read_audit(site.root)].count("request_allowed") == 3


def test_page_files_are_checked_like_every_request(site):
    site.web.pages["/a.js"] = redirect("https://other.example.com/a.js")
    assert files_of(site, f"https://{HOST}/a.js").refused.reason is Reason.not_registered
    assert files_of(site, "https://other.example.com/a.js").refused.reason is Reason.not_registered


def test_page_files_wait_on_a_public_site_only(site, lab, lab_server):
    client = site.client()
    for _ in range(3):
        client.follow("r1", f"https://{HOST}/x", site.budget, site=Site(HOST), files=True)
    assert len(site.clock.slept) == 2
    app = lab_server()
    place, client = Site("localhost", app.port), site.client()
    for _ in range(3):
        client.follow("r1", f"http://localhost:{app.port}/x", site.budget, site=place, files=True)
    assert len(site.clock.slept) == 2
    client.follow("r1", f"http://localhost:{app.port}/x", site.budget, site=place)
    assert len(site.clock.slept) == 3
