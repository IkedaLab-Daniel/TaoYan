import shlex
from functools import partial

import pytest
from typer.testing import CliRunner

from conftest import read_audit
from fakes import PUBLIC
from taoyan.cli import common, target
from taoyan.cli.main import app
from taoyan.state import StateDir
from taoyan.tools.run import open_core

HOST = "a.example.com"


@pytest.fixture
def cli(tmp_path, clock, resolver, monkeypatch):
    monkeypatch.setenv("TAOYAN_ROOT", str(tmp_path))
    monkeypatch.setattr(common, "open_core", partial(open_core, clock=clock, resolver=resolver))
    monkeypatch.setattr(target, "_is_interactive", lambda: True)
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
    cli.monkeypatch.setattr(target, "_is_interactive", lambda: False)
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
