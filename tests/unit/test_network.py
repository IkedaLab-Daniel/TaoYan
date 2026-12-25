import pytest

from taoyan.scope.hostname import HostnameError
from taoyan.scope.site import as_network


@pytest.mark.parametrize("raw, name", [
    ("192.168.254.0/24", "192.168.254.0/24"), ("192.168.254.174/24", "192.168.254.0/24"), ("10.0.0.0/25", "10.0.0.0/25"),
    ("172.16.5.0/30", "172.16.5.0/30"), ("a.example.com", None), ("192.168.254.20", None), ("192.168.64.5/shop", None),
    ("http://192.168.254.0/24", None), ("192.168.254.0/24 ", None), ("", None), (None, None), (5, None)])
def test_as_network(raw, name):
    assert as_network(raw) == name


@pytest.mark.parametrize("raw, why", [
    ("8.8.8.0/24", "private"), ("127.0.0.0/24", "private"), ("169.254.0.0/24", "private"), ("0.0.0.0/0", "private"),
    ("192.168.0.0/16", "256 addresses"), ("10.0.0.0/23", "256 addresses"), ("192.168.254.20/32", "one machine"),
    ("192.168.254.20/31", "one machine"), ("192.168.254.0/33", "write it like"), ("999.1.1.0/24", "write it like")])
def test_a_network_that_cannot_be_registered(raw, why):
    with pytest.raises(HostnameError, match=why):
        as_network(raw)
