import json
from pathlib import Path

import pytest

from taoyan.tools.lookup_client import LookupUnavailable
from taoyan.tools.whois import osint_recon

ANSWER = json.loads((Path(__file__).parents[1] / "fixtures" / "rdap.json").read_text())


class Client:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def get_json(self, run_id, url):
        self.asked.append(url)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_uses_registered_domain():
    client = Client(ANSWER)
    out = osint_recon(client, "r1", "shop.my-site.com")
    assert client.asked == ["https://rdap.org/domain/my-site.com"]
    d = out.data
    assert (out.status, d.domain, d.registrar.value) == ("ok", "my-site.com", "Example Registrar Inc.")
    assert (d.created.value, d.updated.value, d.expires.value) == (
        "2020-01-02T03:04:05Z", "2025-01-02T03:04:05Z", "2027-01-02T03:04:05Z")
    assert [n.value for n in d.name_servers] == ["ns1.host.example", "ns2.host.example"]
    assert [s.value for s in d.statuses] == ["client transfer prohibited", "active"]


def test_keeps_no_contact_details():
    saved = osint_recon(Client(ANSWER), "r1", "my-site.com").data.model_dump_json()
    for private in ("Juana", "juana@", "5550101", "sales@", "Abuse Desk", "5550100"):
        assert private not in saved


def test_shared_platform_is_not_looked_up():
    client = Client(ANSWER)
    out = osint_recon(client, "r1", "my-app.vercel.app")
    assert client.asked == [] and out.status == "unavailable"
    assert "has no registration of its own" in out.detail


def test_service_down():
    out = osint_recon(Client(LookupUnavailable("timed out")), "r1", "my-site.com")
    assert (out.status, out.data) == ("unavailable", None) and "timed out" in out.detail


@pytest.mark.parametrize("answer", [[], "x", None, 5, {}, {"entities": 5, "events": [1, {}], "nameservers": [None],
                                    "status": "x"}, {"entities": [{"roles": ["registrar"], "vcardArray": [1]}]},
                                    {"entities": [{"roles": ["registrar"], "vcardArray": ["vcard", [["fn"], 3]]}]},
                                    {"entities": [{"roles": None}], "events": [{"eventAction": [], "eventDate": 3}]}])
def test_odd_answers(answer):
    out = osint_recon(Client(answer), "r1", "my-site.com")
    assert out.status in ("ok", "unavailable")
