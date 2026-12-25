import pytest

from taoyan.agents.taoyan.targets import asks_for_scan, named_last, scan_target, typed_sites, typed_target, why_no_scan, why_not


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
    ("scan 192.168.254.0/24 for me", []), ("192.168.64.5/shop", ["192.168.64.5:80"]),
    ("I changed settings.py, run.sh and README.md", []), ("https://settings.py/ and a.example.md/x", ["settings.py", "a.example.md"]),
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


@pytest.mark.parametrize("proposed, message, reason", [
    ("0.0.0.0:8000", "it says http://0.0.0.0:8000/", "use localhost:8000"), ("0.0.0.0", "try 0.0.0.0:8000", "use localhost:8000"),
    ("http://MyVM.local:8000", "look at (myvm.local:8000).", "use its IP"), ("8.8.8.8", "look at 8.8.8.8", "by its hostname"),
    ("a.example.com:8443", "look at a.example.com:8443", "standard ports"),
    ("https://a.example.com:8443/x", "https://a.example.com:8443/x", "standard ports"),
    ("localhost:99999", "look at localhost:99999", "from 1 to 65535"),
    ("0.0.0.0:8000", "look at my site", None), ("10.0.0.5", "look at localhost:8000", None), ("localhost:1", "localhost:8000", None),
    ("myvm.local:9000", "myvm.local:8000", None), ("", "", None), (None, "look at 0.0.0.0", None), ("://", "://", None),
])
def test_why_a_typed_target_cannot_be_used(proposed, message, reason):
    why = why_not(proposed, ["Hello", message, "please"])
    assert why is None if reason is None else reason in why


@pytest.mark.parametrize("message, asks", [
    ("Scan my network and find my other MacBook", True), ("find my other MacBook on this Wi-Fi", True), ("what is on my wifi?", True),
    ("which devices are here", True), ("which ports are open on 10.9.8.20?", True), ("SCANNING please", True), ("open ports of my mac", True),
    ("is my printer on?", False), ("look at localhost port 8000", False), ("Hello", False), ("", False), ("yes", False),
    ("what did you find?", False), ("just look at localhost:8000, no scan please", False), ("look at it but do not scan my network", False),
    ("look at it without a port scan", False), ("before you scan my network, look at it", False), ("dont scan anything", False),
    ("I don't know which devices are in my network", True), ("is there no printer in my network?", True), ("not the shop, scan my network", True),
    ("attack 192.168.254.0/24", True), ("what is in `10.9.8.0/24`?", True), ("look at 10.9.8.20", False),       # an address of a network
    ("look at localhost:8000 but don't touch 10.9.8.0/24", False), ("is a.example.com/24 up?", False),
    ("what is this?\n" + "scan the network now\n" * 12, False), ("scan my network. " + "x" * 1000, False)])       # pasted
def test_asks_for_scan(message, asks):
    assert asks_for_scan(message) is asks


@pytest.mark.parametrize("proposed, messages, target", [
    ("10.9.8.20", ["scan 10.9.8.20"], "10.9.8.20"), ("10.9.8.20:8000", ["scan 10.9.8.20"], None), ("10.9.8.20", ["see 10.9.8.20:8000"], "10.9.8.20"),
    ("127.0.0.1", ["scan localhost"], "localhost"), ("10.9.8.20", ["scan 10.9.8.21"], None), ("10.9.8.20", [], None),
    ("a.example.com", ["scan a.example.com"], "a.example.com"), (None, ["scan 10.9.8.20"], ""), ("my network", [], ""),
    ("10.9.8.0/24", [], ""), ("10.9.8.0/24", ["scan 10.9.8.0/24"], "10.9.8.0/24"), ("10.9.8.4/24", ["scan 10.9.8.0/24."], "10.9.8.0/24"),
    ("Marks-MacBook.local", [], ""), ("192.168.0.0/16", ["scan 192.168.0.0/16"], "")])
def test_what_a_scan_is_of(proposed, messages, target):
    assert scan_target(proposed, messages) == target


@pytest.mark.parametrize("proposed, message, why", [
    ("8.8.8.8", "scan 8.8.8.8", "public"), ("192.168.0.0/16", "scan 192.168.0.0/16", "256"), ("8.8.8.0/24", "scan 8.8.8.0/24", ""),
    ("10.9.8.0/24", "scan 10.9.8.0/16", "256"), ("10.9.8.300", "scan 10.9.8.300.", ""), ("169.254.3.4", "scan 169.254.3.4", ""),
    ("Marks-MacBook.local", "scan marks-macbook.local", "")])
def test_a_typed_target_that_cannot_be_scanned(proposed, message, why):
    reason = why_no_scan(proposed, [message])
    assert reason and why in reason


@pytest.mark.parametrize("proposed, message", [
    (None, "scan 8.8.8.8"), ("", "scan my network"), ("network", "scan my network"), ("MacBook", "scan my other MacBook"),
    ("myserver", "scan myserver"), ("10.9.8.20", "scan 10.9.8.20"), ("8.8.8.8", "scan my network"), ("Marks-MacBook.local", "scan the MacBook")])
def test_targets_that_need_no_such_answer(proposed, message):
    assert why_no_scan(proposed, [message]) is None


@pytest.mark.parametrize("messages, named", [
    (["look at localhost:8000", "now recon localhost:9000"], ["localhost:9000"]),
    (["look at localhost:8000", "and /login? It was 12:30, see port:x"], ["localhost:8000"]),
    (["localhost:8000", "what about other.example.com?"], ["other.example.com"]),
    (["localhost:8000", "and myvm.local:8000"], ["myvm.local:8000"]), (["localhost:8000", "try 0.0.0.0:9000"], ["0.0.0.0:9000"]),
    (["localhost:8000", "try 8.8.8.8 or 192.168.254.0/24"], ["8.8.8.8", "192.168.254.0/24"]),
    (["http://localhost:8000/login and localhost:8000/register"], ["http://localhost:8000/login"]),
    (["localhost, I mean localhost:8000"], ["localhost:8000"]), (["on localhost port 8000"], ["localhost"]),
    (["localhost:8000 or localhost:9000"], ["localhost:8000", "localhost:9000"]), (["Hello", "open index.php"], []), ([], []),
])
def test_what_the_owner_named_last(messages, named):
    assert named_last(messages) == named
