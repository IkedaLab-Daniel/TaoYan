from types import SimpleNamespace

import pytest

from conftest import read_audit
from fakes import PUBLIC, FakeResolver
from taoyan.audit.log import AuditLog
from taoyan.tools.lookup_client import LookupClient, LookupUnavailable
from web_server import Page, WebServer, redirect

REGISTRY = "rdap.registry.example.net"
RDAP = "https://rdap.org/domain/example.com"
CRT = "https://crt.sh/?q=%25.a.example.com&output=json"


@pytest.fixture
def lookup(tmp_path, clock):
    (tmp_path / "var").mkdir(mode=0o700)
    web = WebServer("rdap.org", "crt.sh", REGISTRY)
    resolver = FakeResolver({n: [PUBLIC] for n in ("rdap.org", "crt.sh", REGISTRY)})
    audit = AuditLog(tmp_path / "var" / "audit.jsonl", clock.now)

    def client(**kw):
        return LookupClient(resolver, audit, web.connector, web.client_context, **kw)
    yield SimpleNamespace(web=web, resolver=resolver, client=client, root=tmp_path, audit=audit,
                          get=lambda url: client().get_json("r1", url))
    web.close()


def test_json_answer(lookup):
    lookup.web.default = Page(200, '[{"a": 1}]')
    assert lookup.get(CRT) == [{"a": 1}]
    assert lookup.web.seen[0][:3] == ("https", "crt.sh", "/?q=%25.a.example.com&output=json")


@pytest.mark.parametrize("url", ["https://a.example.com/", "http://crt.sh/", "https://crt.sh:8443/", "https://x@crt.sh/",
                                 "https://crt.sh.evil.net/"])
def test_only_fixed_services(lookup, url):
    with pytest.raises(ValueError):
        lookup.get(url)
    assert lookup.web.connected == []


def test_rdap_may_redirect(lookup):
    lookup.web.pages["/domain/example.com"] = redirect(f"https://{REGISTRY}/v1/x", 302)
    lookup.web.pages["/v1/x"] = Page(200, "{}")
    assert lookup.get(RDAP) == {}
    assert [r["hostname"] for r in read_audit(lookup.root)] == ["rdap.org", REGISTRY]


def test_rdap_redirects_at_most_three_times(lookup):
    lookup.web.default = redirect("/again")
    with pytest.raises(LookupUnavailable):
        lookup.get(RDAP)
    assert len(lookup.web.seen) == 4


@pytest.mark.parametrize("to", [f"http://{REGISTRY}/", "https://127.0.0.1/", "https://localhost/", "file:///x",
                                f"https://{REGISTRY}:8443/", "http://[bad"])
def test_rdap_redirect_to_odd_places(lookup, to):
    lookup.web.default = redirect(to)
    with pytest.raises(LookupUnavailable):
        lookup.get(RDAP)
    assert len(lookup.web.seen) == 1


def test_private_addresses_are_refused(lookup):
    lookup.resolver.names[REGISTRY] = ["10.0.0.1"]
    lookup.web.default = redirect(f"https://{REGISTRY}/")
    with pytest.raises(LookupUnavailable):
        lookup.get(RDAP)
    lookup.resolver.names["crt.sh"] = [PUBLIC, "127.0.0.1"]
    with pytest.raises(LookupUnavailable):
        lookup.get(CRT)
    assert len(lookup.web.connected) == 1


def test_crtsh_may_not_redirect(lookup):
    lookup.web.default = redirect(f"https://{REGISTRY}/")
    with pytest.raises(LookupUnavailable):
        lookup.get(CRT)
    assert len(lookup.web.seen) == 1


@pytest.mark.parametrize("page, text", [
    (Page(404, "{}"), "error"), (Page(429, "{}"), "busy"), (Page(500, "{}"), "error"),
    (Page(200, "<html>"), "not valid"), (Page(200, ""), "not valid"), (Page(200, "[" * 200_000), "not valid"),
    (Page(200, b"\xff\xfe\x00"), "not valid"), (Page(200, b" " * 5_000_001), "too large"),
])
def test_bad_answers_are_unavailable(lookup, page, text):
    lookup.web.default = page
    with pytest.raises(LookupUnavailable, match=text):
        lookup.get(CRT)


def test_slow_service(lookup):
    lookup.web.default = Page(200, "{}", delay=2)
    with pytest.raises(LookupUnavailable, match="timed out"):
        lookup.client(timeout=0.2).get_json("r1", CRT)


def test_unknown_name(lookup):
    lookup.resolver.names.clear()
    with pytest.raises(LookupUnavailable):
        lookup.get(CRT)


def test_each_lookup_is_audited(lookup):
    lookup.web.default = Page(200, "{}")
    lookup.get(CRT)
    [r] = read_audit(lookup.root)
    assert (r["event"], r["hostname"], r["address"], r["run_id"]) == ("lookup", "crt.sh", PUBLIC, "r1")


def test_no_lookup_without_a_record(lookup, monkeypatch):
    monkeypatch.setattr(lookup.audit, "append", lambda *a, **k: 1 / 0)
    with pytest.raises(LookupUnavailable):
        lookup.get(CRT)
    assert lookup.web.connected == []


def test_only_rdap_uses_404_for_no_record(lookup):
    """crt.sh answers 404 when it is overloaded, and an empty list when it knows no names."""
    lookup.web.default = Page(404, "{}")
    with pytest.raises(LookupUnavailable, match="no record"):
        lookup.get(RDAP)
