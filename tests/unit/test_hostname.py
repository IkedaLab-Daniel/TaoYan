import pytest

from taoyan.scope.hostname import HostnameError, RegisteredDomain, parse_hostname, registered_domain


@pytest.mark.parametrize("raw, want", [
    ("my-site.example.com", "my-site.example.com"),
    ("My-Site.Example.com", "my-site.example.com"),
    ("bücher.example.com", "xn--bcher-kva.example.com"),
    ("my-app.vercel.app", "my-app.vercel.app"),
    ("example.com", "example.com"),
    ("shop.my-site.com.ph", "shop.my-site.com.ph"),
])
def test_accepts(raw, want):
    assert parse_hostname(raw) == want


@pytest.mark.parametrize("raw", [
    "", " a.com", "a.com ", "a.com.", "localhost", "*.a.com", "a.com:443", "a.com/x", "8.8.8.8", "[::1]",
    "::1", "0x7f.1", "2130706433", "-a.com", "a-.com", "a..com", ".a.com", "u@a.com", "a.com\n", "a_b.com",
    "a.com\x00", 5, None, ["a.com"], "a" * 64 + ".com", "a." * 130 + "com", "app.internal", "nas.local",
    "vercel.app", "com.ph", "com",
])
def test_refuses(raw):
    with pytest.raises(HostnameError):
        parse_hostname(raw)


@pytest.mark.parametrize("raw", ["https://my-site.com/", "http://My-Site.com", "https://my-site.com/a?b=c",
                                 "https://my-site.com:8443/x"])
def test_pasted_url_names_the_hostname(raw):
    with pytest.raises(HostnameError, match="use my-site.com"):
        parse_hostname(raw)


def test_message_never_repeats_control_characters():
    with pytest.raises(HostnameError) as e:
        parse_hostname("https://a\x1b[31m.com/")
    assert "\x1b" not in str(e.value)


def test_registered_domain():
    assert registered_domain("shop.my-site.com.ph") == RegisteredDomain("my-site.com.ph", False)
    assert registered_domain("my-site.com") == RegisteredDomain("my-site.com", False)
    assert registered_domain("my-app.vercel.app") == RegisteredDomain("my-app.vercel.app", True)
