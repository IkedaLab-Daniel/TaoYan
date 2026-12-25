"""When everything is printed as plain lines, and what those look like."""
import sys

import pytest
from typer.testing import CliRunner

from taoyan.cli.look import Look, Report, choose
from taoyan.cli.main import app


def report(**kw):
    return Report(**{"id": "1a2b3c4d" * 4, "name": "localhost:8000", "head": [], "devices": [], "blocks": []} | kw)


def test_plain_without_a_terminal():
    assert not sys.stdout.isatty() and type(choose(plain=False)) is Look


def test_plain_when_asked(monkeypatch):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    assert type(choose(plain=True)) is Look


@pytest.mark.parametrize("command", ["chat", "recon", "scan", "show"])
def test_the_switch(command):
    r = CliRunner().invoke(app, [command, "--help"], env={"COLUMNS": "200"})
    assert r.exit_code == 0 and "--plain" in r.output


def test_a_report_in_plain_lines(capsys):
    blocks = [["[1] url_recon: ok", "    http://localhost:8000/  200"], [], ["The end"]]
    Look().report(report(head=["2026-12-24 10:12  completed", "Note: reached a limit"], blocks=blocks))
    assert capsys.readouterr().out == (
        "localhost:8000  2026-12-24 10:12  completed\nNote: reached a limit\n\n[1] url_recon: ok\n"
        "    http://localhost:8000/  200\n\nThe end\n")


def test_a_report_right_after_a_run(capsys):
    Look().report(report(blocks=[["Forms found:"]]), "Saved. To see it again: taoyan show 1a2b3c4d")
    assert capsys.readouterr().out == "\nForms found:\n\nSaved. To see it again: taoyan show 1a2b3c4d\n"
