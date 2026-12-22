"""The real resolver against a small local DNS server."""
import socket
import threading
from ipaddress import ip_address

import dns.message
import dns.rcode
import dns.rrset
import pytest

from taoyan.scope.gate import ResolveError
from taoyan.tools.dns import DnsResolver

ZONE = {
    ("a.example.com.", "A"): ["93.184.215.14", "93.184.215.15"],
    ("a.example.com.", "AAAA"): ["2606:4700::1111"],
    ("four.example.com.", "A"): ["93.184.215.14"],
    ("a.example.com.", "TXT"): ['"part one " "part two"'],
    ("a.example.com.", "MX"): ["10 mail.example.com."],
}


@pytest.fixture
def server():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))

    def serve():
        while True:
            try:
                data, peer = sock.recvfrom(4096)
            except OSError:
                return
            query = dns.message.from_wire(data)
            [q] = query.question
            name, kind = q.name.to_text(), q.rdtype.name
            if name == "silent.example.com.":
                continue
            answer = dns.message.make_response(query)
            if (name, kind) in ZONE:
                answer.answer.append(dns.rrset.from_text(name, 60, "IN", kind, *ZONE[name, kind]))
            elif not any(n == name for n, _ in ZONE):
                answer.set_rcode(dns.rcode.NXDOMAIN)
            sock.sendto(answer.to_wire(), peer)
    threading.Thread(target=serve, daemon=True).start()
    yield sock.getsockname()[1]
    sock.close()


@pytest.fixture
def dns_(server):
    return DnsResolver(nameservers=["127.0.0.1"], port=server, lifetime=0.3)


def test_both_address_families(dns_):
    # A server may send the records of one type in any order.
    assert set(dns_.addresses("a.example.com")) == {ip_address(a) for a in (
        "93.184.215.14", "93.184.215.15", "2606:4700::1111")}


def test_only_ipv4(dns_):
    assert dns_.addresses("four.example.com") == [ip_address("93.184.215.14")]


def test_missing_name(dns_):
    with pytest.raises(ResolveError, match="does not exist"):
        dns_.addresses("nope.example.com")


def test_no_answer_from_server(dns_):
    with pytest.raises(ResolveError, match="DNS did not answer"):
        dns_.addresses("silent.example.com")


def test_records(dns_):
    assert dns_.records("a.example.com", "TXT") == ["part one part two"]
    assert dns_.records("a.example.com", "MX") == ["10 mail.example.com."]
    assert dns_.records("a.example.com", "CAA") == []
