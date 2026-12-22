import pytest

from taoyan.agents.taoyan.targets import typed_sites, typed_target


@pytest.mark.parametrize("message, sites", [
    ("Recon test, attack the php site at localhost:8000, I hid a form", ["localhost:8000"]),
    ("look at localhost:8000.", ["localhost:8000"]), ("(localhost:8000)?", ["localhost:8000"]), ("`localhost:8000`!", ["localhost:8000"]),
    ("http://localhost:8000/login?x=1", ["localhost:8000"]), ("localhost:8000/login", ["localhost:8000"]),
    ("running on localhost port 8000", ["localhost:8000", "localhost"]), ("LOCALHOST at Port: 8000", ["localhost:8000", "localhost"]),
    ("vm at 192.168.64.5", ["192.168.64.5"]), ("192.168.64.5:8080, please", ["192.168.64.5:8080"]),
    ("[fd00::5]:8000 and ::1", ["[fd00::5]:8000", "localhost"]), ("127.0.0.1:5000", ["localhost:5000"]),
    ("my site a.example.com.", ["a.example.com"]), ("https://a.example.com/x", ["a.example.com"]), ("**a.example.com**", ["a.example.com"]),
    ("a.example.com port 8080", ["a.example.com"]), ("https://a.example.com:8443/", []),
    ("http://localhost/", ["localhost:80"]), ("first b.example.com then a.example.com, b.example.com", ["b.example.com", "a.example.com"]),
    ("Hello", []), ("", []), ("open index.php and 8.8.8.8", []), ("localhost:99999 localhost:x http://[bad ://", []),
])
def test_typed_sites(message, sites):
    assert [str(s) for s in typed_sites(message)] == sites


@pytest.mark.parametrize("proposed, messages, target", [
    ("localhost:8000", ["look at localhost:8000"], "localhost:8000"),
    ("http://localhost:8000/", ["look at localhost:8000"], "localhost:8000"),
    ("localhost", ["look at localhost:8000"], "localhost:8000"),            # the model left the port out
    ("http://localhost", ["look at localhost"], "localhost"),
    ("localhost:8000", ["it is on localhost, port 8000"], "localhost:8000"),
    ("localhost", ["it is on localhost, port 8000"], "localhost:8000"),
    ("localhost:8000", ["look at localhost:8000", "again please"], "localhost:8000"),
    ("localhost:8000", ["localhost:8000", "localhost:9000"], "localhost:8000"),
    ("A.example.com", ["a.example.com"], "a.example.com"),
    ("localhost:9000", ["look at localhost:8000"], None), ("localhost:9000", ["localhost:8000", "now port 9000"], None),
    ("localhost:8000", ["look at my site"], None), ("localhost:8000", ["localhost", "8000"], None),
    ("10.0.0.5", ["look at localhost:8000"], None), ("www.example.com", ["example.com"], None),
    ("", ["localhost"], None), (None, ["localhost"], None), ("my site", ["my site"], None), ("localhost", [], None),
])
def test_typed_target(proposed, messages, target):
    found = typed_target(proposed, messages)
    assert (None if found is None else str(found)) == target


def test_the_typed_spelling_is_kept():
    assert typed_target("localhost:8000", ["127.0.0.1:8000"]).origin("http") == "http://127.0.0.1:8000"
