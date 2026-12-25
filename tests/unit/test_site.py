from dataclasses import replace
from datetime import timedelta

import pytest

from fakes import NOW
from taoyan.scope.hostname import HostnameError
from taoyan.scope.models import Target
from taoyan.scope.site import Site, is_local, parse_site, parse_target, site_of


@pytest.mark.parametrize("raw, name", [
    ("A.Example.com", "a.example.com"), ("localhost", "localhost"), ("LOCALHOST", "localhost"),
    ("127.0.0.1", "localhost"), ("::1", "localhost"), ("0:0:0:0:0:0:0:1", "localhost"),
    ("10.0.0.5", "10.0.0.5"), ("172.16.0.1", "172.16.0.1"), ("172.31.255.255", "172.31.255.255"),
    ("192.168.64.5", "192.168.64.5"), ("fd00:0::5", "fd00::5"),
])
def test_targets(raw, name):
    assert parse_target(raw) == name
    assert is_local(name) == (name != "a.example.com")


@pytest.mark.parametrize("raw, hint", [
    ("8.8.8.8", "hostname"), ("172.32.0.1", "hostname"), ("2606:4700::1", "hostname"),
    ("0.0.0.0", "localhost"), ("::", "localhost"),
    ("169.254.169.254", "private"), ("fe80::1", "private"), ("fd00:ec2::254", "private"), ("127.0.0.2", "localhost"),
    ("::ffff:127.0.0.1", ""), ("::ffff:10.0.0.1", ""), ("64:ff9b::a00:1", ""), ("fd00::1%en0", ""), ("224.0.0.1", ""),
    ("100.64.0.1", ""), ("255.255.255.255", ""), ("127.1", ""), ("010.0.0.1", ""), ("2130706433", ""), ("0x7f000001", ""),
    ("localhost.", ""), ("x.localhost", ""), ("myvm", ""), ("myvm.local", "IP"), ("", ""), (None, ""), (7, ""), (b"localhost", ""),
])
def test_not_targets(raw, hint):
    with pytest.raises(HostnameError) as e:
        parse_target(raw)
    assert hint in str(e.value) and str(e.value).isprintable()


@pytest.mark.parametrize("raw, name, port, text", [
    ("localhost:8000", "localhost", 8000, "localhost:8000"), ("127.0.0.1:8000", "localhost", 8000, "localhost:8000"),
    ("[::1]:8000", "localhost", 8000, "localhost:8000"), ("[::1]", "localhost", None, "localhost"),
    ("192.168.64.5:80", "192.168.64.5", 80, "192.168.64.5:80"), ("192.168.64.5", "192.168.64.5", None, "192.168.64.5"),
    ("[fd00::5]:8080", "fd00::5", 8080, "[fd00::5]:8080"), ("fd00::5", "fd00::5", None, "[fd00::5]"),
    ("a.example.com", "a.example.com", None, "a.example.com"),
])
def test_sites(raw, name, port, text):
    site = parse_site(raw)
    assert (site.name, site.port, str(site)) == (name, port, text)
    assert parse_site(text) == site


@pytest.mark.parametrize("raw, hint", [
    ("http://localhost:8000/", "use localhost:8000 instead"), ("https://192.168.64.5/x?y=1", "use 192.168.64.5 instead"),
    ("http://127.0.0.1:8000", "use 127.0.0.1:8000 instead"), ("https://a.example.com/x", "use a.example.com instead"),
    ("0.0.0.0:8000", "use localhost:8000"), ("[::]:8000", "use localhost:8000"), ("http://0.0.0.0:8000/", "use localhost:8000"),
    ("0.0.0.0:x", "use localhost"), ("a.example.com:8080", "port"), ("a.example.com:443", "port"),
    ("localhost:0", "port"), ("localhost:65536", "port"), ("localhost:", "port"), ("localhost:x", "port"),
    ("localhost:8000/admin", "port"), ("localhost:80:80", ""), ("localhost: 8000", "port"), ("localhost:٨٠", "port"),
    ("me@localhost:8000", ""), ("[::1:8000", ""), ("[localhost]:80", ""), ("http://[bad", ""), ("8.8.8.8:80", "hostname"), (None, ""),
])
def test_not_sites(raw, hint):
    with pytest.raises(HostnameError) as e:
        parse_site(raw)
    assert hint in str(e.value) and str(e.value).isprintable()


@pytest.mark.parametrize("url, name, port", [
    ("http://localhost:8000/x", "localhost", 8000), ("http://127.0.0.1/", "localhost", 80), ("https://[::1]/", "localhost", 443),
    ("https://a.example.com/x?y#z", "a.example.com", 443), ("http://A.example.com:80", "a.example.com", 80),
    ("https://a.example.com:8443/", "a.example.com", 8443),
])
def test_site_of_a_url(url, name, port):
    assert site_of(url) == Site(name, port)


@pytest.mark.parametrize("url", ["ftp://localhost/", "//localhost/", "localhost:8000", "http://me@localhost/", "http://",
                                 "http://localhost:0/", "http://localhost:99999/", "http://local host/", "http://localhost\\@x/",
                                 "http://[::1", "http://8.8.8.8/", "http://169.254.169.254/", "http://2130706433/", "", None, 7])
def test_site_of_refuses(url):
    with pytest.raises(HostnameError):
        site_of(url)


@pytest.mark.parametrize("site, url, inside", [
    ("localhost:8000", "http://localhost:8000/x", True), ("localhost:8000", "https://localhost:8000/x", True),
    ("localhost:8000", "http://127.0.0.1:8000/x", True), ("localhost:8000", "http://[::1]:8000/", True),
    ("localhost:8000", "http://localhost/", False), ("localhost:8000", "http://localhost:9200/", False),
    ("localhost:8000", "http://192.168.64.5:8000/", False), ("localhost:80", "http://localhost/", True),
    ("192.168.64.5", "http://192.168.64.5/", True), ("192.168.64.5", "https://192.168.64.5/", True),
    ("192.168.64.5", "http://192.168.64.5:8080/", False), ("192.168.64.5", "http://192.168.64.5:443/", False),
    ("a.example.com", "https://a.example.com/x", True), ("a.example.com", "http://a.example.com/x", True),
    ("a.example.com", "https://a.example.com:443/x", True), ("a.example.com", "https://a.example.com:8443/x", False),
    ("a.example.com", "http://www.example.com/", False), ("a.example.com", "https://me@a.example.com/", False),
    ("a.example.com", "mailto:x@a.example.com", False), ("a.example.com", "http://[bad", False), ("a.example.com", "", False),
])
def test_covers(site, url, inside):
    assert parse_site(site).covers(url) is inside


def test_active():
    day = timedelta(days=1)
    public = Target(1, "a.example.com", "x", NOW, NOW + day, NOW, None)
    assert public.active(NOW) and not public.active(NOW - day) and not public.active(NOW + day)
    lab = Target(1, "localhost", "", NOW, None, NOW, None)
    assert lab.active(NOW + 10_000 * day) and not lab.active(NOW - day)
    # A public entry without an end date can only be damaged data.
    assert not replace(public, valid_until=None).active(NOW)


@pytest.mark.parametrize("raw, origin", [("127.0.0.1:8000", "http://127.0.0.1:8000"), ("[::1]:8000", "http://[::1]:8000"),
                                         ("LOCALHOST:8000", "http://localhost:8000"), ("192.168.64.5", "http://192.168.64.5"),
                                         ("A.example.com", "http://a.example.com")])
def test_origin_keeps_the_spelling_that_was_typed(raw, origin):
    assert parse_site(raw).origin("http") == origin
    assert site_of(origin + "/x").origin("http").removesuffix(":80") == origin


def test_spelling_does_not_make_another_site():
    assert parse_site("127.0.0.1:8000") == parse_site("localhost:8000") and str(parse_site("[::1]:8000")) == "localhost:8000"
