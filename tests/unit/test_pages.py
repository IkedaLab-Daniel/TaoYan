"""Which pages the owner's words ask for. When in doubt, none."""
import pytest

from taoyan.agents.taoyan.pages import asked_pages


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
