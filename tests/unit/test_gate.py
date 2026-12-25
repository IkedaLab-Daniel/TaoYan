from dataclasses import replace
from datetime import timedelta
from ipaddress import ip_address
from types import SimpleNamespace

import pytest

from conftest import read_audit
from fakes import NET, NOW, OTHER_ROUTER, PUBLIC, FakeNetwork, link
from taoyan.audit.log import AuditError, AuditLog
from taoyan.scope.budget import Budget
from taoyan.scope.gate import Gate
from taoyan.scope.left_alone import LeftAlone
from taoyan.scope.models import Reason
from taoyan.scope.network import NetworkError
from taoyan.scope.registry import Registry
from taoyan.scope.site import LOOPBACK, parse_site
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
    network = FakeNetwork(link())
    gate = Gate(registry, resolver, audit, state, clock.now, network)
    yield SimpleNamespace(gate=gate, network=network, state=state, registry=registry, audit=audit, clock=clock, resolver=resolver, store=store,
                          root=tmp_path, budget=Budget(clock.monotonic))
    store.close()


def check(g, hostname=HOST, name="dns_lookup", params=None, known=()):
    return g.gate.authorize_check("r1", hostname, name, params or {}, known, g.budget)


def request(g, url=URL, site=None):
    return g.gate.authorize_request("r1", url, g.budget, None if site is None else parse_site(site))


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


def test_a_page_that_the_owner_wants_left_alone(g):
    site = replace(parse_site(HOST), left_alone=LeftAlone(("/reset",)))
    refused(g, g.gate.authorize_request("r1", URL + "x/%2E%2E/Reset/?token=s3cret", g.budget, site), Reason.left_alone, "request_denied")
    assert last(g)["url"] == URL + "x/%2E%2E/Reset/" and g.resolver.asked == [] and g.budget.left() == Budget().left()
    assert g.gate.authorize_request("r1", URL + "about", g.budget, site).allowed


def test_a_page_that_is_left_alone_at_every_host_of_a_run(g):
    """A redirect can lead to another name of the same app."""
    g.registry.add("www.example.com", "I own it", (NOW + timedelta(days=1)).date())
    site = replace(parse_site(HOST), left_alone=LeftAlone(("/reset",)))
    refused(g, g.gate.authorize_request("r1", "https://www.example.com/reset", g.budget, site), Reason.left_alone, "request_denied")


def test_what_is_left_alone_does_not_change_the_site():
    site = replace(parse_site("localhost:8000"), left_alone=LeftAlone(("/reset",)))
    assert site == parse_site("localhost:8000") and hash(site) == hash(parse_site("localhost:8000")) and str(site) == "localhost:8000"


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


@pytest.mark.parametrize("url", ["https://93.184.215.14/", "https://[::2]/", "https:///", "https://localhost./"])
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


# --- machines of the owner's own ---

VM = "192.168.64.5"


@pytest.fixture
def lab(g):
    g.registry.add_local("localhost")
    g.registry.add_local(VM)
    return g


@pytest.mark.parametrize("raw, name, port", [("localhost:8000", "localhost", 8000), ("127.0.0.1:8000", "localhost", 8000),
                                             (VM, VM, None)])
def test_lab_run_allowed(lab, raw, name, port):
    d = lab.gate.authorize_run("r1", raw)
    assert (d.allowed, d.hostname, d.port, d.addresses) == (True, name, port, ())
    assert (last(lab)["event"], last(lab)["hostname"], last(lab).get("port")) == ("run_allowed", name, port)
    assert check(lab, raw, "url_recon").allowed


@pytest.mark.parametrize("site, url, addresses, port", [
    ("localhost:8000", "http://localhost:8000/x", LOOPBACK, 8000), ("localhost:8000", "https://localhost:8000/", LOOPBACK, 8000),
    ("localhost:8000", "http://127.0.0.1:8000/", LOOPBACK, 8000), ("localhost:8000", "http://[::1]:8000/", LOOPBACK[::-1], 8000), ("localhost", "http://localhost/", LOOPBACK, 80),
    (VM, f"https://{VM}/", (ip_address(VM),), 443), (f"{VM}:8080", f"http://{VM}:8080/", (ip_address(VM),), 8080),
])
def test_lab_request_allowed_in_its_own_run(lab, site, url, addresses, port):
    d = request(lab, url, site)
    assert (d.allowed, d.addresses, d.address, d.port) == (True, addresses, addresses[0], port)
    assert last(lab)["address"] == ", ".join(map(str, addresses))
    assert lab.resolver.asked == []         # DNS has no say in where a lab name leads


def test_public_request_gives_its_port(g):
    assert request(g).port == 443 and request(g, f"http://{HOST}/", HOST).port == 80


@pytest.mark.parametrize("site", [None, HOST])
@pytest.mark.parametrize("url", ["http://localhost/", "https://localhost/", "http://127.0.0.1:9200/", "http://[::1]/",
                                 f"http://{VM}/", f"https://{VM}:8443/", "http://10.0.0.1/"])
def test_a_public_run_never_reaches_a_lab_machine(lab, site, url):
    d = request(lab, url, site)
    refused(lab, d, Reason.outside_run, "request_denied")
    assert d.hostname == ""                 # so nothing suggests registering it


@pytest.mark.parametrize("url", ["http://localhost:9200/", "http://localhost/", f"http://{VM}:8000/", "http://10.0.0.1:8000/",
                                 URL, "https://nope.example.com/", "https://nope.example.com:8000/"])
def test_a_lab_run_stays_on_its_machine_and_port(lab, url):
    refused(lab, request(lab, url, "localhost:8000"), Reason.outside_run, "request_denied")


def test_public_sites_may_still_lead_to_each_other(g):
    g.registry.add("b.example.com", "mine", NOW.date())
    assert request(g, "https://b.example.com/", HOST).allowed
    refused(g, request(g, "https://www.example.com/", HOST), Reason.not_registered, "request_denied")


def test_lab_machine_must_be_registered(g):
    d = g.gate.authorize_run("r1", "localhost:8000")
    refused(g, d, Reason.not_registered, "run_denied")
    assert d.hostname == "localhost"
    refused(g, request(g, "http://localhost:8000/", "localhost:8000"), Reason.not_registered, "request_denied")


def test_removed_lab_machine_is_refused_mid_run(lab):
    assert request(lab, "http://localhost:8000/", "localhost:8000").allowed
    lab.registry.remove("localhost")
    refused(lab, request(lab, "http://localhost:8000/", "localhost:8000"), Reason.not_registered, "request_denied")


def test_stop_file_and_budget_apply_to_a_lab_machine(lab):
    assert all(request(lab, "http://localhost:8000/", "localhost:8000").allowed for _ in range(20))
    refused(lab, request(lab, "http://localhost:8000/", "localhost:8000"), Reason.budget_spent, "request_denied")
    lab.state.stop_path.touch()
    refused(lab, lab.gate.authorize_run("r1", "localhost:8000"), Reason.stop_file, "run_denied")


def test_only_a_lab_machine_may_have_no_end_date(lab):
    lab.clock.elapsed = 1000 * 86400
    assert lab.gate.authorize_run("r1", "localhost:8000").allowed
    lab.store._write("UPDATE targets SET valid_until = ''", ())     # damaged data
    lab.clock.elapsed = 0
    assert lab.gate.authorize_run("r1", "localhost:8000").allowed
    refused(lab, lab.gate.authorize_run("r1", HOST), Reason.not_active, "run_denied")


def test_dry_run_of_a_lab_machine(lab):
    d = lab.gate.dry_run("localhost:8000")
    assert (d.allowed, d.addresses, d.port) == (True, LOOPBACK, 8000)


@pytest.mark.parametrize("raw, hint", [("http://localhost:8000/", "localhost:8000"), ("0.0.0.0:8000", "localhost"),
                                       (f"{HOST}:8080", "port")])
def test_a_wrong_name_gets_a_hint(lab, raw, hint):
    d = lab.gate.authorize_run("r1", raw)
    refused(lab, d, Reason.hostname_invalid, "run_denied")
    assert hint in d.detail


# --- networks of the owner's own ---

@pytest.fixture
def net(g):
    g.registry.add_network(g.registry.check_new_network(NET, g.network.links()))
    return g


DEVICE = "10.9.8.20:8000"


def reasons(g, name=DEVICE):
    """What a run and a request in it are told, and why."""
    run = g.gate.authorize_run("r1", name)
    asked = request(g, f"http://{name}/", name)
    assert run.reason is asked.reason and last(g)["reason"] == run.reason.value
    return run.reason, run.detail


def test_a_device_in_a_registered_network(net):
    assert reasons(net)[0] is Reason.ok
    assert request(net, f"http://{DEVICE}/", DEVICE).addresses == (ip_address("10.9.8.20"),)
    assert net.gate.authorize_run("r1", "10.9.8.4:8000").allowed        # this computer
    d = net.gate.dry_run(NET)
    assert d.allowed and d.hostname == NET and net.resolver.asked == []


@pytest.mark.parametrize("links, why", [
    ([link(router_id=OTHER_ROUTER)], "another network with the same numbers"),
    ([link(router=None, router_id=None)], "another network with the same numbers"),
    ([link(router_id=None)], f"until tonight: taoyan target add {NET}"), ([link("10.9.7.0/24", "10.9.7.4", "10.9.7.1")], "not connected"), ([], "not connected")])
def test_the_same_numbers_somewhere_else(net, links, why):
    net.network.here = links
    reason, detail = reasons(net)
    assert reason is Reason.wrong_network and why in detail
    assert not net.gate.dry_run(NET).allowed and not net.gate.counts(net.registry.find(NET))


def test_an_entry_without_a_router_does_not_count_where_there_is_one(g):
    g.network.here = [link(router=None, router_id=None)]
    g.registry.add_network(g.registry.check_new_network(NET, g.network.links()))
    assert reasons(g)[0] is Reason.ok and g.gate.counts(g.registry.find(NET))
    g.network.here = [link(router_id=None)]
    assert reasons(g)[0] is Reason.wrong_network


def test_an_entry_of_a_router_that_was_not_seen(g):
    g.network.here = [link(router_id=None)]
    g.registry.add_network(g.registry.check_new_network(NET, g.network.links()))
    for here in (link(router_id=None), link()):             # it may be seen later
        g.network.here = [here]
        assert reasons(g)[0] is Reason.ok and g.gate.counts(g.registry.find(NET))
    for here in (link(router="10.9.8.254", router_id=None), link(router="10.9.8.254"), link(router=None, router_id=None),
                 link("10.9.7.0/24", "10.9.7.4", "10.9.7.1", None)):
        g.network.here = [here]
        assert reasons(g)[0] is Reason.wrong_network
    g.network.here = [link(router_id=None)]
    g.clock.elapsed = 86400
    assert reasons(g)[0] is not Reason.ok


def test_a_vpn_with_the_same_numbers(net):
    net.network.via["10.9.8.20"] = ip_address("10.7.0.2")
    reason, detail = reasons(net)
    assert reason is Reason.wrong_network and "VPN" in detail
    assert reasons(net, "10.9.8.21:8000")[0] is Reason.ok


def test_wifi_and_cable_in_the_same_network(net):
    net.network.here = [link(address="10.9.8.9", interface="en7"), link()]
    net.network.via["10.9.8.20"] = ip_address("10.9.8.4")
    assert reasons(net)[0] is Reason.ok


@pytest.mark.parametrize("route, allowed", [("10.9.8.4", True), ("10.9.8.9", False)])
def test_two_networks_with_the_same_numbers_at_once(net, route, allowed):
    net.network.here.append(link(address="10.9.8.9", router_id=OTHER_ROUTER, interface="en7"))
    net.network.via["10.9.8.20"] = ip_address(route)
    reason, detail = reasons(net)
    assert (reason is Reason.ok) == allowed and (allowed or "the same numbers" in detail)
    assert [x.interface for x in net.gate.links(NET)] == ["en0"]


def test_only_the_router_of_an_entry_is_asked(net):
    net.network.asked.clear()
    assert net.gate.counts(net.registry.find(NET)) and net.network.asked == [NET]
    net.network.asked.clear()
    removed = net.registry.remove(NET)
    assert not net.gate.counts(removed) and net.network.asked == []


@pytest.mark.parametrize("port", [515, 631, 6101, 9100, 9109])
def test_no_recon_of_a_printer_port(net, port):
    """A printer may print whatever arrives there, also a web request."""
    reason, detail = reasons(net, f"10.9.8.40:{port}")
    assert reason is Reason.params_invalid and "printers" in detail
    assert not net.gate.dry_run(f"10.9.8.40:{port}").allowed and net.gate.dry_run("10.9.8.40:80").allowed


def test_a_printer_that_was_registered_by_itself(lab):
    lab.registry.add_local("192.168.64.9")
    assert reasons(lab, "192.168.64.9:9100")[0] is Reason.params_invalid
    assert reasons(lab, "localhost:9100")[0] is Reason.ok       # this computer is no printer, and monitoring uses the port


@pytest.mark.parametrize("error, reason", [(NetworkError("only on macOS"), Reason.wrong_network), (RuntimeError("x"), Reason.internal_error)])
def test_the_system_does_not_answer(net, error, reason):
    net.network.error = error
    assert reasons(net)[0] is reason and not net.gate.counts(net.registry.find(NET))


def test_a_network_entry_ends(net):
    net.clock.elapsed = 7 * 86400
    reason, detail = reasons(net)
    assert reason is Reason.not_active and f"taoyan target add {NET}" in detail


@pytest.mark.parametrize("name, reason", [
    ("10.9.8.0:80", Reason.address_refused), ("10.9.8.255:80", Reason.address_refused), ("10.9.7.20:80", Reason.not_registered)])
def test_addresses_that_are_no_devices(net, name, reason):
    assert reasons(net, name)[0] is reason


def test_a_public_site_cannot_lead_into_the_network(net):
    assert request(net, f"http://{DEVICE}/", HOST).reason is Reason.outside_run
    assert request(net, f"http://{DEVICE}/").reason is Reason.outside_run


def test_removed_networks_and_the_stop_file(net):
    net.state.stop_path.touch()
    assert reasons(net)[0] is Reason.stop_file
    net.state.stop_path.unlink()
    net.registry.remove(NET)
    assert reasons(net)[0] is Reason.not_registered and net.gate.dry_run(NET).reason is Reason.not_registered


def test_a_registered_machine_needs_no_place(g):
    g.registry.add_local("10.9.8.20")
    g.network.error = RuntimeError("not asked")
    assert reasons(g)[0] is Reason.ok
