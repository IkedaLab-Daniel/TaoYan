"""`taoyan mcp`: the setup text, and the real program over a real connection."""
import json
import os
import shlex
import signal
import subprocess
import sys
import time

import anyio
import pytest
from mcp import Client, StdioServerParameters
from typer.testing import CliRunner

from taoyan.cli import mcp as command
from taoyan.cli.main import app
from taoyan.tools.browser import NotInstalled, open_page
from taoyan.tools.run import open_core
from web_server import Page

HTML = [("Content-Type", "text/html")]


@pytest.fixture
def terminal(monkeypatch):
    monkeypatch.setattr(command, "_at_terminal", lambda: True)


def test_the_setup_text(tmp_path, terminal, monkeypatch):
    root = tmp_path / "my TaoYan"
    root.mkdir()
    monkeypatch.setenv("TAOYAN_ROOT", str(root))
    r = CliRunner().invoke(app, ["mcp"])
    assert r.exit_code == 0 and "Anthropic" in r.output
    [line] = [line for line in r.output.splitlines() if "claude mcp add" in line]
    assert shlex.split(line) == ["claude", "mcp", "add", "taoyan", "-e", f"TAOYAN_ROOT={root}", "--",
                                 os.path.join(sys.prefix, "bin", "taoyan"), "mcp"]
    assert os.path.exists(shlex.split(line)[-2])
    rules = json.loads(r.output[r.output.index("{"):r.output.rindex("}") + 1])["permissions"]
    assert rules["ask"] == ["mcp__taoyan__recon", "mcp__taoyan__scan"] and not set(rules["ask"]) & set(rules["allow"])
    assert {f"Read(/{root}/var/**)", f"Edit(/{root}/var/**)", f"Read(/{root}/.env)"} < set(rules["deny"])
    assert list(root.iterdir()) == []
    warning = f"There is no TaoYan data in {root}"
    assert warning in r.output
    (root / "var").mkdir()
    assert warning not in CliRunner().invoke(app, ["mcp"]).output


@pytest.mark.parametrize("at_terminal", [True, False])
def test_without_the_package(monkeypatch, at_terminal):
    monkeypatch.setattr(command, "_at_terminal", lambda: at_terminal)
    monkeypatch.delitem(sys.modules, "taoyan.mcp_server", raising=False)
    monkeypatch.setitem(sys.modules, "mcp", None)
    monkeypatch.setitem(sys.modules, "mcp.server", None)
    r = CliRunner().invoke(app, ["mcp"])
    assert r.exit_code == 1 and "pip install -r requirements-mcp.lock" in r.output


# --- the real program ---

@pytest.fixture
def lab(tmp_path, lab_server):
    with open_core(tmp_path, create=True) as core:
        core.add_local_target("localhost")
    app = lab_server()
    app.pages["/"] = Page(200, '<title>My shop</title><a href="/slow">a</a><a href="/next">b</a>', HTML)
    app.pages["/slow"] = Page(200, "slow", HTML, delay=1.5)
    app.pages["/next"] = Page(200, "next", HTML)
    app.name = f"localhost:{app.port}"
    return app


def program(root):
    """How a client starts it. Its temporary folders are in `root`, so that what is left can be found."""
    return StdioServerParameters(command=sys.executable, args=["-c", "from taoyan.cli.main import app; app()", "mcp"],
                                 env={"TAOYAN_ROOT": str(root), "TMPDIR": str(root)})


def opened(lab):
    return [path for _, _, path, _ in lab.seen]


def test_the_real_program_answers_and_can_be_given_up(tmp_path, lab):
    async def main():
        async with Client(program(tmp_path)) as client:
            first = (await client.call_tool("recon", {"target": lab.name})).content[0].text
            scope = anyio.CancelScope()

            async def give_up():
                with anyio.fail_after(10):
                    while "/slow" not in opened(lab):
                        await anyio.sleep(0.05)
                scope.cancel()
            async with anyio.create_task_group() as group:
                group.start_soon(give_up)
                with scope:
                    await client.call_tool("open_pages", {"run": first.split()[1], "paths": ["/slow", "/next"]})
            return first, scope.cancelled_caught, (await client.call_tool("list_runs", {})).content[0].text
    first, given_up, listed = anyio.run(main)
    assert "My shop" in first and given_up and "interrupted" in listed
    assert "/slow" in opened(lab) and "/next" not in opened(lab)


def test_refused_targets_and_no_data(tmp_path):
    async def main():
        async with Client(program(tmp_path)) as client:
            return await client.call_tool("recon", {"target": "localhost:1"})
    result = anyio.run(main)
    assert result.is_error and "TAOYAN_ROOT" in result.content[0].text and list(tmp_path.iterdir()) == []


def processes():
    lines = subprocess.run(["ps", "-axwwo", "pid=,ppid=,command="], capture_output=True, text=True).stdout.splitlines()
    return [(int(pid), int(parent), command) for pid, parent, command in (line.split(None, 2) for line in lines)]


@pytest.fixture
def chrome():
    try:
        open_page("http://localhost:4567/", lambda asked: None)
    except NotInstalled:
        pytest.skip("no browser")
    except Exception:
        pass


@pytest.mark.parametrize("pauses", [(0.1, 0.4), ()], ids=["as the Claude CLI does", "killed at once"])
def test_nothing_is_left_when_the_client_ends_it(tmp_path, lab, chrome, pauses):
    """In the middle of a page that never stops."""
    lab.pages["/"] = Page(200, "<title>x</title><script>while (true);</script>", HTML)

    def browser():
        return [p for p in processes() if str(tmp_path) in p[2]]

    async def main():
        async with Client(program(tmp_path)) as client, anyio.create_task_group() as group:
            async def call():
                with pytest.raises(Exception):      # the connection is gone
                    await client.call_tool("recon", {"target": lab.name})
            group.start_soon(call)
            with anyio.fail_after(15):
                while not browser():
                    await anyio.sleep(0.1)
            await anyio.sleep(0.5)
            [server] = [pid for pid, parent, line in processes() if parent == os.getpid() and "app()" in line]
            for number, pause in zip((signal.SIGINT, signal.SIGTERM), pauses):
                try:
                    os.kill(server, number)
                except ProcessLookupError:
                    break
                await anyio.sleep(pause)
            try:
                os.kill(server, signal.SIGKILL)
            except ProcessLookupError:
                pass
    anyio.run(main)
    until = time.monotonic() + 10
    while (browser() or list(tmp_path.glob("taoyan-browser-*"))) and time.monotonic() < until:
        time.sleep(0.1)
    assert browser() == [] and list(tmp_path.glob("taoyan-browser-*")) == []
    with open_core(tmp_path) as core:
        assert [r.status for r in core.store.runs()] == ["interrupted"]
