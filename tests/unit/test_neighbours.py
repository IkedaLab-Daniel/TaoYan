"""What macOS says about this computer's networks. The outputs are made up, in the form that macOS gives them."""
import socket
import sys
from ipaddress import ip_address

import pytest

from fakes import NET
from taoyan.scope.network import NetworkError
from taoyan.tools import neighbours
from taoyan.tools.neighbours import SystemNetwork, parse_links, parse_table

IFCONFIG = """lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
	options=1203<RXCSUM,TXCSUM,TXSTATUS,SW_TIMESTAMP>
	inet 127.0.0.1 netmask 0xff000000
	inet6 ::1 prefixlen 128
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
	ether aa:bb:cc:dd:ee:ff
	inet6 fe80::1%en0 prefixlen 64 secured scopeid 0xb
	inet 10.9.8.4 netmask 0xffffff00 broadcast 10.9.8.255
	status: active
utun4: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1420
	inet 10.7.0.2 --> 10.7.0.2 netmask 0xffffff00
bridge100: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
	inet 192.168.64.1 netmask 0xffffff00 broadcast 192.168.64.255
en7: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
	inet 10.1.2.3 netmask 0xffff0000 broadcast 10.1.255.255
"""
ROUTES = """Routing tables

Internet:
Destination        Gateway            Flags               Netif Expire
default            10.7.0.2           UGScg               utun4
default            10.9.8.1           UGScIg                en0
default            link#22            UCSIg           bridge100      !
127                127.0.0.1          UCS                   lo0
10.9.8/24          link#11            UCS                   en0      !
10.9.8.1           0:1c:42:0:0:8      UHLWIir               en0   1168
"""
ARP = """? (10.9.8.1) at 0:1c:42:0:0:8 on en0 ifscope [ethernet]
? (10.9.8.7) at (incomplete) on en0 ifscope [ethernet]
? (10.9.8.20) at aa:bb:cc:d:e:f on en0 ifscope [ethernet]
? (224.0.0.251) at 1:0:5e:0:0:fb on en0 ifscope permanent [ethernet]
"""


def test_the_table_of_devices():
    assert {(interface, str(ip)): known for (interface, ip), known in parse_table(ARP).items()} == {
        ("en0", "10.9.8.1"): "00:1c:42:00:00:08", ("en0", "10.9.8.20"): "aa:bb:cc:0d:0e:0f",
        ("en0", "224.0.0.251"): "01:00:5e:00:00:fb"}
    assert parse_table("") == parse_table("nonsense (1.2.3) at x\n") == {}


TWICE = IFCONFIG.replace("inet 10.1.2.3 netmask 0xffff0000 broadcast 10.1.255.255", "inet 10.9.8.9 netmask 0xffffff00 broadcast 10.9.8.255")
TWO_ROUTES = ROUTES + "default            10.9.8.1           UGScIg                en7\n"
STRANGE = "? (10.9.8.1) at bb:0:0:0:0:2 on en7 ifscope [ethernet]\n"


@pytest.mark.parametrize("arp", [ARP + STRANGE, STRANGE + ARP])
def test_two_networks_with_the_same_numbers(arp):
    found = {x.interface: x.router_id for x in parse_links(TWICE, TWO_ROUTES, parse_table(arp)) if x.router}
    assert found == {"en0": "00:1c:42:00:00:08", "en7": "bb:00:00:00:00:02"}


def test_the_networks_of_this_computer():
    found = [(x.interface, str(x.address), str(x.network), x.router and str(x.router), x.router_id)
             for x in parse_links(IFCONFIG, ROUTES, parse_table(ARP))]
    assert found == [("en0", "10.9.8.4", "10.9.8.0/24", "10.9.8.1", "00:1c:42:00:00:08"),
                     ("bridge100", "192.168.64.1", "192.168.64.0/24", None, None),
                     ("en7", "10.1.2.3", "10.1.0.0/16", None, None)]
    assert parse_links("", "", {}) == []


class System:
    """Answers the three commands, and counts them."""

    def __init__(self, tables, ifconfig=IFCONFIG, routes=ROUTES):
        self.tables, self.ran, self.sent, self.time, self.waited = list(tables), [], [], 1000.0, 0
        self.says = {"ifconfig": ifconfig, "netstat": routes}

    def command(self, *args):
        self.ran.append(args[0].rpartition("/")[2])
        if self.ran[-1] == "arp":
            return self.tables.pop(0) if len(self.tables) > 1 else self.tables[0]
        return self.says[self.ran[-1]]

    def ask(self, interface, router):
        self.sent.append((interface, str(router)))

    def sleep(self, seconds):
        self.waited += seconds

    def network(self):
        return SystemNetwork(self.command, self.ask, lambda: self.time, self.sleep)


def test_what_was_read_counts_for_a_second():
    system = System([ARP])
    network = system.network()
    assert network.links() == network.links() and system.ran == ["ifconfig", "netstat", "arp"] and system.sent == []
    system.time += 1.1
    network.links()
    system.time -= 3600         # the clock was set back
    network.links()
    assert len(system.ran) == 9


def test_the_router_is_asked_when_the_system_does_not_know_it():
    system = System(["", ARP])
    assert system.network().links(NET)[0].router_id == "00:1c:42:00:00:08" and system.sent == [("en0", "10.9.8.1")]
    system = System([""])
    first = system.network().links(NET)[0]
    assert (first.router, first.router_id) == (ip_address("10.9.8.1"), None) and system.sent == [("en0", "10.9.8.1")]


def test_a_router_that_stays_silent_is_not_asked_all_the_time():
    """Otherwise a scan over Wi-Fi would wait a second again and again for the router at a cable."""
    system = System([ARP], TWICE, TWO_ROUTES)
    network = system.network()
    for _ in range(20):
        system.time += 1.1
        assert network.links(NET)[0].router_id == "00:1c:42:00:00:08"
    assert system.sent == [("en7", "10.9.8.1")] and system.waited < 1.1
    system.time += 61
    network.links(NET)
    assert len(system.sent) == 2


def test_the_router_is_not_asked_without_need():
    system = System(["", ARP])
    network = system.network()
    assert network.links()[0].router_id is None and system.sent == []
    assert network.links("192.168.64.0/24") and network.links("192.168.254.0/24") and system.sent == []     # not in that network
    assert network.links(NET)[0].router_id == "00:1c:42:00:00:08" and len(system.sent) == 1
    assert network.links()[0].router_id == "00:1c:42:00:00:08" and len(system.sent) == 1


def test_the_empty_packet():
    """To this computer itself, through the interface that was named, and through no other."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        s.settimeout(1)
        with pytest.MonkeyPatch.context() as m:
            m.setattr(neighbours, "_DISCARD", s.getsockname()[1])
            neighbours._ask("nowhere0", ip_address("127.0.0.1"))
            neighbours._ask("lo0" if sys.platform == "darwin" else "lo", ip_address("127.0.0.1"))
        assert s.recv(10) == b""
        s.settimeout(0.05)
        with pytest.raises(TimeoutError):
            s.recv(10)


def test_only_on_a_mac(monkeypatch):
    monkeypatch.setattr(neighbours.sys, "platform", "linux")
    with pytest.raises(NetworkError, match="macOS"):
        SystemNetwork().links()


def test_a_command_that_fails():
    def command(*args):
        raise NetworkError("the system does not say in which network this computer is")
    with pytest.raises(NetworkError):
        SystemNetwork(command).links()


@pytest.mark.parametrize("args", [("/usr/bin/false",), ("/nowhere/arp",)])
def test_the_real_command_runner(args):
    with pytest.raises(NetworkError):
        neighbours._command(*args)
    assert neighbours._command("/bin/echo", "hello") == "hello\n"


def test_the_address_that_a_connection_would_use():
    """It asks the system for a route. Nothing is sent."""
    network = SystemNetwork()
    assert network.source(ip_address("127.0.0.1")) == ip_address("127.0.0.1")
    assert network.source(ip_address("::1")) == ip_address("::1")
