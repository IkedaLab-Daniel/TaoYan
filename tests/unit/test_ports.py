"""The connections of a scan, with real ones to this computer and none to another."""
import asyncio
import gc
import socket
import time
from ipaddress import ip_address
from types import SimpleNamespace

import pytest

from lan import NameServer, Service
from taoyan.tools import ports
from taoyan.tools.ports import MAX_KEPT, Connections
from web_server import Page, closed_port

HERE = ip_address("127.0.0.1")


@pytest.fixture
def service():
    made = []

    def start(*a, kind=Service, **kw):
        made.append(kind(*a, **kw))
        return made[-1]
    yield start
    for s in made:
        s.close()


def go(work, stopped=lambda: False, connector=None):
    """The result of one method of Connections, and how long it took."""
    began = time.monotonic()
    result = asyncio.run(work(Connections(stopped, connector)))
    return result, time.monotonic() - began


def look(*wanted, **kw):
    return go(lambda c: c.open_ports(HERE, wanted, 100), **kw)


def test_open_closed_and_what_it_says(service):
    ssh, mute, shut = service(b"SSH-2.0-OpenSSH_10.2\r\n"), service(), closed_port()
    got, took = look(ssh.port, shut, mute.port)
    assert got.said == {ssh.port: b"SSH-2.0-OpenSSH_10.2\r\n", mute.port: b""}
    assert (got.tried, got.refused, got.unreachable, got.more, got.complete) == (3, 1, 0, 0, True) and took < 2
    assert not any(ssh.got) and not any(mute.got)       # nothing was sent


def test_one_that_never_stops_talking(service):
    endless = service(b"", endless=True)
    got, took = look(endless.port)
    assert 0 < len(got.said[endless.port]) <= 512 and took < 2


@pytest.mark.parametrize("error, refused, unreachable", [
    (TimeoutError(), 0, 0), (ConnectionRefusedError(), 1, 0), (ConnectionResetError(), 1, 0),
    (OSError(65, "No route to host"), 0, 1), (OSError(64, "Host is down"), 0, 1), (OSError(24, "Too many open files"), 0, 0)])
def test_ports_without_an_answer(error, refused, unreachable):
    def connector(address, port):
        raise error
    got, _ = look(1, connector=connector)
    assert (got.said, got.tried, got.refused, got.unreachable) == ({}, 1, refused, unreachable)


def test_a_silent_port_takes_one_second():
    with socket.socket() as s:          # taken, but not listening: macOS lets a connection to it wait
        s.bind(("127.0.0.1", 0))
        got, took = look(s.getsockname()[1])
    assert got.said == {} and took < 1.6


@pytest.mark.parametrize("own, other, itself", [
    (("127.0.0.1", 50000), ("127.0.0.1", 50000), True), (("127.0.0.1", 50001), ("127.0.0.1", 50000), False),
    (("::1", 50000, 0, 0), ("::1", 50000, 0, 0), True)])
def test_a_connection_to_itself(own, other, itself):
    """Linux can give a connection the very port as its own that it goes to. macOS refuses that."""
    assert ports._is_itself(SimpleNamespace(getsockname=lambda: own, getpeername=lambda: other)) is itself


def test_it_ends_within_a_second_when_it_is_stopped():
    began = time.monotonic()
    got, took = look(*range(1, 65536), stopped=lambda: time.monotonic() - began > 0.5)
    assert not got.complete and took < 1.5 and 0 < got.tried < 65535


def test_stopped_while_ports_are_silent(service):
    mute = service()

    def connector(address, port):
        return "127.0.0.1", mute.port
    began = time.monotonic()
    got, took = look(*range(1, 2000), stopped=lambda: time.monotonic() - began > 0.3, connector=connector)
    assert not got.complete and took < 1


def test_no_more_than_so_many_at_once(service):
    mute, now, most = service(), 0, 0
    real = Connections._try

    async def counted(self, *a, **kw):
        nonlocal now, most
        now += 1
        most = max(most, now)
        try:
            return await real(self, *a, **kw)
        finally:
            now -= 1
    with pytest.MonkeyPatch.context() as m:
        m.setattr(Connections, "_try", counted)
        go(lambda c: c.open_ports(HERE, range(1, 60), 20), connector=lambda a, p: ("127.0.0.1", mute.port))
    assert most == 20


def test_a_device_that_accepts_every_port(service):
    mute = [service() for _ in range(10)]   # macOS resets connections when more than 128 wait at one service
    got, took = look(*range(1, 1001), connector=lambda address, port: ("127.0.0.1", mute[port % 10].port))
    assert len(got.said) == MAX_KEPT == 100 and got.more == 900 and took < 4


def test_progress():
    seen = []
    go(lambda c: c.open_ports(HERE, range(1, 20000), 200, lambda now: seen.append(now.tried)))
    assert seen == sorted(seen) and seen[-1] <= 19999 and len(seen) >= 1


def test_which_addresses_answer(service):
    mute = service()

    def connector(address, port):
        assert port == 80
        match str(address):
            case "10.9.8.1": return "127.0.0.1", mute.port
            case "10.9.8.2": raise ConnectionRefusedError
            case _: raise TimeoutError
    got, _ = go(lambda c: c.answering((ip_address(f"10.9.8.{i}") for i in range(1, 5)), 80, 100), connector=connector)
    assert {str(ip) for ip in got} == {"10.9.8.1", "10.9.8.2"}


def test_an_answer_that_came_while_the_scan_was_busy_counts(service):
    """Each address is recorded in the audit log first. On a busy computer, 100 of these take longer than an answer
    may take."""
    mute, shut = service(b"SSH-2.0-x\r\n"), closed_port()

    def recorded():
        for i in range(1, 101):
            time.sleep(0.025)
            yield ip_address(f"10.9.8.{i}")
    got, _ = go(lambda c: c.answering(recorded(), 80, 100), connector=lambda address, port: (
        "127.0.0.1", mute.port if int(address) % 2 else shut))
    assert len(got) == 100


@pytest.mark.parametrize("words", [b"SSH-2.0-x\r\n", b""])
def test_first_words_that_came_while_the_scan_was_busy_count(service, words):
    here = service(words)
    got, _ = go(lambda c: c.open_ports(HERE, [here.port, 1], 2), connector=lambda address, port: (
        ("127.0.0.1", port) if port > 1 else time.sleep(1.2) or ("127.0.0.1", here.port)))
    assert got.said == {here.port: words, 1: words}


def test_nothing_is_complained_about_after_a_stop(service, caplog):
    """Python reports a failed task that nobody waited for, for example a refusal in the moment of the stop."""
    shut, until = closed_port(), time.monotonic() + 0.6
    for _ in range(3):
        got, _ = go(lambda c: c.open_ports(HERE, range(1, 65536), 200), stopped=lambda: time.monotonic() > until,
                    connector=lambda address, port: ("127.0.0.1", shut))
        gc.collect()
        assert not got.complete and got.refused
    assert caplog.records == []


def test_a_problem_in_the_scan_itself_is_not_hidden():
    def broken():
        yield HERE
        raise RuntimeError("the scope check failed")
    with pytest.raises(RuntimeError):
        go(lambda c: c.answering(broken(), closed_port(), 10))


# --- web pages ---

HTML = [("Content-Type", "text/html"), ("Server", "nginx/1.24.0")]


@pytest.mark.parametrize("kw, scheme", [({}, "http"), ({"secure": True}, "https"), ({"both": True}, "http")])
def test_the_web_page_of_a_port(lab_server, kw, scheme):
    app = lab_server(**kw)
    app.pages["/"] = Page(200, "<title>Home</title>", HTML)
    page, _ = go(lambda c: c.web(HERE, app.port, "localhost"))
    assert page.url == f"{scheme}://localhost:{app.port}/" and page.status == 200 and page.header("server") == "nginx/1.24.0"
    assert app.seen[0][1:3] == (f"localhost:{app.port}", "/")


def test_https_that_answers_http_with_an_error(lab_server):
    app = lab_server(both=True)
    app.pages["http", "/"], app.pages["https", "/"] = Page(400, "use https"), Page(200, "<title>Safe</title>", HTML)
    page, _ = go(lambda c: c.web(HERE, app.port, "localhost"))
    assert page.url.startswith("https") and page.status == 200


def test_a_slow_app_gets_three_seconds(lab_server):
    app = lab_server()
    app.pages["/"] = Page(200, "x", delay=2.0)
    assert go(lambda c: c.web(HERE, app.port, "localhost"))[0].status == 200


@pytest.mark.parametrize("first", [b"", b"-ERR unknown command\r\n"])
def test_no_web_page(service, first):
    page, took = go(lambda c: c.web(HERE, service(first).port, "localhost"))
    assert page is None and took < 7


# --- names ---

@pytest.mark.parametrize("server, name", [
    ({"name": "Marks-MacBook.local"}, "Marks-MacBook.local"), ({}, None), ({"raw": b"nonsense"}, None), ({"raw": b""}, None),
    ({"raw": b"\x00" * 12}, None)])
def test_the_name_of_a_device(service, server, name):
    there = service(kind=NameServer, **server)
    got, took = go(lambda c: c.name(ip_address("10.9.8.20")), connector=lambda address, port: ("127.0.0.1", there.port))
    assert got == name and took < 1.6


def test_a_name_from_nobody():
    assert go(lambda c: c.name(HERE), connector=lambda address, port: ("127.0.0.1", closed_port()))[0] is None
