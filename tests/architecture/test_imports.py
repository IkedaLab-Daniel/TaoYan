"""The import rules that keep the core free of AI code, and network access in one place."""
import ast
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[2] / "src" / "taoyan"

CORE = {"scope", "audit", "tools", "store", "state.py"}
AI = {"langgraph", "langchain", "langchain_core", "langchain_groq", "groq", "langsmith"}
NETWORK = {"socket", "ssl", "http", "urllib.request", "asyncio", "httpx", "httpcore", "requests", "dns"}
# Only these files may import it: it runs in a process of its own, and TaoYan works without the package.
ONLY_IN = {"playwright": {"tools/browser_process.py"}, "subprocess": {"tools/browser.py", "tools/neighbours.py"},
           "mcp": {"mcp_server.py"}, "rich": {"cli/look.py", "cli/lab.py"}}
TOOLS_FOR_ALL = {"taoyan.tools.run", "taoyan.tools.results"}


def imported(source: str) -> set[str]:
    """Every module named in an import anywhere in `source`, inside functions too."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                names.add("<relative>")
            else:
                names |= {node.module, *(f"{node.module}.{a.name}" for a in node.names)}
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in (
                "import_module", "__import__"):
            names.add("<dynamic>")
    return names


def under(name: str, roots: set[str]) -> bool:
    return any(name == r or name.startswith(r + ".") for r in roots)


def check_source(path: str, source: str) -> list[str]:
    part = path.split("/")[0]
    found = []
    for name in sorted(imported(source)):
        if name in ("<relative>", "<dynamic>"):
            found.append(f"{path}: {name} import")
        if part in CORE and (under(name, AI) or under(name, {"taoyan.agents", "taoyan.llm", "taoyan.cli"})):
            found.append(f"{path}: the core imports {name}")
        if part == "mcp_server.py" and under(name, AI | {"taoyan.llm", "taoyan.cli"}):
            found.append(f"{path}: the server imports {name}")
        if part in ("agents", "cli", "mcp_server.py") and under(name, {"taoyan.tools"}) and name != "taoyan.tools" \
                and not under(name, TOOLS_FOR_ALL):
            found.append(f"{path}: imports the tool {name}")
        if part not in ("tools", "llm") and under(name, NETWORK):
            found.append(f"{path}: network import {name}")
        if any(under(name, {package}) and path not in places for package, places in ONLY_IN.items()):
            found.append(f"{path}: {name} is not for this file")
    return found


def violations(pkg: Path) -> list[str]:
    return [v for f in sorted(pkg.rglob("*.py"))
            for v in check_source(f.relative_to(pkg).as_posix(), f.read_text())]


def test_core_never_imports_ai():
    assert len(list(PKG.rglob("*.py"))) > 5
    assert violations(PKG) == []


@pytest.mark.parametrize("path, source", [
    ("tools/x.py", "import langgraph"),
    ("tools/x.py", "from langchain_core.messages import HumanMessage"),
    ("scope/x.py", "from taoyan.llm import provider"),
    ("store/x.py", "from taoyan import agents"),
    ("scope/x.py", "import httpx"),
    ("state.py", "import socket"),
    ("scope/network.py", "import subprocess"),
    ("agents/x.py", "from taoyan.tools.http import url_recon"),
    ("agents/x.py", "from taoyan.tools import http"),
    ("agents/recon/x.py", "from taoyan.tools.site_client import SiteClient"),
    ("cli/x.py", "def f():\n    import httpx"),
    ("cli/x.py", "from ..tools import http"),
    ("tools/browser.py", "from playwright.sync_api import sync_playwright"),
    ("tools/x.py", "import subprocess"),
    ("tools/x.py", "from mcp.server import MCPServer"),
    ("cli/mcp.py", "import mcp"),
    ("cli/show.py", "from rich.table import Table"),
    ("tools/x.py", "import rich"),
    ("mcp_server.py", "from rich.text import Text"),
    ("mcp_server.py", "from taoyan.llm.settings import load_settings"),
    ("mcp_server.py", "from taoyan.tools.http import url_recon"),
    ("mcp_server.py", "import httpx"),
    ("agents/x.py", "import importlib\nimportlib.import_module('httpx')"),
])
def test_checker_catches(path, source):
    assert check_source(path, source) != []


@pytest.mark.parametrize("path, source", [
    ("tools/site_client.py", "import httpx, asyncio, ssl"),
    ("llm/provider.py", "from langchain_groq import ChatGroq"),
    ("agents/recon/graph.py", "from langgraph.graph import StateGraph\nfrom taoyan.tools.run import Core"),
    ("cli/recon.py", "from taoyan.tools.results import CheckResult\nfrom taoyan.agents import fixed"),
    ("scope/x.py", "from urllib.parse import urlsplit"),
    ("tools/browser_process.py", "from playwright.sync_api import sync_playwright"),
    ("tools/browser.py", "import subprocess"),
    ("tools/neighbours.py", "import socket, subprocess"),
    ("mcp_server.py", "from mcp.server import MCPServer\nfrom taoyan.agents.facts import facts"),
    ("cli/mcp.py", "from taoyan.mcp_server import make_server"),
    ("cli/lab.py", "from rich.live import Live"),
])
def test_checker_allows(path, source):
    assert check_source(path, source) == []
