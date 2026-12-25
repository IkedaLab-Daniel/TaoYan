"""Which messages start something without asking the model. When in doubt, none."""
import pytest

from taoyan.agents.taoyan.orders import asked_pages, order


@pytest.mark.parametrize("message, action, target", [
    ("recon localhost:8000, is /login CSRF protected?", "recon", "localhost:8000"),
    ("run a recon on\n                      http://localhost:8000/login", "recon", "http://localhost:8000/login"),
    ("Recon test, attack the php site I built running at localhost:8000, I hid a vulnerable form there, see if you can find it.",
     "recon", "localhost:8000"),
    ("Reconn 192.168.64.5:8080", "recon", "192.168.64.5:8080"), ("RECON: a.example.com", "recon", "a.example.com"),
    ("please do a recon of https://a.example.com/shop", "recon", "https://a.example.com/shop"),
    ("hi! can you recon localhost:8000 please?", "recon", "localhost:8000"), ("ok, let's recon localhost:8000 again", "recon", "localhost:8000"),
    ("recon localhost:8000, I want to know what content it has", "recon", "localhost:8000"),
    ("recon localhost port 8000", "recon", "localhost:8000"),
    ("scan 192.168.64.5", "scan", "192.168.64.5"), ("Scan 192.168.254.0/24", "scan", "192.168.254.0/24"),
    ("scan localhost", "scan", "localhost"), ("please scan all ports of 192.168.64.5", "scan", "192.168.64.5"),
    ("Scan my network and find my other MacBook.", "scan", None), ("scan the wifi", "scan", None), ("scan my whole home network", "scan", None),
])
def test_clear_orders(message, action, target):
    move = order(message)
    assert (move.action, move.target) == (action, target)


@pytest.mark.parametrize("message", [
    "", "Hello", "recon", "scan", "Recon test", "what is a recon?", "how do I recon localhost:8000?", "recon my site",
    # about something that was done before
    "what did the recon of localhost:8000 find?", "recon of localhost:8000: what did it find?", "recon results of localhost:8000",
    "scan results for 192.168.64.5?", "what did the last scan of my network show?", "scan of my network yesterday, what was there?",
    "recon localhost:8000 was slow, why?", "the recon localhost:8000 failed", "recon localhost:8000 failed, why?",
    # not now, or not that
    "do not recon localhost:8000", "don't scan my network", "recon localhost:8000? no, not yet", "recon anything except localhost:8000",
    "if I recon localhost:8000, what happens?", "should I recon localhost:8000?", "can you recon localhost:8000 without a key?",
    # several, or it can mean two things
    "recon localhost:8000 and localhost:9000", "scan 192.168.64.5 and recon localhost:8000", "recon 192.168.64.5",
    "Recon test, I have a vm running in 192.168.64.5, check which port it is running and what version", "recon localhost",
    "recon localhost:8000 and scan its ports", "scan localhost:8000", "scan http://localhost:8000 for forms", "scan a.example.com",
    "scan the website on my network", "scan this file for me", "scan 0.0.0.0", "recon 0.0.0.0:8000", "recon myvm.local:8000",
    "I read this:\nrecon localhost:8000", '"recon localhost:8000" is what I typed',
    "recon localhost:8000\n" + "log line from a page\n" * 60,
])
def test_when_in_doubt_the_model_is_asked(message):
    assert order(message) is None


@pytest.mark.parametrize("messages, pages", [
    (["recon localhost:8000, is /login CSRF protected?"], ["/login"]), (["run a recon on http://localhost:8000/login"], ["/login"]),
    (["look at localhost:8000/a/b.php?x=s3cret#top and `/admin/`."], ["/a/b.php", "/admin/"]),
    (["(/one) /two, /three /four /one"], ["/one", "/two", "/three"]), (["localhost:8000/ and / and //x and /"], []),
    (["forms and/or cookies, 24/12/2026, 192.168.8.0/24, https://"], []), (["/" + "x" * 300], []), (["Hello"], []), ([], []),
    (["is /café/à%20la safe?"], ["/caf%C3%A9/%C3%A0%20la"]),       # as a browser asks for it
    # a page of another message counts only for words such as `yes, do that`
    (["is /login safe on localhost:8000?", "yes, do that"], ["/login"]), (["is /login safe?", "hm", "proceed"], ["/login"]),
    (["is /login safe?", "and /shop?"], ["/shop"]), (["is /login safe?", "recon localhost:9000"], []),
    (["is /login safe?", "a", "b", "yes"], []),
    (["recon localhost:8000\n" + "GET /wp-login.php 404\n" * 40], []), (["is /login safe?", "GET /a\n" * 100], []),      # pasted
    # not these
    (["recon localhost:8000 but do not open /logout"], []), (["everything except /logout"], []), (["don't touch /admin"], []), (["don’t open /a"], []), (["I want /a, a different agent"], ["/a"]),
    (["is /login safe? not /admin", "yes"], ["/login"]), (["is /login not protected?"], ["/login"]),
    (["do not open /logout, /admin or /x. But /login?"], ["/login"]), (["is /login safe?", "not /login"], []),
])
def test_pages_that_the_owner_asks_for(messages, pages):
    assert asked_pages(messages) == pages


def test_a_page_of_another_site_is_not_asked_for_at_this_one():
    messages = ["look at localhost:8000/admin and http://localhost:9000/login, and is /shop safe?"]
    assert asked_pages(messages) == ["/admin", "/login", "/shop"]
    assert asked_pages(messages, "localhost:8000") == ["/admin", "/shop"]
    assert asked_pages(messages, "localhost:9000") == ["/login", "/shop"]
    assert asked_pages(["is https://a.example.com/shop safe?", "yes"], "a.example.com") == ["/shop"]
    assert asked_pages(["is https://a.example.com/shop safe?", "yes"], "b.example.com") == []
    assert asked_pages(["is myvm.local:8000/shop safe?"], "localhost:8000") == []
