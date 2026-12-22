from fakes import FakeResolver
from taoyan.scope.gate import ResolveError
from taoyan.tools.dns import dns_lookup

HOST, ZONE = "a.example.com", "example.com"


def values(records):
    return {kind: [r.value for r in found] for kind, found in records.items()}


def test_host_and_zone_records():
    r = FakeResolver(record_sets={(HOST, "A"): ["93.184.215.14"], (HOST, "TXT"): ["v=1"], (ZONE, "NS"): ["ns1.x."],
                                  (ZONE, "SOA"): ["ns1.x. h. 1 2 3 4 5"], (ZONE, "MX"): ["10 m."]})
    out = dns_lookup(r, HOST)
    assert out.status == "ok" and out.data.zone_name == ZONE
    assert values(out.data.host) == {"A": ["93.184.215.14"], "TXT": ["v=1"]}
    assert values(out.data.zone) == {"NS": ["ns1.x."], "SOA": ["ns1.x. h. 1 2 3 4 5"], "MX": ["10 m."]}
    assert {k for n, k in r.asked if n == HOST} == {"A", "AAAA", "CNAME", "MX", "TXT", "CAA"}
    assert {k for n, k in r.asked if n == ZONE} == {"NS", "SOA", "MX", "TXT", "CAA"}


def test_registered_domain_itself_is_not_asked_twice():
    r = FakeResolver(record_sets={(ZONE, "A"): ["93.184.215.14"], (ZONE, "NS"): ["ns1.x."]})
    assert values(dns_lookup(r, ZONE).data.zone) == {"NS": ["ns1.x."]}
    assert len(r.asked) == len(set(r.asked))


def test_shared_platform_has_no_zone():
    r = FakeResolver(record_sets={("my-app.vercel.app", "A"): ["76.76.21.21"]})
    data = dns_lookup(r, "my-app.vercel.app").data
    assert (data.zone_name, data.zone) == (None, {})
    assert {n for n, _ in r.asked} == {"my-app.vercel.app"}


def test_missing_name():
    out = dns_lookup(FakeResolver(), HOST)
    assert (out.status, out.detail, out.data) == ("unavailable", "the name does not exist", None)


def test_one_type_without_an_answer_keeps_the_rest():
    class Flaky(FakeResolver):
        def records(self, name, kind):
            if kind == "CAA":
                raise ResolveError("DNS did not answer")
            return super().records(name, kind)
    out = dns_lookup(Flaky(record_sets={(HOST, "A"): ["93.184.215.14"], (ZONE, "NS"): ["ns1.x."]}), HOST)
    assert out.status == "ok" and "CAA" in out.detail
    assert values(out.data.host) == {"A": ["93.184.215.14"]}


def test_records_are_cleaned_and_limited():
    r = FakeResolver(record_sets={(HOST, "TXT"): ["\x1b[31mred"] + ["x"] * 80})
    found = dns_lookup(r, HOST).data.host["TXT"]
    assert found[0].value == "[31mred" and len(found) == 50
