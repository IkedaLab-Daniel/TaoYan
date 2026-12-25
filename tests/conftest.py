import json

import pytest

from fakes import PUBLIC, FakeClock, FakeResolver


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


@pytest.fixture(autouse=True)
def no_real_key(monkeypatch):
    """No test may use the owner's Groq quota."""
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
