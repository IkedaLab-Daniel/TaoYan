from ipaddress import ip_address

import pytest

from taoyan.scope.address import choose_address, is_public
from taoyan.scope.models import Denied, Reason


@pytest.mark.parametrize("ip", [
    "10.0.0.1", "172.16.0.1", "192.168.1.1", "127.0.0.1", "169.254.169.254", "100.100.100.200",
    "168.63.129.16", "192.0.0.192", "0.0.0.0", "224.0.0.1", "240.0.0.1", "255.255.255.255", "203.0.113.5",
    "198.18.0.1", "::1", "::", "fe80::1", "fc00::1", "fd00:ec2::254", "fec0::1", "ff0e::1", "2001:db8::1",
    "::ffff:10.0.0.1", "::ffff:168.63.129.16", "64:ff9b::a00:1", "64:ff9b::a9fe:a9fe", "64:ff9b:1::1",
    "2002:a00:1::", "2002:808:808::", "2001:0:4136:e378:8000:63bf:3fff:fdd2", "::7f00:1", "::808:808",
])
def test_not_public(ip):
    assert is_public(ip_address(ip)) is False


@pytest.mark.parametrize("ip", ["8.8.8.8", "76.76.21.21", "2606:4700::1111", "::ffff:8.8.8.8", "64:ff9b::808:808"])
def test_public(ip):
    assert is_public(ip_address(ip)) is True


def ips(*texts):
    return [ip_address(t) for t in texts]


def test_choose_prefers_ipv4():
    assert choose_address(ips("2606:4700::1111", "8.8.8.8", "8.8.4.4")) == ip_address("8.8.8.8")
    assert choose_address(ips("2606:4700::1111")) == ip_address("2606:4700::1111")


@pytest.mark.parametrize("found", [[], ["8.8.8.8", "10.0.0.1"], ["::1", "8.8.8.8"]])
def test_choose_refuses(found):
    with pytest.raises(Denied) as e:
        choose_address(ips(*found))
    assert e.value.reason is Reason.address_refused
