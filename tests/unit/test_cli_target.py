import shlex
from functools import partial

import pytest
from typer.testing import CliRunner

from conftest import read_audit
from fakes import NET, OTHER_ROUTER, PUBLIC, ROUTER, FakeNetwork, link
from taoyan.cli import common, target
from taoyan.cli.main import app
from taoyan.state import StateDir
from taoyan.tools.run import open_core

HOST = "a.example.com"


@pytest.fixture
def cli(tmp_path, clock, resolver, monkeypatch):
    monkeypatch.setenv("TAOYAN_ROOT", str(tmp_path))
    monkeypatch.setattr(common, "open_core", partial(open_core, clock=clock, resolver=resolver))
    monkeypatch.setattr(target, "is_interactive", lambda: True)
    runner = CliRunner()

    def run(*args, answers=""):
        return runner.invoke(app, args, input=answers)
    run.root, run.clock, run.monkeypatch = tmp_path, clock, monkeypatch
    return run


def add(cli, host=HOST, until="2026-12-31", again=None):
    return cli("target", "add", host, answers=f"I own it\n{until}\n{again or host}\n")


def names(cli):
    return [r["event"] for r in read_audit(cli.root)]


def test_add_success(cli):
    r = add(cli)
    assert r.exit_code == 0, r.output
    assert PUBLIC in r.output and "I own it" in r.output and "2026-12-31" in r.output
    assert names(cli) == ["target_added"]


def test_add_needs_a_terminal(cli):
    cli.monkeypatch.undo()
    cli.monkeypatch.setenv("TAOYAN_ROOT", str(cli.root))
    r = add(cli)
    assert r.exit_code == 1 and "terminal" in r.output
    assert list(cli.root.iterdir()) == []


def test_remove_needs_a_terminal(cli):
    add(cli)
    cli.monkeypatch.setattr(target, "is_interactive", lambda: False)
    assert cli("target", "remove", HOST).exit_code == 1
    assert names(cli) == ["target_added"]


@pytest.mark.parametrize("again", ["a.example.co", "b.example.com", " "])
def test_add_mismatched_retype(cli, again):
    r = add(cli, again=again)
    assert r.exit_code == 1 and "nothing was registered" in r.output.lower()
    assert names(cli) == []


def test_add_invalid_name_asks_nothing(cli):
    r = cli("target", "add", "https://a.example.com/", answers="")
    assert r.exit_code == 2 and "use a.example.com" in r.output and "Why" not in r.output


@pytest.mark.parametrize("until", ["31/12/2026", "soon", "2026-12-01", "2027-12-31"])
def test_add_bad_end_date(cli, until):
    assert add(cli, until=until).exit_code == 1
    assert names(cli) == []


def test_add_name_without_address_says_so(cli):
    r = add(cli, host="new.example.com")
    assert r.exit_code == 0 and "does not exist" in r.output


def test_add_twice(cli):
    add(cli)
    r = add(cli)
    assert r.exit_code == 1 and "already registered" in r.output


def test_list_shows_active_expired_revoked(cli):
    add(cli, HOST, "2026-12-23")
    add(cli, "b.example.com")
    add(cli, "www.example.com")
    cli("target", "remove", "www.example.com", answers="y\n")
    cli.clock.elapsed = 2 * 86400
    lines = cli("target", "list").output.splitlines()
    state = {h: next(line for line in lines if line.startswith(h)) for h in (HOST, "b.example.com", "www.example.com")}
    assert "expired" in state[HOST] and "active" in state["b.example.com"] and "removed" in state["www.example.com"]


def test_remove(cli):
    add(cli)
    assert cli("target", "remove", HOST, answers="n\n").exit_code == 1
    assert names(cli) == ["target_added"]
    assert cli("target", "remove", HOST, answers="y\n").exit_code == 0
    assert names(cli) == ["target_added", "target_removed"]
    assert cli("target", "remove", HOST, answers="y\n").exit_code == 1


def test_check_exit_codes(cli):
    add(cli)
    ok = cli("check", HOST)
    assert ok.exit_code == 0 and PUBLIC in ok.output
    no = cli("check", "b.example.com")
    assert no.exit_code == 3 and "not_registered" in no.output and "taoyan target add b.example.com" in no.output
    assert cli("check", "http://x").exit_code == 3


def test_audit_verify(cli):
    add(cli)
    assert cli("audit", "verify").exit_code == 0
    path = cli.root / "var" / "audit.jsonl"
    path.write_text(path.read_text().replace("I own it", "I own xx"))
    r = cli("audit", "verify")
    assert r.exit_code == 1 and "1" in r.output
    r = cli("check", HOST)
    assert r.exit_code == 1 and isinstance(r.exception, SystemExit) and "audit log" in r.output


@pytest.mark.parametrize("args", [("target", "list"), ("check", HOST), ("audit", "verify")])
def test_no_data_folder(cli, args):
    r = cli(*args)
    assert r.exit_code == 1 and "TAOYAN_ROOT" in r.output
    assert list(cli.root.iterdir()) == []


def test_second_process_is_refused(cli):
    add(cli)
    other = StateDir(cli.root)
    other.acquire_lock()
    r = cli("check", HOST)
    assert r.exit_code == 1 and "another TaoYan command is running" in r.output
    other.release_lock()


def test_statement_cannot_inject_terminal_codes(cli):
    r = cli("target", "add", HOST, answers=f"own\x1b[31m\n2026-12-31\n{HOST}\n")
    assert r.exit_code == 1 and names(cli) == []


def test_cut_off_log_says_how_to_go_on(cli):
    add(cli)
    log = cli.root / "var" / "audit.jsonl"
    with log.open("ab") as f:
        f.write(b'{"address":nu')
    for args in (("target", "list"), ("runs",), ("audit", "verify")):
        r = cli(*args)
        assert r.exit_code == 1 and "torn line" in r.output
        command = shlex.split(r.output.strip().splitlines()[-1])
        assert command[:2] == ["mv", str(log)]
    damaged = log.read_bytes()
    log.rename(command[2])
    assert HOST in cli("target", "list").output and cli("audit", "verify").exit_code == 0
    assert (cli.root / "var" / command[2]).read_bytes() == damaged


def test_other_log_problems_do_not_suggest_moving_it(cli):
    add(cli)
    (cli.root / "var" / "audit.jsonl").chmod(0o644)
    r = cli("runs")
    assert r.exit_code == 1 and "private" in r.output and "mv " not in r.output


# --- machines of the owner's own ---

@pytest.mark.parametrize("raw, name", [("localhost", "localhost"), ("127.0.0.1", "localhost"), ("192.168.64.5", "192.168.64.5"),
                                       ("localhost:8000", "localhost")])
def test_add_lab_machine_asks_once(cli, raw, name):
    r = cli("target", "add", raw, answers="y\n")
    assert r.exit_code == 0, r.output
    assert f"Registered {name}" in r.output and "every port" in r.output and "Groq" in r.output
    assert "Why" not in r.output and "Valid until" not in r.output
    assert names(cli) == ["target_added"]
    [line] = cli("target", "list").output.splitlines()
    assert line.startswith(name) and "active" in line and "no end date" in line


@pytest.mark.parametrize("answer", ["n\n", "\n", ""])
def test_lab_machine_needs_a_yes(cli, answer):
    assert cli("target", "add", "localhost", answers=answer).exit_code == 1
    assert names(cli) == []


def test_add_lab_machine_needs_a_terminal(cli):
    cli.monkeypatch.setattr(target, "is_interactive", lambda: False)
    r = cli("target", "add", "localhost", answers="y\n")
    assert r.exit_code == 1 and "terminal" in r.output and names(cli) == []


def test_add_lab_machine_twice(cli):
    cli("target", "add", "localhost", answers="y\n")
    r = cli("target", "add", "127.0.0.1", answers="y\n")
    assert r.exit_code == 1 and "already registered" in r.output and "[y/N]" not in r.output


@pytest.mark.parametrize("raw, hint", [("http://localhost:8000/", "use localhost:8000"), ("0.0.0.0", "use localhost"),
                                       ("8.8.8.8", "hostname"), ("myvm.local", "use its IP")])
def test_wrong_lab_name_gets_a_hint(cli, raw, hint):
    r = cli("target", "add", raw, answers="y\n")
    assert r.exit_code == 2 and hint in r.output and names(cli) == []


def test_remove_lab_machine(cli):
    cli("target", "add", "localhost", answers="y\n")
    assert cli("target", "remove", "127.0.0.1", answers="y\n").exit_code == 0
    assert "removed" in cli("target", "list").output and cli("check", "localhost:8000").exit_code == 3


def test_check_lab_machine(cli):
    add(cli)
    no = cli("check", "localhost:8000")
    assert no.exit_code == 3 and "taoyan target add localhost\n" in no.output
    cli("target", "add", "localhost", answers="y\n")
    assert cli("check", "localhost:8000").output == "allowed: localhost at 127.0.0.1 or ::1, port 8000\n"
    assert cli("check", "localhost").output == "allowed: localhost at 127.0.0.1 or ::1\n"


# --- networks of the owner's own ---

@pytest.fixture
def net(cli):
    cli.network = FakeNetwork(link())
    opener = common.open_core
    cli.monkeypatch.setattr(common, "open_core", lambda *a, **kw: opener(*a, surroundings=cli.network, **kw))
    return cli


def test_add_a_network(net):
    r = net("target", "add", NET, answers="y\n")
    assert r.exit_code == 0, r.output
    for text in (f"Network:  {NET}, through the router at 10.9.8.1", "every device in it", "until 2026-12-30 09:00", "phones",
                 "Groq", "MCP", "Is every device in it yours? [y/N]", f"Registered {NET}", "taoyan scan"):
        assert text in r.output
    [added] = read_audit(net.root)
    assert (added["event"], added["hostname"], added["router"]) == ("target_added", NET, ROUTER)
    [line] = net("target", "list").output.splitlines()
    assert line.startswith(NET) and "active" in line and "ends 2026-12-30 09:00" in line and "at its router" in line


def test_add_a_network_whose_router_is_hidden(net):
    net.network.here = [link(router_id=None)]
    r = net("target", "add", NET, answers="y\n")
    assert r.exit_code == 0, r.output
    before = r.output.partition("Is every device in it yours? [y/N]")[0]
    for text in ("until 2026-12-24 00:00", "the router is at 10.9.8.1", "cannot tell it from another network with the same numbers"):
        assert text in before
    assert read_audit(net.root)[0]["router"] == "unseen 10.9.8.1"
    [line] = net("target", "list").output.splitlines()
    assert "active" in line and "only where the router is at 10.9.8.1" in line


@pytest.mark.parametrize("answer", ["n\n", "\n", "", "maybe\ny\n"])
def test_a_network_needs_a_yes(net, answer):
    assert net("target", "add", NET, answers=answer).exit_code == 1 and names(net) == []


def test_a_network_needs_a_terminal(net):
    net.monkeypatch.setattr(target, "is_interactive", lambda: False)
    assert "terminal" in net("target", "add", NET, answers="y\n").output and names(net) == []


@pytest.mark.parametrize("raw, links, code, why", [
    ("192.168.0.0/16", [link()], 2, "256 addresses"), ("8.8.8.0/24", [link()], 2, "private"),
    ("10.9.7.0/24", [link()], 1, "This computer is in 10.9.8.0/24"), (NET, [], 1, "not connected")])
def test_a_network_that_cannot_be_added(net, raw, links, code, why):
    net.network.here = links
    r = net("target", "add", raw, answers="y\n")
    assert r.exit_code == code and why in r.output and "[y/N]" not in r.output and names(net) == []


def test_the_network_changes_during_the_question(net):
    def answer(*a, **kw):
        net.network.here = [link(router_id=OTHER_ROUTER)]
        return "y"
    net.monkeypatch.setattr(target.typer, "prompt", answer)
    r = net("target", "add", NET)
    assert r.exit_code == 1 and "changed" in r.output and names(net) == []


def test_a_network_twice_and_at_another_place(net):
    net("target", "add", NET, answers="y\n")
    r = net("target", "add", NET, answers="y\n")
    assert r.exit_code == 1 and "already registered" in r.output and "[y/N]" not in r.output
    net.network.here = [link(router_id=OTHER_ROUTER)]
    assert "not here" in net("target", "list").output
    assert net("target", "add", NET, answers="y\n").exit_code == 0
    states = [line.split()[1] for line in net("target", "list").output.splitlines()]
    assert states == ["not", "active"]
    net.clock.elapsed = 8 * 86400
    assert net("target", "list").output.count("expired") == 2
    assert net("target", "remove", NET, answers="y\n").exit_code == 0
    assert net("target", "list").output.count("removed") == 2


def test_check_a_network_and_a_device(net):
    net("target", "add", "localhost", answers="y\n")
    no = net("check", NET)
    assert no.exit_code == 3 and f"If every device in it is yours, register it: taoyan target add {NET}" in no.output
    net("target", "add", NET, answers="y\n")
    assert net("check", NET).output == f"allowed: {NET}\n"
    assert net("check", "10.9.8.20:8000").output == "allowed: 10.9.8.20 at 10.9.8.20, port 8000\n"
    net.network.here = [link(router_id=OTHER_ROUTER)]
    no = net("check", "10.9.8.20")
    assert no.exit_code == 3 and "wrong_network" in no.output


def test_recon_of_a_network_and_its_runs(net):
    net("target", "add", NET, answers="y\n")
    r = net("recon", NET, "--no-ai")
    assert r.exit_code == 3 and f"taoyan scan {NET}" in r.output
    assert net("runs", NET).output == "No runs yet.\n"
