"""`taoyan scan`, and how a scan is shown. The network is made up: see `lan.py`."""
import json
import signal
import time
from functools import partial

import pytest
from typer.testing import CliRunner

from conftest import read_audit
from fakes import NET, OTHER_ROUTER, ROUTER, link
from lan import Device, Lan, Service
from taoyan.cli import common, look, scan as command, target
from taoyan.cli.crew import DAISY, DANDELION
from taoyan.cli.devices import device_lines
from taoyan.cli.main import app
from taoyan.tools.results import DeviceData, FoundFact, NetworkData, PortFact, clean
from taoyan.tools.run import open_core
from terminal import Stage
from web_server import Page, closed_port

HTML = [("Content-Type", "text/html")]


@pytest.fixture
def lan():
    lan = Lan()
    lan.add("10.9.8.1", hardware=ROUTER)
    yield lan
    lan.close()


@pytest.fixture
def cli(tmp_path, clock, resolver, lan, monkeypatch):
    monkeypatch.setenv("TAOYAN_ROOT", str(tmp_path))
    monkeypatch.setattr(target, "is_interactive", lambda: True)
    monkeypatch.setattr(common, "open_core", partial(open_core, clock=clock, resolver=resolver, connector=lan.connector,
                                                     surroundings=lan.network))

    def run(*args, answers=""):
        r = CliRunner().invoke(app, args, input=answers)
        assert r.exception is None or isinstance(r.exception, SystemExit), r.output
        return r
    run.root, run.monkeypatch, run.clock = tmp_path, monkeypatch, clock
    return run


@pytest.fixture
def home(cli, lan, lab_server):
    """The network of the design's example, registered."""
    gateway = lab_server()
    gateway.pages["/"] = Page(200, "<title>Home Gateway</title>", HTML)
    lan.add("10.9.8.1", hardware=ROUTER, ports={53: None, 80: gateway.port})
    lan.add("10.9.8.20", name="Marks-MacBook.local", ports={22: Service(b"SSH-2.0-OpenSSH_10.2\r\n"), 5900: Service(b"RFB 003.889\n")})
    lan.add("10.9.8.4")
    assert cli("target", "add", NET, answers="y\n").exit_code == 0
    return cli


def test_the_example_of_the_design(home):
    r = home("scan")
    assert r.exit_code == 0, r.output
    for line in (f"Looking for devices in {NET}", "✓ [1] 3 devices", "✓ [2] 10.9.8.1: 2 open ports", "✓ [4] 10.9.8.20: 2 open ports",
                 f"{NET}: 3 devices", '  10.9.8.1   router               53 DNS (usually), 80 web "Home Gateway"',
                 "  10.9.8.4   this computer        no open port found", "  10.9.8.20  Marks-MacBook.local  22 SSH OpenSSH_10.2, 5900 screen sharing"):
        assert line + "\n" in r.output, r.output
    assert "Saved. To see it again: taoyan show " in r.output
    run_id = r.output.split("taoyan show ")[1].split()[0]
    shown = home("show", run_id).output
    assert shown.startswith(f"{NET}  2026-12-23 09:00  completed\n") and "22 SSH OpenSSH_10.2, 5900" in shown
    data = json.loads(home("show", run_id, "--json").output)
    assert [x["check"] for x in data["results"]] == ["find_devices"] + ["scan_ports"] * 3
    assert data["results"][3]["params"] == {"address": "10.9.8.20"} and ROUTER not in str(data)
    assert f"completed    none   {NET}\n" in home("runs").output and NET in home("runs", NET).output


def test_one_device_with_every_port(home, lan):
    lan.devices["10.9.8.20"].ports[54321] = Service(b"hello there\n")
    r = home("scan", "10.9.8.20")
    assert r.exit_code == 0, r.output
    for line in ("Looking at every port of 10.9.8.20. If its firewall keeps silent, this takes up to 6 minutes.",
                 "10.9.8.20  Marks-MacBook.local: 3 open ports of 65,535", "  22 SSH OpenSSH_10.2", "  5900 screen sharing",
                 '  54321 unknown, says "hello there"'):
        assert line + "\n" in r.output, r.output
    assert home("runs", "10.9.8.20").output.count("\n") == 1


def test_the_progress_of_a_long_scan(monkeypatch, capsys):
    now = [0.0]
    monkeypatch.setattr(look.time, "monotonic", lambda: now[0])
    shown = look.Shown()
    shown.started("10.9.8.20")
    for i in range(1, 26):
        now[0] = float(i)
        shown.progress(i * 100, 65535, 0)
    assert capsys.readouterr().out.splitlines()[1:] == ["  1,000 of 65,535 ports", "  2,000 of 65,535 ports"]


@pytest.mark.parametrize("args, text", [
    ((), f"If every device in it is yours, register it: taoyan target add {NET}"), (("10.9.8.20",), "taoyan target add 10.9.8.20"),
    (("10.9.8.20:8000",), "taoyan recon 10.9.8.20:8000"), (("a.example.com",), "of your own")])
def test_refused(cli, lan, args, text):
    cli("target", "add", "localhost", answers="y\n")
    r = cli("scan", *args)
    assert r.exit_code == 3 and text in r.output and "Traceback" not in r.output and lan.contacts == []


def test_another_place_with_the_same_numbers(home, lan):
    lan.network.here = [link(router_id=OTHER_ROUTER)]
    r = home("scan")
    assert r.exit_code == 3 and "wrong_network" in r.output and "its router is not the one" in r.output and lan.contacts == []


def test_no_data(cli):
    r = cli("scan")
    assert r.exit_code == 1 and "taoyan target add" in r.output and list(cli.root.iterdir()) == []


def test_the_network_changes_during_a_scan(home, lan):
    def move():
        lan.network.here = []
    lan.before = lambda address, port: port == 22 and address == "10.9.8.1" and move()
    r = home("scan")
    assert r.exit_code == 1 and "Note: stopped early: this computer is not connected to that network now" in r.output
    assert "✗ [2] 10.9.8.1" in r.output and "10.9.8.20" not in r.output.split("Note:")[0] and "interrupted" in home("runs").output


def test_ctrl_c(home, lan):
    def press(address, port):
        if address == "10.9.8.20" and port == 22:
            raise KeyboardInterrupt
    lan.before = press
    r = CliRunner().invoke(app, ["scan"])
    assert r.exit_code != 0
    lan.before = lambda address, port: None
    [row] = home("runs").output.splitlines()
    assert "interrupted" in row
    shown = home("show", row.split()[2]).output
    assert '80 web "Home Gateway"' in shown and "3 devices" in shown and "  10.9.8.20                 not looked at" in shown


@pytest.mark.parametrize("args, at, seen", [
    (["scan", "10.9.8.20"], ("10.9.8.20", 9999), "  22 SSH OpenSSH_10.2\n"), (["scan"], ("10.9.8.200", 80), "  10.9.8.20                 not looked at\n"),
    (["scan"], ("10.9.8.20", 5432), "Marks-MacBook.local")])
def test_a_real_ctrl_c_loses_nothing(home, lan, ctrl_c, args, at, seen):
    pressed = []

    def press(address, port):
        if (address, port) == at:
            pressed.append(time.monotonic())
            ctrl_c()
    lan.before = press
    before = signal.getsignal(signal.SIGINT)
    r = home(*args)
    assert r.exit_code == 130 and time.monotonic() - pressed[0] < 4 and signal.getsignal(signal.SIGINT) is before
    assert "stopped early: it was stopped" in r.output and seen in r.output, r.output
    assert "interrupted" in home("runs").output


def test_a_second_ctrl_c_does_not_wait(home, lan, ctrl_c):
    pressed = []

    def press(address, port):
        if address == "10.9.8.20" and port == 22:
            ctrl_c()
            pressed.append("once")
            ctrl_c()
            pressed.append("twice")
    lan.before = press
    before = signal.getsignal(signal.SIGINT)
    assert CliRunner().invoke(app, ["scan"]).exit_code != 0
    assert pressed == ["once"] and signal.getsignal(signal.SIGINT) is before and "interrupted" in home("runs").output


OFF = f"  ❋ Dandelion (^▽^)   {DANDELION.begins.lines[0]}"
COUNT, COUNTED = f"  ❁ Daisy     (⌐■_■)  {DAISY.begins.lines[0]}", f"  ❁ Daisy     (•ᴗ•)ﾉ  {DAISY.ends.lines[0]}"


@pytest.mark.parametrize("target, said", [((), [OFF, COUNT, COUNTED]), (("10.9.8.20",), [COUNT, COUNTED]), (("10.9.9.20",), [])],
                         ids=["the network", "a device", "refused"])
def test_who_speaks_during_a_scan_in_the_lab(home, lan, monkeypatch, target, said):
    stage = Stage()
    monkeypatch.setattr(command, "choose", lambda plain: stage.lab)
    r = CliRunner().invoke(app, ["scan", *target])
    assert (r.exit_code == 0) is bool(said) and bool(stage.lines) is bool(said), r.output
    assert [line for line in stage.lines if line in (OFF, COUNT, COUNTED)] == said
    if said:            # the last word before the card
        frame = next(i for i, line in enumerate(stage.lines) if "SPECIMEN" in line)
        assert stage.lines[frame - 2:frame] == [COUNTED, ""]


@pytest.mark.parametrize("times", [1, 2])
def test_ctrl_c_in_the_lab(home, lan, ctrl_c, monkeypatch, times):
    """Nothing is left of the moving lines, and what was found until then is there."""
    stage = Stage()
    monkeypatch.setattr(command, "choose", lambda plain: stage.lab)

    def press(address, port):
        if address == "10.9.8.20" and port == 22:
            stage.until("2 / 3 devices   2 open")
            for _ in range(times):
                ctrl_c()
    lan.before = press
    r = CliRunner().invoke(app, ["scan"])
    assert r.exit_code == 130 if times == 1 else r.exit_code != 0
    assert stage.screen.cursor and "┬───┬" in stage.text and "┬───┬" not in "\n".join(stage.lines)
    assert stage.lines[:6] == ["", OFF, "  ❋ Dandelion (^▽^)   ✓ [1] 3 devices", COUNT, "  ❁ Daisy     (•ᴗ•)ﾉ  ✓ [2] 10.9.8.1: 2 open ports",
                               "  ❁ Daisy     (•ᴗ•)ﾉ  ✓ [3] 10.9.8.4: 0 open ports"]
    assert COUNTED not in stage.lines
    assert "interrupted" in home("runs").output


def test_ctrl_c_stays_ignored_in_the_background(home, lan, ctrl_c):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    lan.before = lambda address, port: port == 22 and ctrl_c()
    assert home("scan").exit_code == 0 and signal.getsignal(signal.SIGINT) is signal.SIG_IGN


# --- how it is shown ---

def device(address="10.9.8.20", name=None, role=None, ports=(), more=0, refused=5, reachable=True, tried=152):
    return DeviceData(address=address, name=name and clean(name), role=role, ports=[PortFact(port=p, service=None, usual=None) for p in ports],
                      more=more, tried=tried, refused=refused, reachable=reachable)


def network(*devices, has_router=True):
    return NetworkData(network=NET, tried=253, has_router=has_router, devices=[FoundFact(address=a, role=r) for a, r in devices])


ALL = (("10.9.8.1", "router"), ("10.9.8.4", "this computer"))


def test_only_the_router_answers():
    text = "\n".join(device_lines([network(*ALL), device("10.9.8.1", role="router"), device("10.9.8.4", role="this computer")]))
    assert "client isolation" in text and "asleep" in text and "macOS" not in text


def test_the_router_cannot_be_reached_either():
    unreachable = device("10.9.8.1", role="router", refused=0, reachable=False)
    text = "\n".join(device_lines([network(*ALL), unreachable, device("10.9.8.4", role="this computer")]))
    assert "client isolation" in text and "Local Network" in text


def test_only_this_computer_without_a_router():
    text = "\n".join(device_lines([network(ALL[1], has_router=False), device("10.9.8.4", role="this computer")]))
    assert "client isolation" in text and "Local Network" in text


def test_a_silent_firewall():
    text = "\n".join(device_lines([network(*ALL, ("10.9.8.20", None)), device("10.9.8.20", refused=0)]))
    assert "  10.9.8.20                 no answer on any port" in text and "10.9.8.20: No port answered. A firewall may keep silent" in text


def test_a_machine_that_cannot_be_reached():
    text = "\n".join(device_lines([device("192.168.64.5", refused=0, reachable=False)]))
    assert "could not reach it" in text and "Local Network" in text


def test_more_ports_than_are_kept():
    assert "  and 65,435 more open ports" in device_lines([device(ports=range(1, 101), more=65435)])
    assert device_lines([network(("10.9.8.20", None)), device(ports=(1, 2), more=50)])[1].endswith("1 unknown, 2 unknown and 50 more")


def test_one_of_each():
    assert device_lines([network(("10.9.8.20", None)), device(ports=(1,), name="a.local", role="router")]) == [
        f"{NET}: 1 device", "  10.9.8.20  a.local (router)  1 unknown"]
    assert device_lines([device(ports=(1,), tried=65535)])[0] == "10.9.8.20: 1 open port of 65,535"


def test_the_hint_after_a_recon_of_a_machine_that_does_not_answer(cli, lan):
    cli("target", "add", "10.9.8.20", answers="y\n")
    lan.add("10.9.8.20", ports={8000: closed_port()})
    out = cli("recon", "10.9.8.20:8000", "--no-ai").output
    assert "macOS may also keep local devices from TaoYan" in out
    cli("target", "add", "localhost", answers="y\n")
    lan.devices["127.0.0.1"] = lan.devices["::1"] = Device({8000: closed_port()})
    assert "macOS" not in cli("recon", "localhost:8000", "--no-ai").output
    assert read_audit(cli.root)[-1]["event"] == "run_finished"
