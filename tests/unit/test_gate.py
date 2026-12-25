from datetime import timedelta
from ipaddress import ip_address
from types import SimpleNamespace

import pytest

from conftest import read_audit
from fakes import NOW, PUBLIC
from taoyan.audit.log import AuditError, AuditLog
from taoyan.scope.budget import Budget
from taoyan.scope.gate import Gate
from taoyan.scope.models import Reason
from taoyan.scope.registry import Registry
from taoyan.state import StateDir
from taoyan.store.db import Store

HOST = "a.example.com"
URL = f"https://{HOST}/"


@pytest.fixture
def g(tmp_path, clock, resolver):
    state = StateDir(tmp_path)
    state.prepare()
    store = Store(state.db_path)
    registry = Registry(store, clock.now)
    registry.add(HOST, "I own it", (NOW + timedelta(days=1)).date())
    audit = AuditLog(state.audit_path, clock.now)
    gate = Gate(registry, resolver, audit, state, clock.now)
    yield SimpleNamespace(gate=gate, state=state, registry=registry, audit=audit, clock=clock, resolver=resolver,
                          root=tmp_path, budget=Budget(clock.monotonic))
    store.close()


def check(g, hostname=HOST, name="dns_lookup", params=None, known=()):
    return g.gate.authorize_check("r1", hostname, name, params or {}, known, g.budget)


def request(g, url=URL):
    return g.gate.authorize_request("r1", url, g.budget)


def last(g):
    return read_audit(g.root)[-1]


# --- allowed ---

def test_run_allowed(g):
    d = g.gate.authorize_run("r1", HOST)
    assert (d.allowed, d.reason, d.hostname, d.address) == (True, Reason.ok, HOST, None)
    assert (last(g)["event"], last(g)["hostname"], last(g)["run_id"]) == ("run_allowed", HOST, "r1")


def test_check_allowed_without_contacting_anything(g):
    assert check(g).allowed
    assert (last(g)["event"], last(g)["check"]) == ("check_allowed", "dns_lookup")
    assert g.resolver.asked == []


def test_request_allowed_gives_the_address(g):
    d = request(g, URL + "a?token=1")
    assert (d.allowed, d.address) == (True, ip_address(PUBLIC))
    assert (last(g)["event"], last(g)["url"], last(g)["address"]) == ("request_allowed", URL + "a", PUBLIC)


def test_dry_run_allowed(g):
    assert g.gate.dry_run("A.Example.com").address == ip_address(PUBLIC)
    assert last(g)["event"] == "dry_run"


def test_page_the_site_linked_to(g):
    assert check(g, name="url_recon", params={"path": "/about"}, known={"/about"}).allowed


# --- one test per refusal ---

def refused(g, decision, reason, event):
    assert (decision.allowed, decision.reason, decision.address) == (False, reason, None)
    assert (last(g)["event"], last(g)["reason"]) == (event, reason.value)
    assert last(g)["detail"] == decision.detail != ""


def test_stop_file(g):
    g.state.stop_path.touch()
    refused(g, g.gate.authorize_run("r1", HOST), Reason.stop_file, "run_denied")
    refused(g, check(g), Reason.stop_file, "check_denied")
    refused(g, request(g), Reason.stop_file, "request_denied")
    refused(g, g.gate.dry_run(HOST), Reason.stop_file, "dry_run")


@pytest.mark.parametrize("name", ["8.8.8.8", "https://a.example.com", "", None, 7, "x" * 5000, "a\x1b[1m.com"])
def test_hostname_invalid(g, name):
    refused(g, g.gate.authorize_run("r1", name), Reason.hostname_invalid, "run_denied")


@pytest.mark.parametrize("name", ["example.com", "x.a.example.com", "www.example.com"])
def test_not_registered(g, name):
    refused(g, g.gate.authorize_run("r1", name), Reason.not_registered, "run_denied")


def test_not_active_after_the_end_date(g):
    assert g.gate.authorize_run("r1", HOST).allowed
    g.clock.elapsed = 3 * 86400
    refused(g, g.gate.authorize_run("r1", HOST), Reason.not_active, "run_denied")


def test_expiry_during_run(g):
    g.budget = Budget(g.clock.monotonic, seconds=10 ** 9)
    assert request(g).allowed
    g.clock.elapsed = 3 * 86400
    refused(g, request(g), Reason.not_active, "request_denied")


def test_not_active_before_it_starts(g):
    g.clock.elapsed = -60
    refused(g, g.gate.authorize_run("r1", HOST), Reason.not_active, "run_denied")


@pytest.mark.parametrize("name", ["nmap", "", None, ["dns_lookup"]])
def test_check_unknown(g, name):
    refused(g, check(g, name=name), Reason.check_unknown, "check_denied")


@pytest.mark.parametrize("name, params", [
    ("dns_lookup", {"path": "/about"}), ("url_recon", {"path": "/secret"}), ("url_recon", {"path": None}),
    ("url_recon", {"path": ["/about"]}), ("url_recon", {"path": "/about", "x": 1}), ("url_recon", {"host": "b"}),
    ("url_recon", ["path"]), ("osint_recon", "x"),
])
def test_params_invalid(g, name, params):
    refused(g, check(g, name=name, params=params, known={"/about"}), Reason.params_invalid, "check_denied")


def test_check_budget(g):
    assert all(check(g).allowed for _ in range(12))
    refused(g, check(g), Reason.budget_spent, "check_denied")


def test_request_budget(g):
    assert all(request(g).allowed for _ in range(20))
    refused(g, request(g), Reason.budget_spent, "request_denied")


def test_denied_request_keeps_budget(g):
    for _ in range(30):
        assert not request(g, "https://www.example.com/").allowed
        assert not check(g, name="nmap").allowed
    assert request(g).allowed and check(g).allowed


def test_resolve_failed(g):
    g.resolver.names.clear()
    refused(g, request(g), Reason.resolve_failed, "request_denied")


@pytest.mark.parametrize("found", [["8.8.8.8", "10.0.0.1"], ["127.0.0.1"], ["169.254.169.254"], []])
def test_one_private_address_refuses(g, found):
    g.resolver.names[HOST] = found
    refused(g, request(g), Reason.address_refused, "request_denied")
    refused(g, g.gate.dry_run(HOST), Reason.address_refused, "dry_run")


@pytest.mark.parametrize("url", [
    "https://a.example.com:8443/", "http://a.example.com:443/", "https://u:p@a.example.com/", "ftp://a.example.com/",
    "file:///etc/passwd", "https://a.example.com:x/", "https://a.example.com\\@evil.com/", "//a.example.com/", 5,
    "https://a.example.com/ x", "https://a.example.com/\r\nX: 1",
])
def test_unusual_urls_are_refused(g, url):
    refused(g, request(g, url), Reason.params_invalid, "request_denied")


@pytest.mark.parametrize("url", ["https://93.184.215.14/", "https://[::1]/", "https:///", "https://localhost/"])
def test_urls_without_a_hostname_are_refused(g, url):
    refused(g, request(g, url), Reason.hostname_invalid, "request_denied")


def test_default_ports_may_be_written_out(g):
    assert request(g, "https://a.example.com:443/").allowed and request(g, "http://a.example.com:80/").allowed


# --- order and failure ---

def test_first_failure_wins(g):
    g.state.stop_path.touch()
    refused(g, g.gate.authorize_run("r1", "nope.example.com"), Reason.stop_file, "run_denied")


def test_nothing_is_resolved_for_an_unregistered_host(g):
    request(g, "https://www.example.com/")
    assert g.resolver.asked == []


def test_unexpected_error_refuses(g):
    g.resolver.error = RuntimeError("secret detail")
    d = request(g)
    refused(g, d, Reason.internal_error, "request_denied")
    assert "secret" not in d.detail


def test_wrong_type_from_resolver_refuses(g):
    g.resolver.addresses = lambda hostname: ["93.184.215.14"]
    assert request(g).allowed is False


def test_audit_failure_refuses(g, monkeypatch):
    def broken(*a, **k):
        raise AuditError("disk full")
    monkeypatch.setattr(g.audit, "append", broken)
    for d in (g.gate.authorize_run("r1", HOST), check(g), request(g), g.gate.dry_run(HOST)):
        assert (d.allowed, d.reason, d.address) == (False, Reason.audit_failed, None)


def test_audit_failure_keeps_budget(g, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(g.audit, "append", lambda *a, **k: 1 / 0)
        for _ in range(30):
            assert not request(g).allowed
    assert request(g).allowed
