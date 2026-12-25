"""`taoyan mcp`: recon as tools for an AI app, such as the Claude CLI. The tools are in `mcp_server.py`."""
from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path

import typer

from taoyan.cli.common import data_root, fail

_SETUP = """This is TaoYan's MCP server. An AI app starts it, for example the Claude CLI.

1. In the folder where you want to use it, run:

{add}

2. Put these rules into .claude/settings.local.json in that folder. Claude then asks you before every recon
   and every scan:

{rules}

Results go to the company behind the app, for Claude that is Anthropic. Runs made with --no-ai are left out.
Claude can also run commands on this computer, and TaoYan cannot check those. Do not use this server while
Claude's permission questions are turned off."""


def _at_terminal() -> bool:
    return sys.stdin.isatty()


def _setup(root: Path, program: Path) -> str:
    add = shlex.join(["claude", "mcp", "add", "taoyan", "-e", f"TAOYAN_ROOT={root}", "--", str(program), "mcp"])
    # `//` starts an absolute path in these rules.
    rules = {"permissions": {
        "allow": [f"mcp__taoyan__{tool}" for tool in ("list_targets", "open_pages", "list_runs", "show_run")],
        "ask": ["mcp__taoyan__recon", "mcp__taoyan__scan"],
        "deny": ["Bash(taoyan *)", "Bash(*bin/taoyan *)", f"Read(/{root}/var/**)", f"Edit(/{root}/var/**)",
                 f"Read(/{root}/.env)"]}}
    return _SETUP.format(add=add, rules=json.dumps(rules, indent=2, ensure_ascii=False))


def mcp() -> None:
    """Let an AI app such as the Claude CLI plan a recon. Run it in a terminal to see how to set it up."""
    try:
        from taoyan.mcp_server import make_server
    except ModuleNotFoundError as e:
        if (e.name or "").split(".")[0] != "mcp":
            raise
        fail("the MCP package is not installed; run: .venv/bin/pip install -r requirements-mcp.lock")
    if _at_terminal():
        root = data_root()
        typer.echo(_setup(root, Path(sys.prefix) / "bin" / "taoyan"))
        if not (root / "var").is_dir():
            typer.echo(f"\nThere is no TaoYan data in {root}. If that is not your TaoYan folder, run this again from there.\n"
                       "If it is, register a target first: taoyan target add localhost")
        return
    try:
        make_server(data_root()).run("stdio")
    except KeyboardInterrupt:
        pass
