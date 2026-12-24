import json
import signal

import pytest

from fakes import PUBLIC, FakeClock, FakeNetwork, FakeResolver
from taoyan.tools import run
from taoyan.tools.browser import NotInstalled
from taoyan.tools.results import NO_PLAYWRIGHT


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def resolver():
    return FakeResolver({"a.example.com": [PUBLIC], "b.example.com": [PUBLIC], "www.example.com": [PUBLIC]})


def read_audit(root):
    path = root / "var" / "audit.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


@pytest.fixture
def web():
    from web_server import WebServer
    server = WebServer("a.example.com", "www.example.com")
    yield server
    server.close()


@pytest.fixture
def lab_server():
    """Starts apps on this computer: lab_server("::1", secure=True)."""
    from web_server import LabServer
    servers = []

    def start(*args, **kw):
        servers.append(LabServer(*args, **kw))
        return servers[-1]
    yield start
    for server in servers:
        server.close()


@pytest.fixture(autouse=True)
def no_real_browser(monkeypatch):
    """Only tests that ask for a browser get one."""
    def open_page(url, give):
        raise NotInstalled(NO_PLAYWRIGHT)
    monkeypatch.setattr(run, "open_page", open_page)


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """No test learns or uses the network that this computer is really in."""
    monkeypatch.setattr(run, "SystemNetwork", FakeNetwork)


@pytest.fixture(autouse=True)
def no_real_key(monkeypatch):
    """No test may use the owner's Groq quota."""
    monkeypatch.delenv("GROQ_API_KEY", raising=False)


@pytest.fixture
def ctrl_c():
    """Presses it. Programs in the background of a script start with it ignored, also the tests."""
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield lambda: signal.raise_signal(signal.SIGINT)
    signal.signal(signal.SIGINT, before)
