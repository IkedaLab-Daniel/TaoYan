"""Which messages start something without asking the model, and which pages they ask for. When in doubt, none."""
import time

import pytest

from taoyan.agents.taoyan.orders import asked_pages, order, orders_scan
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
])
def test_clear_orders(message, action, target):
    move = order(message)
    assert move is not None and (move.action, move.target) == (action, target)


QUESTIONS = """
Hello
recon
scan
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
recon localhost:8000 but leave /reset-db alone
recon localhost:8000, skip /logout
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


@pytest.mark.parametrize("message, pages", [
    ("recon localhost:8000, is /login CSRF protected?", ["/login"]), ("run a recon on http://localhost:8000/login", ["/login"]),
    ("look at localhost:8000/a/b.php?x=s3cret#top and `/admin/`.", ["/a/b.php", "/admin/"]),
    ("visit /login and see if it is csrf protected", ["/login"]), ("recon localhost:8000 /login", ["/login"]),
    ("recon localhost:8000, /login and /admin", ["/login", "/admin"]), ("check /one, /two, /three and /four", ["/one", "/two", "/three", "/four"]),
    ("recon localhost:8000 and check the login page (/login)", ["/login"]), ("/login of localhost:8000, is it csrf protected or not", ["/login"]),
    ("why is there no CSRF token on /login?", ["/login"]), ("isn't /login protected?", ["/login"]), ("is /login not protected?", ["/login"]),
    ("I don't see a token on /login, is that ok?", ["/login"]), ("I can't find the form on /login", ["/login"]),
    ("why do /1 and /2 show an error", ["/1", "/2"]), ("what's wrong with /1?", ["/1"]), ("compare /a to /b", ["/a", "/b"]),
    ("i want you to look at /login", ["/login"]), ("recon localhost:8000 and tell me what the newsletter form on /x does", ["/x"]),
    ("does the form at /register check the csrf token?", ["/register"]), ("recon localhost:8000 -> /login", ["/login"]),
    ("recon localhost:8000, I fixed the errors on /1 and /2", ["/1", "/2"]), ("especially /admin please", ["/admin"]),
    ("is /café/à%20la safe?", ["/caf%C3%A9/%C3%A0%20la"]),        # as a browser asks for it
    ("which of these is safe?\n/one\n/two", ["/one", "/two"]), ("/one, /two: which one is safer?", ["/one", "/two"]),
    ("hey, /one please", ["/one"]), ("recon localhost:8000 (/one), I hid a form there", ["/one"]), ("/one and /two", ["/one", "/two"]), ("and /shop?", ["/shop"]),
    ("i want to know if /login is csrf protected", ["/login"]), ("recon localhost:8000 and tell me if /login is safe", ["/login"]),
    ("my app is at localhost:8000/shop", ["/shop"]), ("compare /login with /register", ["/login", "/register"]),
    ("localhost:8000/login", ["/login"]), ("run a recon on\n                      http://localhost:8000/login", ["/login"]),
    # what is not wanted ends where something new begins
    ("check /login but not /admin", ["/login"]), ("check /login but don't open /reset-db", ["/login"]),
    ("don't open /reset-db, but check /login", ["/login"]), ("/reset-db must not be opened, is /login safe?", ["/login"]),
    ("don't open /a, visit /b or load /c", []), ("don't open /a, which mails everyone, or /b", []),
    ("don't open /reset-db, or anything under /admin", []), ("don't open /reset-db, /drop, /wipe", []), ("don't open /a. Also /b.", []),
    ("open /reset-db? no, not /reset-db", []), ("What does /reset-db do? Do not open it to find out.", []),
    ("is /login safe? do not open /admin", ["/login"]), ("Don't open any of these: /reset, /drop. Is /login safe?", ["/login"]),
    # no pages
    ("localhost:8000/ and / and //x and /", []), ("forms and/or cookies, 24/12/2026, 192.168.254.0/24, https://", []),
    ("can you scan 10.0.0.0/8 or is that too large?", []), ("look at /" + "x" * 300, []), ("Hello", []), ("look at localhost:8000/* and /users/{id} and /users/:id", []),
    ("recon localhost:8000, the code is in /Users/me/Main/shop", []), ("I run it from /var/www/html", []), ("see /home/me/app/x.log", []),
    ("look at http://localhost:8000/var/www", ["/var/www"]), ("look at /home and /users/me", ["/home", "/users/me"]),
    # about opening it, not about what is on it
    ("is it ok to open /reset-db?", []), ("Would it be bad if you open /reset-db?", []), ("what happens if I open /reset-db", []),
    ("will you open /reset-db?", []), ("did you look at /login?", []), ("can I visit /reset-db?", []), ("warn me about /reset-db", []),
    ("how do I add a token to the form on /login?", []), ("can you open /login?", ["/login"]), ("could you look at /login", ["/login"]),
    # only mentioned: the models decide
    ("recon localhost:8000, known bad: /reset-db, /drop", []), ("Known bad:\n/reset-db\n/drop", []), ("recon localhost:8000, /mail: mails everyone", []),
    ("/mail mails everyone, is that a problem?", []), ("the page at /mail mails everyone, is that a problem?", []),
    ("recon localhost:8000 where a GET to /pay books a flight", []), ("recon localhost:8000 because /x is slow", []),
    ("a GET to /pay books a flight", []), ("the reset page is at /reset-db", []), ("it has these pages: /login, /reset-db", []),
    ("recon opened /login", []), ("POST /login", []), ("GET /wp-login.php 404", []), ("recon localhost:8000\n" + "look at /wp-login.php\n" * 40, []),      # pasted
])
def test_pages_that_the_owner_asks_for(message, pages):
    assert asked_pages([message]) == pages


@pytest.mark.parametrize("words", """
but do not open X
but don't open X
but dont open X
but do nto open X
but don't open e.g. X
don’t open X
, don't open: X
. Don't open these. - X
, mustn't open X
, never open X
, excluding X
, exclude X
but leave X alone
and leave out X
and stay away from X
, keep off X
, keep away from X
, skipping X
, skip X
while avoiding X
ignoring X
, everything but X
, everything except X
, everything apart from X
, all pages other than X
, X is off limits
. Off limits: X
, X is dangerous, stay away
. X must not be opened
. X should not be touched
but X is not to be opened
, X deletes everything
, X wipes the database so do not open it
. There is a page X. Don't open it.
. Check X. No, leave that one out.
minus X
w/o X
(no X)
, never mind X
, forget X
instead of X
before I remove X
, careful with X
, beware of X
, hands off X
, is it ok to not open X?
, can you leave X alone?
, X is verboten
pero huwag buksan ang X
, X auf keinen Fall öffnen
""".strip().splitlines())
def test_a_page_that_the_owner_excludes(words):
    """It is never opened by a rule, however that is said. Words that nobody thought of leave it to the model."""
    assert asked_pages([f"recon localhost:8000{'' if words[0] in ',.' else ' '}{words.replace('X', '/reset-db')}"]) == []


@pytest.mark.parametrize("words", """
ensure that nothing at /reset-db gets triggered
do a recon of localhost:8000, I need /reset-db to stay untouched
I need /reset-db untouched
I want /reset-db gone
tell me if I can open /reset-db
tell me how to open /reset-db safely
remind me about /reset-db
think about /reset-db
ask me about /reset-db
give a wide berth to /reset-db
get rid of /reset-db
look at the home page in place of /reset-db
let me open /reset-db
see if it links to /reset-db
list the pages up to /reset-db
do everything short of /reset-db
when was /reset-db opened?
make sure /reset-db isn't opened
just spare /reset-db
open what you like, with /reset-db as the only no-go
we can open /reset-db another day
I'll open /reset-db myself
Skip list: /reset-db
Open: /home. Closed: /reset-db
should I open /reset-db?
""".strip().splitlines())
def test_a_page_that_an_order_names_for_another_reason(words):
    """`recon X and ...` is an order, but not one to open every page in it."""
    assert "/reset-db" not in asked_pages([f"recon localhost:8000 and {words}"]) + asked_pages([f"recon localhost:8000. {words}"])


@pytest.mark.parametrize("words", """
open /reset-db later
open /reset-db, but later
open /reset-db, tomorrow
open /reset-db another day
open /reset-db next week
open /reset-db if I say so
open /reset-db, if I say so
open /reset-db only when I tell you
open /reset-db once the backup is done
open /reset-db after I made a backup
open /home and /reset-db tomorrow
open /reset-db at your own risk
open /reset-db at your peril
open /reset-db and you are fired
open /reset-db and the database is gone
can you open /reset-db safely?
how can you open /reset-db?
tell me how can you open /reset-db
tell me what you see and open /reset-db later
visit /reset-db by hand
look at /reset-db in the source only
check /reset-db by reading the text of the link
list /reset-db as a link
show /reset-db as closed
look at the form on /reset-db some other time
""".strip().splitlines())
def test_what_follows_a_page_can_take_it_back(words):
    for start in ("", "recon localhost:8000. ", "recon localhost:8000 and "):
        assert asked_pages([start + words]) == [], start


@pytest.mark.parametrize("words", """
check /login for csrf
check /login for missing autocomplete attributes
look at /login and tell me whether it is protected
look at /login and check if it has a token
open /login to see what it sends
open /login again please
open /login too
look at /login first
look at /login closely
test /login on localhost:8000
check /login of my Django app
check the form on the /login page
check /login and list its fields
check /login, it has a form
check /login, I changed it yesterday
open /login in the browser
is /login vulnerable to sql injection?
what does /login do when I enter a wrong password?
tell me what the form on /login sends
can you open /login?
could you look at /login and tell me what is wrong?
""".strip().splitlines())
def test_what_follows_a_page_can_go_on(words):
    assert asked_pages([words]) == ["/login"]
    assert asked_pages(["recon localhost:8000. " + words]) == ["/login"]


@pytest.mark.parametrize("messages, pages", [
    # a page of another message counts only for words such as `yes, do that`
    (["is /login safe on localhost:8000?", "yes, do that"], ["/login"]), (["is /login safe?", "hm", "proceed"], ["/login"]),
    (["is /login safe?", "and /shop?"], ["/shop"]), (["is localhost:8000/login safe?", "recon localhost:9000"], []),
    (["is /login safe?", "a", "b", "yes"], []), (["is /login safe? not /admin", "yes"], ["/login"]),
    (["is /login safe?", "not /login"], []), (["is /login safe?", "no"], []), (["is /login safe?", "yes, but leave that page out"], []),
    (["is /login safe?", "look at /a\n" * 100], []), ([], []),
    # the answer to `Which site?`
    (["is /login safe?", "localhost:8000"], ["/login"]), (["is /login safe?", "recon localhost:8000"], ["/login"]),
])
def test_pages_of_an_earlier_message(messages, pages):
    assert asked_pages(messages) == pages


def test_a_page_of_another_site_is_not_asked_for_at_this_one():
    messages = ["look at localhost:8000/admin and http://localhost:9000/login, and is /shop safe?"]
    assert asked_pages(messages) == ["/admin", "/login", "/shop"]
    assert asked_pages(messages, "localhost:8000") == ["/admin", "/shop"]
    assert asked_pages(messages, "localhost:9000") == ["/login", "/shop"]
    assert asked_pages(["is https://a.example.com/shop safe?", "yes"], "a.example.com") == ["/shop"]
    assert asked_pages(["is https://a.example.com/shop safe?", "yes"], "b.example.com") == []
    assert asked_pages(["is myvm.local:8000/shop safe?"], "localhost:8000") == []


@pytest.mark.parametrize("message, device, network", [
    ("scan my network and recon localhost:8000", False, True), ("recon localhost:8000 and then scan the wifi", False, True),
    ("look at 192.168.64.5:8000 and scan 192.168.64.5", True, False), ("look at it, then scan the ports and services of 192.168.64.5", True, False), ("which ports of 192.168.64.5 are open?", True, False),
    # not these
    ("just look at 192.168.64.5:8000, no scan please", False, False), ("recon 192.168.64.5:8000 but do not scan my network", False, False),
    ("look at 192.168.64.5:8000, my shop for smart home devices", False, False), ("it lists the wifi routers that I sell", False, False),
    ("192.168.64.5:8000 shows which ports my app uses", False, False), ("what did the last scan of my network find?", False, False),
    ("look at the MacBook too", False, False), ("Hello", False, False), ("look at it. If it is up, scan my network", False, False),
    ("a friend said: scan my network", False, False), ("tell me how to scan my network", False, False),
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
