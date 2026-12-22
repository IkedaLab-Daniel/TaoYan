import pytest

from taoyan.tools.lookup_client import LookupUnavailable
from taoyan.tools.subdomains import subdomain_enum
from test_whois import Client

HOST = "a.example.com"


def entry(*names):
    return {"common_name": names[0], "name_value": "\n".join(names)}


def enum(answer):
    client = Client(answer)
    return client, subdomain_enum(client, "r1", HOST)


def test_names_below_the_host():
    client, out = enum([entry("x.a.example.com", "Y.a.example.com"), entry("x.a.example.com")])
    assert client.asked == ["https://crt.sh/?q=%25.a.example.com&output=json"]
    assert (out.status, out.data.names, out.data.total, out.data.truncated) == (
        "ok", ["x.a.example.com", "y.a.example.com"], 2, False)
    assert out.candidates == (("crt.sh", "x.a.example.com"), ("crt.sh", "y.a.example.com"))


def test_stays_below_host():
    _, out = enum([entry("*.a.example.com", HOST, "example.com", "b.example.com", "evil.net", "xa.example.com",
                         "me@a.example.com", "bad name.a.example.com", "\x1b[1m.a.example.com", "", "ok.a.example.com")])
    assert out.data.names == ["ok.a.example.com"]


def test_limit():
    _, out = enum([entry(f"h{i:04}.a.example.com") for i in range(700)])
    assert (len(out.data.names), out.data.total, out.data.truncated) == (500, 700, True)
    assert len(out.candidates) == 500


def test_nothing_found():
    _, out = enum([])
    assert (out.status, out.data.names) == ("ok", [])


def test_service_down():
    _, out = enum(LookupUnavailable("timed out"))
    assert out.status == "unavailable" and "timed out" in out.detail


@pytest.mark.parametrize("answer", [{}, None, "x", [1, None, {}, {"name_value": 5, "common_name": []}]])
def test_odd_answers(answer):
    _, out = enum(answer)
    assert out.status in ("ok", "unavailable")
