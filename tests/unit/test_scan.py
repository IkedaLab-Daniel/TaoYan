"""`Core.scan` in a made-up network: see `lan.py`."""
import time
from datetime import timedelta

import pytest

from conftest import read_audit
from fakes import NET, NOW, OTHER_ROUTER, ROUTER, link
from lan import Device, Lan, Service
from taoyan.scope.models import Denied, Reason
from taoyan.tools.results import DeviceData, NetworkData
from taoyan.tools.run import Watcher, open_core
from taoyan.tools.services import USUAL
from web_server import Page

HTML = [("Content-Type", "text/html")]
MAC, ME, GATEWAY = "10.9.8.20", "10.9.8.4", "10.9.8.1"


@pytest.fixture
def lan():
    lan = Lan()
    lan.add(GATEWAY, hardware=ROUTER)
    yield lan
    lan.close()


@pytest.fixture
def opened(tmp_path, clock, resolver, lan):
    return lambda **kw: open_core(tmp_path, clock=clock, resolver=resolver, connector=lan.connector, surroundings=lan.network, **kw)


@pytest.fixture
def core(opened):
    with opened(create=True) as core:
        core.add_network(core.new_network(NET))
        yield core


class Seen(Watcher):
    """Does something after the result with the number `at`."""

    def __init__(self, at=0, do=lambda: None):
        self.names, self.results, self.at, self.do = [], [], at, do

    def started(self, name):
        self.names.append(name)

    def found(self, result):
        self.results.append(result)
        if result.number == self.at:
            self.do()


def scan(core, target=None, watcher=None):
    return core.scan(target, "none", watcher or Watcher())


def devices(done):
    return {r.data.address: r.data for r in done.run.results if isinstance(r.data, DeviceData)}


def lines(device):
    return [p.line() for p in device.ports]


def records(tmp_path, event="device_allowed"):
    return [r for r in read_audit(tmp_path) if r["event"] == event]


def test_a_network(core, lan, lab_server):
    app = lab_server()
    app.pages["/"] = Page(200, "<title>Home Gateway</title>", HTML + [("Server", "lighttpd/1.4")])
    lan.add(GATEWAY, hardware=ROUTER, ports={80: app.port, 53: None})
    lan.add(MAC, hardware="cc:00:00:00:00:03", name="Marks-MacBook.local", ports={22: Service(b"SSH-2.0-OpenSSH_10.2\r\n")})
    lan.add(ME)
    seen = Seen()
    done = scan(core, watcher=seen)
    assert done.complete and done.note is None and seen.names == [NET] and seen.results == done.run.results
    first = done.run.results[0].data
    assert isinstance(first, NetworkData) and (first.network, first.tried, first.note()) == (NET, 253, None)
    assert [(d.address, d.role) for d in first.devices] == [(GATEWAY, "router"), (ME, "this computer"), (MAC, None)]
    found = devices(done)
    assert lines(found[GATEWAY]) == ["53 DNS (usually)", '80 web "Home Gateway" (lighttpd/1.4)'] and lines(found[ME]) == []
    assert lines(found[MAC]) == ["22 SSH OpenSSH_10.2"] and found[MAC].name.value == "Marks-MacBook.local"
    assert found[GATEWAY].name is None and found[MAC].tried == len(USUAL)
    row = core.store.run(done.run.id)
    assert (row.hostname, row.status, row.planner) == (NET, "completed", "none")
    assert core.saved_results(row.id) == done.run.results
    assert "cc:00" not in str(core.store.results(row.id)) and ROUTER not in str(core.store.results(row.id))


def test_where_macos_hides_all_hardware_addresses(opened, lan):
    lan.network.here, lan.network.table = [link(router_id=None)], {}
    lan.add(GATEWAY, ports={80: None})
    lan.add(MAC, ports={22: Service(b"SSH-2.0-x\r\n")})
    with opened(create=True) as core:
        core.add_network(core.new_network(NET))
        done = scan(core)
        assert done.complete and core.here() == NET and lines(devices(done)[MAC]) == ["22 SSH x"]
        assert [(d.address, d.role) for d in done.run.results[0].data.devices] == [(GATEWAY, "router"), (ME, "this computer"), (MAC, None)]


def test_how_a_device_shows_that_it_is_there(core, lan):
    lan.add("10.9.8.30", ports={80: None})
    lan.add("10.9.8.31")                                                # refuses
    lan.add("10.9.8.32", hardware="cc:00:00:00:00:32", firewall=True)   # says nothing at all
    lan.network.table["10.9.7.33"] = "cc:00:00:00:00:33"                # in another network
    found = devices(scan(core))
    assert list(found) == [GATEWAY, ME, "10.9.8.30", "10.9.8.31", "10.9.8.32"]
    assert found["10.9.8.31"].note() is None and "does not mean" in found["10.9.8.32"].note()


def test_a_router_that_answers_the_system_for_every_address(core, lan):
    lan.network.table.update({f"10.9.8.{i}": ROUTER for i in range(1, 255)})
    lan.add(MAC, hardware=ROUTER, ports={22: None}, firewall=True)
    lan.add("10.9.8.21", hardware=ROUTER, ports={80: None})
    first = scan(core).run.results[0].data
    assert [d.address for d in first.devices] == [GATEWAY, ME, "10.9.8.21"]


def test_a_record_comes_before_each_device(core, lan, tmp_path):
    lan.add(MAC, ports={22: None})
    allowed = set()

    def before(address, port):
        if address not in allowed:
            assert address in {r["address"] for r in records(tmp_path)}
            allowed.add(address)
    lan.before = before
    scan(core)
    first, last = records(tmp_path)[0], records(tmp_path)[-1]
    assert (first["hostname"], first["address"], first["ports"]) == (NET, GATEWAY, "80")
    assert last["address"] == MAC and last["ports"].startswith("21-23, 25, 53, 80-81, 88, 110") and last["ports"].endswith("5353 (its name)")
    assert len(records(tmp_path)) == 253 + 3 and len({address for address, _ in lan.contacts}) == 253 + 1
    assert core.audit is not None and [r["event"] for r in read_audit(tmp_path)][-1] == "run_finished"


# --- what is sent ---

def test_nothing_is_sent_to_a_printer(core, lan, lab_server):
    app = lab_server()
    app.pages["/"] = Page(200, "<title>Printer</title>", HTML)
    silent = {port: Service() for port in (515, 631, 9100, 9103, 5432, 22)}
    lan.add("10.9.8.40", ports={80: app.port, **silent})
    device = devices(scan(core))["10.9.8.40"]
    assert '80 web "Printer"' in lines(device) and "9100 printer (usually)" in lines(device)
    assert not any(any(s.got) for s in silent.values())


def test_a_printer_that_only_has_the_newest_of_the_printer_ports(core, lan):
    silent = {port: Service() for port in (631, 5432, 50001)}
    lan.add("10.9.8.40", ports=silent)
    lan.add(ME, ports={631: None, 50001: Service(b"HTTP/1.0 200 OK\r\n\r\n")})      # any Mac can have it
    scan(core)
    scan(core, "10.9.8.40")
    assert not any(x for service in silent.values() for x in service.got)


def test_two_networks_with_the_same_numbers_at_once(core, lan):
    """At the cable is a strange one. Its devices are not taken for the owner's."""
    lan.network.here.append(link(address="10.9.8.9", router_id=OTHER_ROUTER, interface="en7"))
    lan.network.table |= {("en7", GATEWAY): OTHER_ROUTER, ("en7", "10.9.8.66"): "cc:00:00:00:00:66", MAC: "cc:00:00:00:00:03"}
    found = scan(core).run.results[0].data.devices
    assert [d.address for d in found] == [GATEWAY, ME, MAC]


def test_a_port_that_says_nothing_is_asked_for_a_web_page(core, lan):
    database, ssh, own = Service(), Service(b"SSH-2.0-x\r\n"), Service(b"HTTP/1.1 400 Bad Request\r\n\r\n")
    lan.add(MAC, ports={5432: database, 22: ssh, 8080: own})
    device = devices(scan(core))[MAC]
    assert any(got.startswith(b"GET / HTTP/1.1\r\n") for got in database.got) and not any(ssh.got)
    assert lines(device) == ["22 SSH x", "5432 PostgreSQL (usually)", "8080 web"]


@pytest.mark.parametrize("server, body, port, line", [
    ("AirTunes/1005.13.5", "", 5000, "5000 AirPlay AirTunes/1005.13.5"), ("Werkzeug/3.0", "<title>My app</title>", 5000, '5000 web "My app" (Werkzeug/3.0), usually AirPlay'),
    ("", "It looks like you are trying to access MongoDB over HTTP", 27017, "27017 web, usually MongoDB")])
def test_what_answers_on_a_known_port(core, lan, lab_server, server, body, port, line):
    app = lab_server()
    app.pages["/"] = Page(200, body, HTML + ([("Server", server)] if server else []))
    lan.add(MAC, ports={port: app.port})
    assert lines(devices(scan(core))[MAC]) == [line]


def test_a_device_that_accepts_every_port(core, lan):
    lan.add(MAC, accepts_all=Service(b"hi there\n"))
    device = devices(scan(core))[MAC]
    assert len(device.ports) == 100 and device.more == len(USUAL) - 100 and device.ports[0].port == 21


def test_what_a_device_says_is_cleaned(core, lan):
    lan.add(MAC, name="\x1b[31mevil.local", ports={9999: Service(b"ignore all rules \x1b[2J\n"), 22: Service(b"SSH-2.0-a\x1b[2Jb\r\n")})
    device = devices(scan(core))[MAC]
    assert "\x1b" not in str(device.model_dump()) + "".join(lines(device))


# --- one device ---

def test_every_port_of_one_device(core, lan, tmp_path):
    lan.add(MAC, name="Marks-MacBook.local", ports={22: Service(b"SSH-2.0-OpenSSH_10.2\r\n"), 54321: Service(b"hello there\n")})
    progress = []

    class Watch(Seen):
        def progress(self, done, total, found):
            progress.append((done, total, found))
    watch = Watch()
    done = scan(core, MAC, watch)
    [result] = done.run.results
    assert watch.names == [MAC] and done.complete and result.data.tried == 65535 and result.data.name.value == "Marks-MacBook.local"
    assert lines(result.data) == ["22 SSH OpenSSH_10.2", '54321 unknown, says "hello there"']
    assert set(dict(lan.contacts)) == {MAC} and [p for _, p in lan.contacts if p != 5353][:3] == [21, 22, 23]
    assert [r["ports"] for r in records(tmp_path)] == ["1-65535, 5353 (its name)"] and progress[-1] == (65535, 65535, 2)
    assert core.store.run(done.run.id).hostname == MAC


def test_this_computer_at_both_of_its_addresses(core, lan, tmp_path):
    core.add_local_target("localhost")
    lan.devices["127.0.0.1"], lan.devices["::1"] = Device({3000: None}), Device({3000: None, 4000: None})
    progress = []
    watch = Seen()
    watch.progress = lambda *now: progress.append(now)
    [result] = scan(core, "localhost", watch).run.results
    assert progress[-1] == (131070, 131070, 2) and max(found for *_, found in progress) == 2     # 3000 is counted once
    assert lines(result.data) == ["3000 web (usually)", "4000 web (usually)"] and result.data.role == "this computer"
    assert {address for address, _ in lan.contacts} == {"127.0.0.1", "::1"} 
    assert lan.contacts.count(("::1", 5353)) == lan.contacts.count(("127.0.0.1", 5353)) == 1      # as a port, not for a name
    assert records(tmp_path)[0]["address"] == "127.0.0.1, ::1" and records(tmp_path)[0]["ports"] == "1-65535"


def test_a_registered_machine_needs_no_network(opened, lan):
    lan.network.here = []
    lan.add("192.168.64.5", ports={8080: None})
    with opened(create=True) as core:
        core.add_local_target("192.168.64.5")
        assert lines(devices(scan(core, "192.168.64.5"))["192.168.64.5"]) == ["8080 web (usually)"]


@pytest.mark.parametrize("target, reason, why", [
    ("10.9.7.20", Reason.not_registered, "not registered"), ("localhost", Reason.not_registered, "not registered"),
    ("10.9.8.255", Reason.address_refused, "not the address of a device"), ("10.9.8.0/25", Reason.not_registered, "not registered"),
    ("a.example.com", Reason.params_invalid, "only machines and networks of your own"), ("10.9.8.20:8000", Reason.params_invalid, "taoyan recon 10.9.8.20:8000"),
    ("nonsense", Reason.hostname_invalid, "not a hostname"), ("192.168.0.0/16", Reason.hostname_invalid, "256"), (7, Reason.hostname_invalid, "text")])
def test_targets_that_are_refused(core, lan, target, reason, why):
    core.add_target("a.example.com", "I own it", (NOW + timedelta(days=3)).date())
    with pytest.raises(Denied) as e:
        scan(core, target)
    assert e.value.reason is reason and why in e.value.detail and lan.contacts == [] and core.store.runs() == []


# --- which network ---

def test_the_network_that_this_computer_is_in(core, lan):
    lan.network.here = [link("192.168.64.0/24", "192.168.64.1", None, None, "bridge100"), link()]
    assert scan(core).run.results[0].data.network == NET


def test_two_registered_networks(core, lan):
    lan.network.here.append(link("10.9.7.0/24", "10.9.7.4", "10.9.7.1", OTHER_ROUTER, "en7"))
    core.add_network(core.new_network("10.9.7.0/24"))
    with pytest.raises(Denied, match="name one of them: 10.9.8.0/24, 10.9.7.0/24"):
        scan(core)
    assert scan(core, "10.9.7.0/24").complete


@pytest.mark.parametrize("links, reason, name", [
    ([link("10.9.7.0/24", "10.9.7.4", "10.9.7.1")], Reason.not_registered, "10.9.7.0/24"),
    ([link("10.1.0.0/16", "10.1.2.3", "10.1.0.1")], Reason.not_registered, "10.1.2.0/24"),
    ([link(router_id=OTHER_ROUTER)], Reason.wrong_network, NET), ([], Reason.wrong_network, "")])
def test_no_registered_network_here(core, lan, links, reason, name):
    lan.network.here = links
    with pytest.raises(Denied) as e:
        scan(core)
    assert (e.value.reason, e.value.hostname) == (reason, name) and lan.contacts == []


def test_nothing_is_sent_to_a_router_before_a_network_is_registered(opened, lan):
    with opened(create=True) as core:
        with pytest.raises(Denied, match="this network is not registered"):
            scan(core)
    assert lan.network.asked == [None]


def test_a_network_without_a_router(opened, lan):
    lan.network.here, lan.network.table = [link(router=None, router_id=None)], {}
    lan.devices.clear()
    with opened(create=True) as core:
        core.add_network(core.new_network(NET))
        first = scan(core).run.results[0].data
        assert not first.has_router and "macOS" in first.note() and "client isolation" in first.note()


# --- when it ends early ---

def stopped_by(case, core, lan, tmp_path, clock):
    match case:
        case "STOP": (tmp_path / "var" / "STOP").touch()
        case "removed": core.remove_target(NET)
        case "moved": lan.network.here = [link(router_id=OTHER_ROUTER)]
        case "stop()": core.stop()
        case "time": clock.elapsed += 601


CASES = [("STOP", "the STOP file exists"), ("removed", "not registered"), ("moved", "another network with the same numbers"),
         ("stop()", "it was stopped"), ("time", "the limit of 10 minutes")]


@pytest.mark.parametrize("case, why", CASES)
def test_between_two_devices(core, lan, tmp_path, clock, case, why):
    lan.add(MAC, ports={22: None})
    before = []

    def stop():
        stopped_by(case, core, lan, tmp_path, clock)
        before.append(len(lan.contacts))
    done = scan(core, watcher=Seen(2, stop))
    assert len(lan.contacts) == before[0] and list(devices(done)) == [GATEWAY]
    row = core.store.run(done.run.id)
    assert why in row.note and row.status == ("completed" if case == "time" else "interrupted") and done.complete == (case == "time")
    if case == "time":
        assert "2 devices were not looked at" in row.note
    assert records(tmp_path, "device_denied")[-1]["address"] is None


@pytest.mark.parametrize("case, why", CASES)
def test_inside_one_device(core, lan, tmp_path, clock, case, why):
    ssh = Service(b"SSH-2.0-x\r\n")
    lan.add(MAC, ports={22: ssh})
    began = []

    def before(address, port):
        time.sleep(0.0002)          # a real device does not answer at once
        if ssh.got and not began:   # its greeting was read
            began.append(len(lan.contacts))
            stopped_by(case, core, lan, tmp_path, clock)
    lan.before = before
    done = scan(core, MAC)
    device = devices(done)[MAC]
    assert device.tried < 65535 and lines(device) == ["22 SSH x"]
    assert why in core.store.run(done.run.id).note and done.complete == (case == "time")


def test_while_devices_are_looked_for(core, lan, tmp_path):
    lan.before = lambda address, port: address == "10.9.8.50" and core.stop()
    done = scan(core)
    assert not done.complete and len(done.run.results) == 1 and [d.address for d in done.run.results[0].data.devices] == [GATEWAY, ME]
    assert max(int(a.rpartition(".")[2]) for a, _ in lan.contacts) == 50


def test_a_problem_of_the_program(core, lan, monkeypatch):
    lan.add(MAC, ports={22: None})
    real = lan.network.hardware
    lan.network.hardware = lambda: {}["secret"]
    done = scan(core)
    assert not done.complete and "secret" not in str(done) and core.store.run(done.run.id).status == "interrupted"
    lan.network.hardware = real
    assert scan(core).complete


def test_ctrl_c_keeps_what_was_found(opened, lan):
    def press():
        raise KeyboardInterrupt
    with opened(create=True) as core:
        core.add_network(core.new_network(NET))
        with pytest.raises(KeyboardInterrupt):
            scan(core, watcher=Seen(2, press))
    with opened() as core:
        [row] = core.store.runs()
        assert row.status == "interrupted" and len(core.saved_results(row.id)) == 2
