"""Which messages start something without asking the model. When in doubt, none."""
import time

import pytest

from taoyan.agents.taoyan.orders import order, orders_scan
from taoyan.agents.taoyan.wishes import asked_pages
from taoyan.agents.taoyan.targets import asks_for_scan
from taoyan.agents.taoyan.words import wanted

AT = "localhost:8000"


@pytest.mark.parametrize("message, action, target", [
    ("recon localhost:8000, is /login CSRF protected?", "recon", AT),
    ("run a recon on\n                      http://localhost:8000/login", "recon", "http://localhost:8000/login"),
    ("Recon test, attack the php site I built running at localhost:8000, I hid a vulnerable form there, see if you can find it.",
     "recon", AT),
    ("Reconn 192.168.64.5:8080", "recon", "192.168.64.5:8080"), ("RECON: a.example.com", "recon", "a.example.com"),
    ("please do a recon of https://a.example.com/shop", "recon", "https://a.example.com/shop"),
    ("hi! can you recon localhost:8000 please?", "recon", AT), ("ok, let's recon localhost:8000 again", "recon", AT),
    ("recon localhost:8000, I want to know what content it has", "recon", AT), ("recon localhost port 8000", "recon", AT),
    ("recon localhost:8000 and tell me if /login is CSRF protected", "recon", AT),
    ("recon localhost:8000, is /login CSRF protected or not?", "recon", AT), ("Recon `localhost:8000`!", "recon", AT),
    ("recon localhost:8000, why is there no CSRF token on /login?", "recon", AT),
    ("recon localhost:8000. Is /login CSRF protected? Thanks!", "recon", AT), ("now recon localhost:8000 too", "recon", AT),
    ("recon my php app at localhost:8000 and list all forms", "recon", AT), ("i want a recon of localhost:8000", "recon", AT),
    ("recon localhost:8000 to see if the error on /1 is gone", "recon", AT), ("recon localhost:8000 for me, thanks", "recon", AT),
    ("recon localhost:8000, compare /login with /register", "recon", AT), ("recon localhost:8000 /login", "recon", AT), ("recon localhost:8000, it runs Django", "recon", AT),
    ("scan 192.168.64.5", "scan", "192.168.64.5"), ("Scan 192.168.254.0/24", "scan", "192.168.254.0/24"),
    ("scan localhost", "scan", "localhost"), ("please scan all ports of 192.168.64.5", "scan", "192.168.64.5"),
    ("scan 192.168.64.5 for open ports", "scan", "192.168.64.5"), ("scan my vm at 192.168.64.5", "scan", "192.168.64.5"),
    ("scan localhost and tell me what runs on port 5000", "scan", "localhost"),
    ("scan 192.168.254.0/24 and tell me which one is my MacBook", "scan", "192.168.254.0/24"),
    ("Scan my network and find my other MacBook.", "scan", None), ("scan the wifi", "scan", None),
    ("scan my whole home network", "scan", None), ("can you scan my network?", "scan", None), ("scan the network for my printer", "scan", None),
    ("scan all devices in my network", "scan", None), ("run a network scan please", "scan", None),
    # a recon of a network can only be a scan
    ("start recon on our network", "scan", None), ("Recon my network", "scan", None), ("recon the wifi", "scan", None),
    ("start recon on our wifi network", "scan", None), ("scan my wifi network", "scan", None),
    ("do a network recon please", "scan", None), ("recon test on our network", "scan", None),
    ("Recon test, attack our home network and find my other MacBook", "scan", None),
    ("can you run a recon on all devices in our network?", "scan", None),
    ("recon 192.168.254.0/24", "scan", "192.168.254.0/24"), ("start recon on our network 192.168.254.0/24", "scan", "192.168.254.0/24"),
    ("recon test: attack every device in 192.168.254.0/24", "scan", "192.168.254.0/24"),
    # the owner also calls it an attack. Three times, a real model did not start a scan for the first one
    ("attack every device in our network", "scan", None), ("please attack my wifi", "scan", None), ("can you attack our network?", "scan", None),
    ("attack 192.168.254.0/24 and find my other MacBook", "scan", "192.168.254.0/24"),
    ("attack localhost:8000", "recon", AT), ("Attack the php site I built at localhost:8000 and tell me what you find", "recon", AT),
    ("attack localhost:8000/login", "recon", "localhost:8000/login"), ("i want you to attack localhost:8000, is /login safe?", "recon", AT),
    # with the name of who should do it
    ("Hello! Daisy, scan my network", "scan", None), ("please daisy scan 192.168.64.5", "scan", "192.168.64.5"),
    ("TaoYan recon localhost:8000", "recon", AT), ("ok Dandelion, can you recon localhost:8000?", "recon", AT),
])
def test_clear_orders(message, action, target):
    move = order(message)
    assert move is not None and (move.action, move.target) == (action, target)


@pytest.mark.parametrize("message", """
recon localhost:8000 but leave /reset-db alone
recon localhost:8000 but please leave /reset-db alone, it wipes everything
recon localhost:8000 but don't open /reset-db. It wipes everything!
recon localhost:8000, skip /logout
recon localhost:8000. Skip /a, /b and /c.
recon localhost:8000 and leave /a, /b and /c alone
recon localhost:8000 except /reset-db
recon localhost:8000 without /logout please
Leave /reset-db alone. Recon localhost:8000
recon localhost:8000. Off limits: /a, /b
can you recon localhost:8000 but leave /reset-db alone?
recon localhost:8000, is /login safe? And leave /reset-db alone
recon localhost:8000 and leave the admin area alone
recon localhost:8000 but don't open the checkout pages
recon localhost:8000, nothing else
recon localhost:8000, only the home page
recon localhost:8000 and don't follow any links
recon localhost:8000, only check /login, no other pages
""".strip().splitlines())
def test_what_is_left_alone_does_not_make_an_order_unclear(message):
    """The run is told about it, so the model has nothing to decide."""
    move = order(message)
    assert move is not None and (move.action, move.target) == ("recon", AT)


QUESTIONS = """
Hello
recon
scan
attack
attack on my network!
attack in our network, what now
an attack on localhost:8000
network attack
attack of all devices in my network
attack surface of localhost:8000
attack vectors on my network
attack my network?
attack my network tomorrow
attack my neighbour's network
attack the wifi of my neighbour
attack the login form on localhost:8000
attack localhost:8000 with sqlmap
attack localhost:8000 and delete the users
attack 192.168.64.5
don't attack my network
how would you attack localhost:8000?
somebody attacks my network
i attack my network every day
Recon test
what is a recon?
how do I recon localhost:8000?
recon my site
I read this: recon localhost:8000
"recon localhost:8000" is what I typed
yes, recon localhost:8000 is what i meant
what did the recon of localhost:8000 find?
what did the last scan of my network show?
recon of localhost:8000: what did it find?
recon results of localhost:8000
recon report of localhost:8000 please
scan results for 192.168.64.5?
scan of my network yesterday, what was there?
the recon of localhost:8000
the recon localhost:8000 failed
recon localhost:8000 was slow, why?
recon localhost:8000 - why is it so slow
recon localhost:8000 failed, why?
recon localhost:8000 gave me an error, what now?
recon localhost:8000 says 'refused', what does that mean?
recon localhost:8000 shows an error on /1, why?
recon of localhost:8000 says /login has a token, is that enough?
recon opened localhost:8000/login but it has no form
recon missed /login on localhost:8000
recon said localhost:8000 is down
recon keeps failing on localhost:8000
recon stopped at localhost:8000, why?
ok recon localhost:8000 is done, what next?
recon complete for localhost:8000 what now
recon localhost:8000 takes how many requests?
recon localhost:8000, how does that work?
recon localhost:8000, does it set cookies or is that a different tool?
recon localhost:8000 - is that safe to run on production?
recon on localhost:8000: explain what it does before you start
recon localhost:8000 tomorrow
recon localhost:8000 later, first explain what it does
start a recon of localhost:8000 when I say go
start recon of localhost:8000 after I say go
recon localhost:8000 and tell me before you open /admin
recon localhost:8000 wait
recon localhost:8000 cancel that
recon localhost:8000? hmm wait
another recon of localhost:8000 needed?
can you recon localhost:8000 when the app is off?
can you recon localhost:8000 or only public sites?
can you recon localhost:8000 without a key?
could you recon localhost:8000 in theory
do scan 192.168.64.5 and recon differ?
scan 192.168.64.5 gave an error
scan 192.168.64.5 tells me port 22 is open, is that bad?
scan my network, how does that work?
scan my network: is that legal?
scan my network - would the router notice?
scan my network takes how long?
scan my network or not?
scan my network is slow
scan my network drive for viruses, can you do that?
scan the network tab of my browser says 404, what is it
scan the website on my network
scan this file for me
can you scan my network, or only one machine?
can you scan my network from here?
can you scan my network for free?
do not recon localhost:8000
don't scan my network
dont scan my network
recon localhost:8000? no, not yet
recon anything except localhost:8000
recon localhost:8000 but leave /reset-db alone, not now
recon localhost:8000 but leave /reset-db alone until I say so
recon localhost:8000 but leave /reset-db alone and stop
recon localhost:8000 but not now
recon localhost:8000 but leave it alone
recon localhost:8000 but not with the browser
recon localhost:8000, it wipes everything
recon localhost:8000, /reset-db wipes everything
recon localhost:8000, careful with /reset-db
don't recon localhost:8000, skip /logout
leave /reset-db alone, and don't recon localhost:8000
did you recon localhost:8000 but leave /reset-db alone?
I recon localhost:8000 but leave /reset-db alone
recon localhost:8000 but leave localhost:9000 alone
leave localhost:8000 alone
leave /reset-db alone
nothing else
don't open any pages of localhost:8000
if I recon localhost:8000, what happens?
should I recon localhost:8000?
recon localhost:8000 or localhost:8000/admin?
recon localhost:8000 /login?
recon localhost:8000 is running, how long will it take?
recon localhost:8000 every hour
recon localhost:8000 and tell me what you would do
recon localhost:8000, do you open /login too?
recon localhost:8000. Is it ok to open /reset-db?
recon localhost:8000 with sqlmap
recon localhost:8000 and delete the users
scan the wifi of my neighbour
scan my wifi password
network scan, how long does it take?
the recon of our network
recon of our network: what did it find?
recon our network: is that legal?
recon our network later
recon our network or only my vm?
recon our network drive
recon our network but leave the printer alone
recon test, our network is slow
recon the network tab of my app
recon the wifi of my neighbour
recon the website on our network
recon the router of our network with nmap
how do I recon our network?
don't recon our network
recon 192.168.254.0/24 tomorrow
recon 192.168.254.0/24, how long does it take?
recon localhost:8000 on our network
recon our network and localhost:8000
hey, can you tell me how to recon localhost:8000?
recon localhost:8000 and localhost:9000
recon localhost:8000 and also port 9000
scan 192.168.64.5 and recon localhost:8000
recon localhost:8000 and scan its ports
recon 192.168.64.5
recon localhost
Recon test, I have a vm running in 192.168.64.5, check which port it is running and what version
scan localhost:8000
scan http://localhost:8000 for forms
scan a.example.com
scan 0.0.0.0
recon 0.0.0.0:8000
recon myvm.local:8000
recon localhost:8000 pero huwag buksan ang /reset-db
""".strip().splitlines()


@pytest.mark.parametrize("message", ["", *QUESTIONS, "recon localhost:8000\n" + "log line from a page\n" * 60,
                                     "taoyan recon localhost:8000\nrefused (stop_file): the STOP file exists\nwhy does it say that?",
                                     "scan this network log for errors:\nERR_CONNECTION_REFUSED at 12:01"])
def test_when_in_doubt_the_model_is_asked(message):
    assert order(message) is None


@pytest.mark.parametrize("message, device, network", [
    ("scan my network and recon localhost:8000", False, True), ("recon localhost:8000 and then scan the wifi", False, True),
    ("look at localhost:8000 and then start a recon on our network", False, True),
    ("look at 192.168.64.5:8000 and scan 192.168.64.5", True, False), ("look at it, then scan the ports and services of 192.168.64.5", True, False), ("which ports of 192.168.64.5 are open?", True, False),
    ("Dandelion, look at localhost:8000 and then daisy scan my network", False, True),
    # not these
    ("just look at 192.168.64.5:8000, no scan please", False, False), ("recon 192.168.64.5:8000 but do not scan my network", False, False),
    ("look at it, Daisy scans my network later", False, False),
    ("look at 192.168.64.5:8000, my shop for smart home devices", False, False), ("it lists the wifi routers that I sell", False, False),
    ("192.168.64.5:8000 shows which ports my app uses", False, False), ("what did the last scan of my network find?", False, False),
    ("look at the MacBook too", False, False), ("Hello", False, False), ("look at it. If it is up, scan my network", False, False),
    ("a friend said: scan my network", False, False), ("tell me how to scan my network", False, False),
    ("the page says: recon our network", False, False), ("look at it, but do not recon our network", False, False),
])
def test_scans_that_a_message_itself_orders(message, device, network):
    """Only these start without a question after another step, when text of a site or device was there to steer the model."""
    assert (orders_scan(message, "192.168.64.5"), orders_scan(message, "")) == (device, network)
    assert orders_scan(message, "192.168.64.6") is False


@pytest.mark.parametrize("text", ["/a" * 25_000, "a" + " " * 50_000 + "b", "and " * 12_000 + "x", "no a b c " * 5_000, "/a, " * 12_000],
                         ids=["one path", "spaces", "and", "no", "paths"])
def test_a_long_paste_is_read_in_a_moment(text):
    """It took minutes when the time grew with the square of the length."""
    begin = time.perf_counter()
    assert order(text) is None and asked_pages(["is /login safe?", text]) == [] and orders_scan(text, "") is False
    asks_for_scan(text), wanted(text)
    assert time.perf_counter() - begin < 5
