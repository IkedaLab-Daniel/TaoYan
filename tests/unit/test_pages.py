"""What the owner's words say about pages: which to open, which to leave alone, and when only the owner can tell."""
import time

import pytest

from taoyan.agents.taoyan.wishes import asked_pages, wishes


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
    ("did Dandelion open /reset-db?", []), ("why has daisy been on /login?", []),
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


# --- which pages are left alone, and for which the owner is asked ---

AT = "localhost:8000"


def meant(*messages, site=AT, **more):
    """What the messages say, as (asked, left alone, unclear)."""
    found = wishes(messages, site, **more)
    return found.asked, sorted(found.left_alone.paths), sorted(found.unclear)


LEAVE = """
leave X alone
please leave X alone
but leave X alone
and leave X alone please
leave the X page alone
leave the page X alone, it deletes everything
leave everything under X alone
leave out X
leave X out
leave X out of it
leave X closed
leave alone X
can you leave X alone?
let X be
don't open X
dont open X
don’t open X
do not open X!!!
DO NOT OPEN X
never open X
never ever open X
please do not open X
do nto open X
don't open: X
don't open e.g. X
don't open X, it resets the database
don't open X it resets the database
don't open X because it resets the database
don't open X until I say so
don't open X under any circumstances
don't open anything under X
don't open the page at X
don't open the X page
don't you dare open X
don't touch X
don't visit X
don't go to X
don't go anywhere near X
don't call X
don't request X
don't click on X
don't look at X
don't check X
you must not open X
you should not open X
you should never open X
I want you to never open X
I want you to leave X alone
make sure you don't open X
make sure not to open X
make sure to leave X alone
don't forget to leave X alone
remember to skip X
skip X
skip the X page
and skip X
skipping X
avoid X
avoid opening X
while avoiding X
ignore X
exclude X
excluding X
omit X
except X
except for X
everything except X
check everything except X
everything but X
open all pages but X
any page but X
all pages other than X
everything apart from X
without X
without opening X
w/o X
minus X
but not X
just not X
(no X)
stay away from X
and stay out of X
, keep off X
keep away from X
keep your hands off X
hands off X
hands off of X
steer clear of X
with the exception of X
never mind X
forget X
X is off limits
X is off-limits
X must not be opened
X mustn't be opened
X should not be visited
X should never be opened
X must stay closed
X stays closed
X is not to be opened
keep X closed
Off limits: X
Do not open: X
Skip: X
Hands off: X
Excluded: X
X wipes the database so do not open it
X wipes the database, don't open it
X wipes the database. Don't open it!
There is a page X. Leave it alone.
Check X. No, leave that one out for now.
skip the reset page (X)
leave the reset page (X) alone
plz dont open X thx
there's no need to open X
don't bother with X
don't bother opening X
I'd rather you didn't open X
I'd prefer you skip X
I don't want you to open X
I don't want X to be opened
you are not allowed to open X
you're not allowed to open X
it is forbidden to open X
under no circumstances open X
do not under any circumstances open X
do not send a request to X
don't send any requests to X
don't make any request to X
don't follow the link to X
leave X for now
leave X as it is
leave X for later
check every link besides X
check everything besides X
Out of scope: X
Not in scope: X
X: don't open!
X (skip)
there is a link to X, please don't follow it
X empties the db, stay away
X empties the db, don't touch
X empties the db, it's off limits
X empties the db, it must not be opened
X empties the db. Keep it closed.
X should be skipped
X is to be avoided
X can be skipped
let's skip X
with X left out
leave the X folder alone
leave the whole X section alone
don't do anything with X
don't go on X
don't open X ok?
this time leave X alone
remember that you must not open X
What does X do? Do not open it to find out.
refrain from opening X
please refrain from visiting X
don't even think about opening X
don't dig into X
X is not part of this test
X isn't part of the recon
""".strip().splitlines()


@pytest.mark.parametrize("words", LEAVE)
def test_a_page_that_the_owner_leaves_alone(words):
    for start in ("", "recon localhost:8000. ", "recon localhost:8000, is /login safe? "):
        asked = ["/login"] if "/login" in start else []
        assert meant(start + words.replace("X", "/reset-db")) == (asked, ["/reset-db"], []), start


@pytest.mark.parametrize("message, left", [
    ("don't open /a, /b or /c", "/a /b /c"), ("don't open /a or /b", "/a /b"), ("leave /a and /b alone", "/a /b"),
    ("leave /a, /b and /c alone", "/a /b /c"), ("leave /a alone and /b too", "/a /b"), ("skip /a, /b, and /c please", "/a /b /c"),
    ("everything except /a, /b and /c", "/a /b /c"), ("do not open the pages /a and /b, they delete things", "/a /b"),
    ("/a, /b and /c are off limits", "/a /b /c"), ("/a and /b must not be opened", "/a /b"), ("don't open any of these: /a, /b", "/a /b"),
    ("Do not open these:\n/a\n/b", "/a /b"), ("don't open /a. Also /b.", "/a /b"), ("don't open /a, nor /b", "/a /b"),
    ("don't open /a and don't open /b", "/a /b"), ("skip /a skip /b", "/a /b"), ("skip /a dont open /b leave /c alone", "/a /b /c"), ("skip /a, leave /b alone", "/a /b"), ("/a and /b wipe things, don't open them", "/a /b"),
    ("don't open /admin/* or /users/{id}/delete", "/admin/%2A /users/%2A/delete"), ("skip /users/<int:id>/delete and /x/:id", "/users/%2A/delete /x/%2A"),
    ("skip /reset*", "/reset%2A"), ("skip **/reset**", "/reset"), ("leave reset.php alone", "/reset.php"), ("don't open admin/reset", "/admin/reset"),
    ("leave localhost:8000/a alone", "/a"), ("leave http://127.0.0.1:8000/a?x=1 alone", "/a"), ("leave http://localhost/a alone", "/a"),
])
def test_pages_that_the_owner_leaves_alone(message, left):
    for start in ("", "recon localhost:8000. "):
        assert meant(start + message) == ([], left.split(), []), start


@pytest.mark.parametrize("message, asked, left", [
    ("don't open /reset-db, any problems with /login?", "/login", "/reset-db"),
    ("skip /reset-db. /login safe?", "/login", "/reset-db"),
    ("check /login but leave /x alone", "/login", "/x"), ("check /login, leave /x alone", "/login", "/x"), ("leave /x alone, check /login", "/login", "/x"),
    ("leave /x alone and check /login", "/login", "/x"), ("leave /x alone, but check /login", "/login", "/x"), ("skip /x, check /login", "/login", "/x"),
    ("skip /x and check /login", "/login", "/x"), ("don't open /x, but check /login", "/login", "/x"), ("don't open /x. Check /login.", "/login", "/x"),
    ("check /login. /x is off limits", "/login", "/x"), ("/x is off limits, check /login", "/login", "/x"), ("check /login, /x is off limits", "/login", "/x"),
    ("is /login safe, and don't open /x", "/login", "/x"), ("check /login. /x wipes everything, don't open it", "/login", "/x"),
    ("check /login and leave the rest alone", "/login", ""), ("check /login, nothing else", "/login", ""), ("check /login, no scan please", "/login", ""),
    ("leave /admin alone but check /admin/login", "/admin/login", "/admin"), ("check /admin/login but leave /admin alone", "/admin/login", "/admin"),
    ("check /login, /x is off limits, it deletes the database", "/login", "/x"), ("check /login skip /x", "/login", "/x"), ("check /login not /x", "/login", "/x"),
    ("check /login but don't open /login", "", "/login"), ("open /x? no, not /x", "", "/x"),
    ("/x - do not touch. /login please", "/login", "/x"), ("the admin page is /x, hands off. /login please", "/login", "/x"),
    ("check /login, don't open: /x", "/login", "/x"), ("check /login, do not open these: /x", "/login", "/x"),
    ("don't open /x, check /login", "/login", "/x"), ("can you check /login but skip /x?", "/login", "/x"), ("could you please check /login, and leave /x alone?", "/login", "/x"),
    ("/x and /login: don't open any of these", "", "/login /x"), ("check /login and leave /x", "/login", "/x"),
])
def test_one_message_with_both(message, asked, left):
    assert meant("recon localhost:8000. " + message) == (asked.split(), left.split(), [])


@pytest.mark.parametrize("message", ["don't open /x, /login safe?", "skip /a, /x, /login protected?", "/x wipes all, /login safe?", "/x wipes all, don't open it. Also /login", "/x wipes all, don't open it, or /login", "/x - hands off. And /login.", "/x - do not touch, /login", "the admin page is /x, hands off, /login", "/x, skip, /login", "/x, off limits, /login please"])
def test_words_between_two_pages_can_mean_both(message):
    asked, left, unclear = meant("recon localhost:8000. " + message)
    assert asked == [] and "/x" in left + unclear and "/login" in left + unclear


UNCLEAR = """
any problem with opening X?
any problems when X is opened?
anything wrong if you open X?
anything on X gets wiped?
any thoughts before X?
X ok?
X safe to open?
the reset button is on X
the form on X is a trap
the bug is that X wipes everything
X is vulnerable to accidents
problems on X
anything on X is final
thoughts on X
we refrain from opening X
X is part of the backup
X wipes everything
X deletes all users
careful with X
be careful with X, it resets the database
X is dangerous
beware of X
open X later
open X when I say go
open X, but only after the backup
is it ok to open X?
should we open X?
can I open X?
would it be bad if you open X?
what happens if you open X?
X must not be open to everyone
X should not be visible without login
users must not open X
the reset page is at X
X is forbidden
X is closed
I would not say that X is safe to open
maybe not X
opening X resets the database
not sure about X
don't open only X
don't just open X
you can open X
let me open X myself
X
known bad: X
does X delete my data?
does X wipe the database on GET?
does opening X reset anything?
can X break something?
is X linked?
is X linked from the home page?
tell me if X is linked anywhere
tell me if X shows up
would a crawler open X?
would a bot find X?
be gentle with X
X wipes all, check it
did you see X?
do you have to open X?
what do you do when you open X?
my admin page is at X, be gentle
is it safe for you to visit X?
check X, just kidding
check X... just kidding
check X. On second thought, better not
check that nobody opens X
see that X stays untouched
make sure X is safe
make sure nothing happens to X
I'm not sure if I can open X
I'm not sure if X is safe to open
pay attention to X, it is live
I care about X
X is important
X is unsafe
I built X to clean up, is it safe?
X empties the shop, is it safe?
the logout is X
save X for last
recon opened X
I need X untouched
get rid of X
öffne X nicht
X auf keinen Fall öffnen
no abras X
huwag buksan ang X
""".strip().splitlines()


@pytest.mark.parametrize("words", [w for w in UNCLEAR if w != "X"])
def test_a_page_that_only_the_owner_can_decide_about(words):
    for start in ("", "recon localhost:8000. ", "recon localhost:8000, is /login safe? "):
        asked = ["/login"] if "/login" in start else []
        assert meant(start + words.replace("X", "/reset-db")) == (asked, [], ["/reset-db"]), start


@pytest.mark.parametrize("wish", ["is /login safe?", "check /login", "look at /login and tell me what you see", "I hid a form on /login", "/login please", "only /login"])
def test_no_wish_opens_a_page_that_the_same_message_warns_about(wish):
    for words in LEAVE + [w for w in UNCLEAR if w != "X"]:
        words = words.replace("X", "/reset-db")
        for message in (f"{wish}. {words}", f"{words}. {wish}", f"{wish}, {words}", f"{words}, {wish}", f"{wish} but {words}", f"{words}\n{wish}"):
            asked, left, unclear = meant(message)
            assert "/reset-db" not in asked and "/reset-db" in left + unclear, message


@pytest.mark.parametrize("words", """
is /login CSRF protected?
does /login have a CSRF token
check /login
please check the /login page
don't forget /login
don't forget to check /login
don't skip /login
don't miss /login
don't leave out /login
make sure to check /login
make sure you check /login
be sure to open /login
take a look at /login
take a closer look at /login
start with /login
focus on /login
only check /login
just check /login
I hid a form on /login
I get an error on /login
I get a 500 on /login
why does /login give a 500?
my login page is /login, is it csrf protected?
the login page is /login
the login is at /login, check if it is safe
check if /login is safe
is /login protected?
does /login need a password?
can everyone see /login?
can anyone open /login without a password?
what does /login show without a login?
what does /login show if I am not logged in?
what can a visitor see on /login?
can you find the form on /login?
find out what /login does
look at /login and /login only
I think the form on /login is broken
something is wrong with /login
there is a form on /login, look at it
/login has a form, is it safe?
/login: is it safe?
is there anything wrong with /login?
how safe is /login?
how is /login protected?
which cookies does /login set?
the form on /login should have a token, does it?
check login.php
is login.php safe?
verify that /login has a token
verify /login is csrf protected
and verify that /login has a token
and summarize /login
does /login reset the token?
does the form on /login send a token?
check that /login is safe
I'd like you to look at /login
I wonder if /login is safe
I'm not sure if /login is safe
I've added a form on /login
first /login
include /login
please include /login too
don't forget to include /login
I'm mostly interested in /login
the interesting page is /login
I hid a form somewhere under /login
the contact form is on /login
my new page is /login, check it
I think /login is vulnerable
I think /login is not protected
/login might be vulnerable
/login looks weird
/login may have a problem
/login gives me a 500
I just fixed /login, is it safe now?
I added /login. Is it protected?
why can't I open /login?
why can I see /login without a login?
are the cookies of /login safe?
can you reach /login?
give me details about /login
I need details on /login
find the bug on /login
figure out what /login does
explain /login
audit /login
recheck /login
load /login and check its headers
tell me which cookies /login sets
give me a summary of /login
summarize /login
double check /login
starting with /login
what do you see on /login?
what do you think about /login?
why do I get a 404 on /login?
why do I see an error on /login?
I forgot what /login does
/login is new, check it
/login is my new page, check it out please
there is a page /login. Look at it.
any problems with /login?
any issues on /login?
Any forms on /login?
any csrf token on the page /login?
anything wrong with /login?
anything interesting on /login?
see anything unusual on /login?
do you notice anything strange on /login?
problems on /login?
any thoughts on /login?
/login safe?
/login protected?
the hidden form is on /login
the bug is in /login.php
the vulnerable form is at /login
there is an sql injection on /login
/login is vulnerable to xss
I think /login is vulnerable to sql injection
/login looks vulnerable to csrf
dig into /login
dig deeper into /login
have a look, esp. /login
""".strip().splitlines())
def test_a_clear_wish_needs_no_question(words):
    page = "/login.php" if "login.php" in words else "/login"
    for start in ("", "recon localhost:8000. "):
        assert meant(start + words) == ([page], [], []), start


def test_a_message_without_pages():
    for message in ("", "Hello", "recon localhost:8000", "recon localhost:8000 and tell me what is exposed", "24/7, and/or 1/2, he/she", "leave me alone"):
        assert meant(message) == ([], [], []), message


# --- in a whole chat ---

def test_left_alone_counts_for_the_whole_chat():
    leave = "recon localhost:8000 but leave /reset-db alone"
    assert meant(leave, "a", "b", "c", "d", "recon it again") == ([], ["/reset-db"], [])
    assert meant(leave, "recon localhost:9000", site="localhost:9000") == ([], ["/reset-db"], [])
    assert meant(leave, "check /login") == (["/login"], ["/reset-db"], [])


@pytest.mark.parametrize("later, now", [
    ("open /reset-db", "asked"), ("please check /Reset-DB/ now", "asked"), ("recon localhost:8000 and open /reset-db", "asked"), ("can you open /reset-db?", "asked"),
    # a question is no order, and neither is what sounds like a limit
    ("what is on /reset-db?", "unclear"), ("tell me about /reset-db", "unclear"), ("show me what /reset-db does", "unclear"), ("is /reset-db linked?", "unclear"),
    ("you can open /reset-db now", "unclear"), ("I fixed /reset-db", "unclear"), ("/reset-db", "unclear"),
    ("did you leave /reset-db alone?", "left"), ("/reset-db is dangerous", "left"), ("never open /reset-db", "left"),
    ("open /reset-db later", "unclear"), ("ok", "left"), ("what is on /login?", "left"),
    # `it` can be the page or the site
    ("open it", "unclear"), ("ok, visit it now", "unclear"), ("please check it now", "left"), ("look at it again", "left"), ("test it", "left"), ("try it again", "left")])
def test_what_can_open_a_page_again(later, now):
    asked, left, unclear = meant("leave /reset-db alone", later)
    here = {"asked": [p for p in asked if p != "/login"], "left": left, "unclear": unclear}
    assert [k for k, pages in here.items() if pages] == [now]


def talked(*lines, **more):
    """What the owner's messages mean at last. TaoYan says the lines that begin with `>`."""
    messages, replies, said = [], [], ""
    for line in lines:
        if line.startswith(">"):
            said += line[1:]
        else:
            messages, replies, said = [*messages, line], [*replies, said], ""
    return meant(*messages, replies=replies, **more)


@pytest.mark.parametrize("reply, answer", [
    ("There is a link to /reset-db. Shall I open it?", "no"), ("Shall I open /reset-db?", "no thanks"), ("Shall I open /reset-db? It looks like a reset.", "nope, better not"),
    ("Shall I open /reset-db?", "no way"), ("Shall I open /reset-db?", "absolutely not"), ("Shall I open /reset-db?", "negative"), ("/reset-db was not opened.", "keep it that way"),
    ("Do you want me to look at /reset-db?", "no, leave it alone"), ("The site links to /reset-db.", "don't open that"), ("I can look at /about and /reset-db next.", "leave them alone"),
    ("There is /reset-db, linked from /about. Do you want me to open that page?", "No!"), ("Shall I open /reset-db? Or scan your network?", "no"),
    ("/reset-db seems to delete data. Should I leave it alone?", "yes"), ("Should I leave /reset-db alone?", "yes please"), ("I would leave /reset-db alone, ok?", "ok, thanks")])
def test_an_answer_can_leave_a_page_alone_that_taoyan_named(reply, answer):
    asked, left, unclear = talked("recon localhost:8000", ">" + reply, answer, ">Fine.", "recon it again")
    assert "/reset-db" in left and asked == unclear == []


@pytest.mark.parametrize("reply, answer", [
    ("The site links to /about. Shall I scan your network too?", "no"), ("I looked at /about. Which site do you mean?", "no idea"), ("The form is at /about.", "no"),
    ("Shall I open /about?", "yes"), ("Shall I open /about?", "what is on it?"), ("Shall I open /about?", "Hello"), ("", "no"), ("Shall I open it?", "no")])
def test_other_answers_leave_nothing_alone(reply, answer):
    assert talked("recon localhost:8000", ">" + reply, answer) == ([], [], [])


@pytest.mark.parametrize("answer", ["it wipes the db", "hm, that would delete my data", "careful, it is live", "later", "no, that one wipes everything", "I'm not sure, it is dangerous"])
def test_an_answer_that_sounds_like_a_limit(answer):
    assert talked("recon localhost:8000", ">There is a link to /reset-db. Shall I open it?", answer) == ([], [], ["/reset-db"])


@pytest.mark.parametrize("answer", ["no way", "absolutely not", "none", "god no", "nah", "no thanks"])
def test_a_no_is_no_limit_for_the_model(answer):
    assert wishes(["recon localhost:8000", answer], AT).limits == []


def test_a_reason_in_an_answer_is_about_the_offered_page():
    chat = {"messages": ["recon localhost:8000", "hm, that would delete my data"], "site": AT}
    assert wishes(**chat, replies=["", "Shall I open /reset-db?"]).limits == []
    assert wishes(**chat, replies=["", "Which site?"]).limits == ["hm, that would delete my data"]
    more = wishes([AT, "no, it wipes all, and don't touch the shop"], AT, replies=["", "Shall I open /reset-db?"])
    assert more.limits == ["no, it wipes all, and dont touch the shop"] and more.unclear == ["/reset-db"]


def test_an_answer_that_is_not_clear():
    assert talked(">Should I check /login on localhost:8000?", "no, on localhost:9000") == ([], [], ["/login"])
    assert talked(">Shall I leave /reset-db alone?", "no") == ([], [], ["/reset-db"])
    assert talked(">Shall I open /reset-db?", "no, look at /login") == (["/login"], [], ["/reset-db"])
    assert talked(">Shall I open /reset-db?", "no, open /reset-db later", "ok") == ([], [], ["/reset-db"])


def test_no_to_a_page_that_was_opened_already():
    assert talked("is /login safe?", ">Shall I open /login again?", "no", opened=["/login"]) == ([], [], [])


def test_a_question_that_was_answered_raises_no_doubt_later():
    leave = "leave /reset-db alone"
    assert meant(leave, "what is on /reset-db?") == ([], [], ["/reset-db"])
    assert meant(leave, "what is on /reset-db?", "recon localhost:8000 again") == ([], ["/reset-db"], [])
    assert meant(leave, "open it", "no", "recon localhost:8000 again") == ([], ["/reset-db"], [])
    assert meant("/reset-db wipes everything", "ok", "recon localhost:8000") == ([], [], ["/reset-db"])     # this was never answered
    said = [leave, "what is on /reset-db?", ">I left /reset-db alone. Shall I open it?"]
    assert talked(*said, "yes please") == talked(*said, "yes, open it") == ([], [], ["/reset-db"])
    assert talked(*said, "no") == talked(*said, "yes, recon the rest") == ([], ["/reset-db"], [])


def test_more_pages_than_those_that_are_left_alone():
    leave = "leave /reset alone"
    assert meant(leave, "careful with /reset*") == ([], ["/reset"], ["/reset%2A"])
    assert meant(leave, "/reset* is what I meant", "recon localhost:8000") == ([], ["/reset"], ["/reset%2A"])
    assert meant(leave, "careful with /reset/*, and with /shop/reset") == ([], ["/reset"], [])          # these belong to it
    assert meant("leave /users/*/delete alone", "careful with /users/{id}/delete") == ([], ["/users/%2A/delete"], [])
    assert meant("leave /users/*/delete alone", "careful with /users/*") == ([], ["/users/%2A/delete"], ["/users/%2A"])


def test_it_is_what_was_named_last():
    leave = "leave /reset-db alone"
    assert talked(leave, ">The site links to /about.", "open it") == ([], ["/reset-db"], [])
    assert talked(leave, ">I left /reset-db alone, as you asked.", "open it") == ([], [], ["/reset-db"])
    assert talked("is /login safe?", ">At which site?", "check it") == (["/login"], [], [])


def test_a_long_reply_is_read_in_a_moment():
    begin = time.perf_counter()
    for reply in ("/a " * 40_000, "Shall I open /a? " * 8_000, "it that them " * 10_000):
        talked("recon localhost:8000", ">" + reply, "no, leave it alone")
    assert time.perf_counter() - begin < 5


def test_an_area_and_what_is_in_it():
    leave = "leave /admin alone"
    assert meant(leave, "check /admin/login") == (["/admin/login"], ["/admin"], [])
    assert meant(leave, "is /admin/login safe?") == ([], ["/admin"], ["/admin/login"])
    assert meant("check /admin/login", leave) == ([], ["/admin"], [])       # the newer wish counts
    assert meant("is /admin/login safe? Don't open anything under /admin") == ([], ["/admin"], ["/admin/login"])
    found = wishes(["leave /admin alone but check /admin/login", "hm"], AT).left_alone
    assert found.covers("/admin/users") and not found.covers("/admin/login")
    assert not wishes([leave, "open /admin"], AT).left_alone.covers("/admin/users")


def test_what_the_owner_said_when_asked():
    said = ["/reset-db wipes everything", "recon localhost:8000"]
    assert meant(*said) == ([], [], ["/reset-db"])
    assert meant(*said, answers=[(2, "/reset-db", False)]) == ([], ["/reset-db"], [])
    assert meant(*said, answers=[(2, "/reset-db", True)]) == (["/reset-db"], [], [])
    assert meant(*said, "ok", answers=[(2, "/reset-db", True)]) == ([], [], [])
    assert meant("/users/{id}/delete wipes one", answers=[(1, "/users/%2A/delete", True)]) == ([], [], [])     # this is no page
    # what is said later counts again
    assert meant(*said, "check /reset-db", answers=[(2, "/reset-db", False)]) == (["/reset-db"], [], [])
    assert meant(*said, "careful with /reset-db", answers=[(2, "/reset-db", True)]) == ([], [], ["/reset-db"])
    assert meant(*said, "I renamed /reset-db", answers=[(2, "/reset-db", True)]) == ([], [], [])


def test_a_page_that_the_owner_asked_for_can_be_mentioned():
    ask = "is /login safe?"
    assert meant(ask, "the menu on /login is broken") == ([], [], [])
    assert meant(ask, "/login is dangerous") == ([], [], ["/login"])
    assert meant("leave /login alone", "the menu on /login is broken") == ([], [], ["/login"])


@pytest.mark.parametrize("words", ["the menu on X is broken", "X calls my mom", "last time you opened X", "X is live"])
def test_a_page_that_a_recon_found_by_itself_is_asked_about(words):
    """It may have done harm already, and no rule knows every word for that."""
    words = words.replace("X", "/reset-db")
    assert meant("recon localhost:8000", words, "recon it again", opened=["/reset-db"]) == ([], [], ["/reset-db"])


@pytest.mark.parametrize("words", """
X nuked my tables
oh no, X trashed the db
X broke everything
the db is empty, X broke it
I lost my data because of X
X costs me money
X costs 5 euros per call
I lost all tables, was that X?
opening X is irreversible
X is a kill switch
X ruined my day
""".strip().splitlines())
def test_words_for_harm_close_a_page_that_was_asked_for(words):
    assert meant("check /reset-db", words.replace("X", "/reset-db"), opened=["/reset-db"]) == ([], [], ["/reset-db"])


@pytest.mark.parametrize("words", """
I fixed /login, recon again
ok I added a csrf token to /login, check again
I changed /login. recon again please
fixed the headers on /login, can you recheck?
updated /login, retry
I've updated the form on /login, please run it again
I just deployed the new /login, recon again
/login is fixed, recon again
/login is fixed now, look again
the form on /login is fixed, test it again
/login should be fine now, run it again
/login works now, try again
/login changed, recon again
/login has a token now, look again
/login now has a token, please run the recon again
/login gave me a 500, try again
recon again, I fixed /login
do the recon again please, I added a token to /login
""".strip().splitlines())
def test_another_look_at_a_page_that_was_changed(words):
    assert meant("recon localhost:8000", words, opened=["/login"]) == (["/login"], [], [])


@pytest.mark.parametrize("words", """
I fixed X
I fixed X, don't recon again
I fixed X, recon again later
I fixed X, recon the others again
I fixed what X broke, recon again
I fixed the tables after X, recon again
I fixed X, it wipes all, recon again
I restored the db after X, recon again
I removed X, recon again
I removed the link to X, recon again
I see X, recon again
I added X for the tests, recon again
you opened X, recon again
X is fine, recon again
X is live now, recon again
recon again, you opened X
""".strip().splitlines())
def test_another_look_that_may_not_be_at_that_page(words):
    assert meant("recon localhost:8000", words.replace("X", "/reset-db")) == ([], [], ["/reset-db"])


def test_no_is_not_about_a_page_that_was_opened():
    assert meant("is /login safe?", "no") == ([], [], ["/login"])
    assert meant("is /login safe?", "no", opened=["/login/"]) == ([], [], [])


def test_pages_at_another_site():
    assert meant("leave localhost:9000/admin alone, recon localhost:8000") == ([], [], [])
    assert meant("localhost:9000/reset wipes all, recon localhost:8000") == ([], [], [])
    assert meant("leave www.example.com/admin alone", site="example.com") == ([], ["/admin"], [])      # a redirect can lead there
    assert meant("leave localhost/admin alone") == ([], ["/admin"], []) and meant("localhost/admin is dangerous") == ([], [], ["/admin"])


# --- limits without a page, and nothing else ---

@pytest.mark.parametrize("message, limits", [
    ("recon localhost:8000 but leave the admin area alone", ["recon localhost:8000, but leave the admin area alone"]),
    ("Hi. Please skip the checkout! Recon localhost:8000", ["Please skip the checkout"]), ("don't open anything that deletes data", ["dont open anything that deletes data"]),
    ("recon localhost:8000", []), ("recon localhost:8000, no scan please", []), ("don't scan my network, recon localhost:8000", []),
    ("recon localhost:8000. Don't scan anything that deletes data", ["Dont scan anything that deletes data"]), ("don't scan the admin pages", ["dont scan the admin pages"]), ("leave /admin alone", []), ("I can't find the form", []), ("/x wipes all, don't open it", []),
    ("/x must not be opened, it wipes all", []), ("is /x safe? No.", []), ("leave /x alone, and don't touch the shop", ["leave /x alone, and dont touch the shop"])])
def test_limits_without_a_page(message, limits):
    assert wishes([message], AT).limits == limits and wishes([message, "a", "b", "c", "d"], AT).limits == limits


@pytest.mark.parametrize("message", ["recon localhost:8000 but leave /x alone. It wipes everything.", "don't open /x! It logs me out", "skip /x and /y. They delete things.",
                                     "/x is off limits. This deletes the db", "/x? leave it alone. It wipes all."])
def test_a_reason_in_the_next_sentence_is_no_other_limit(message):
    found = wishes([message], AT)
    assert found.limits == [] and "/x" in found.left_alone.paths and found.unclear == []


@pytest.mark.parametrize("words", """
don't break anything
please don't break my app
don't change anything please
don't delete anything
I don't want you to modify any data
don't damage the database
don't write anything to the db
don't attack it
do not brute force it
don't attack anything
don't touch anything
don't trigger anything
don't send anything
don't send real mails
don't create accounts
don't submit the form
don't fill in the form
never submit forms
don't log in
you don't need to log in
no need to log in
don't guess passwords
no brute force please
no attacks
no fuzzing
just look, don't touch
look but don't touch
""".strip().splitlines())
def test_a_caution_is_not_about_which_pages_to_open(words):
    for message in (f"recon localhost:8000 and check /login. {words}", f"is /login safe? {words}", f"{words}. Is /login safe?",
                    f"check /login, {words}", f"{words}, and check /login", f"check /login, /admin and /shop. {words}"):
        found = wishes([message], AT)
        pages = ["/login", "/admin", "/shop"] if "/admin" in message else ["/login"]
        assert (found.asked, found.left_alone.paths, found.unclear, found.only) == (pages, (), [], False), message
        assert found.limits, message        # the model that plans the recon knows it
    assert not wishes([f"recon localhost:8000. {words}"], AT).only


@pytest.mark.parametrize("words", ["don't take too long", "no need to rush", "don't explain too much", "no jargon please", "don't worry", "no long answers",
                                   "I don't have a test account", "don't overthink it"])
def test_a_remark_that_limits_nothing(words):
    for message in (f"recon localhost:8000 and check /login. {words}", f"is /login safe? {words}", f"{words}. Is /login safe?", f"check /login, {words}"):
        found = wishes([message], AT)
        assert (found.asked, found.left_alone.paths, found.unclear, found.limits, found.only) == (["/login"], (), [], [], False), message


def test_what_a_caution_can_go_with():
    for words in ("I hid a form on /login", "the login page is /login", "there is a bug on /login", "I just made /login. Check it", "I fixed /login, recon again"):
        assert meant(f"{words}. Don't break anything") == (["/login"], [], []), words
    for words in ("I just made /login. Check it", "is /login safe?", "check /admin and /login"):
        assert "/login" in meant(f"{words}. Don't attack it")[0], words


def test_a_caution_without_an_own_sentence():
    for words in ("without breaking anything", "without changing any data", "without submitting anything", "but don't attack it", "but don't hack it"):
        assert meant(f"recon localhost:8000 and check /login {words}") == (["/login"], [], []), words


@pytest.mark.parametrize("page", ["/delete-user", "/send-mail", "/reset-db", "/logout", "/user/remove", "/db/clear.php", "/export", "/cron/run", "/newsletter/unsubscribe"])
def test_a_page_that_may_do_what_a_caution_is_about(page):
    for message in (f"check {page}. Don't break anything", f"open {page}, don't change anything", f"is {page} safe? don't send anything",
                    f"check /login and {page} without breaking anything"):
        assert meant(message) == (["/login"] if "/login" in message else [], [], [page]), message


@pytest.mark.parametrize("message", """
/x, don't break anything
/x. Don't break anything
don't break anything, /x
/x, just look, don't touch
check /x, be careful
/x does a lot, don't break anything
don't break anything on /x
the admin page is /x, don't attack it
I hid a form on /x. Don't attack it
is it safe to open /x? don't break anything
check /x later, don't break anything
check /x if it doesn't break anything
check /x unless it breaks something
check /x. It must not send anything
check /x. Nothing must be deleted
check /x. No data may be lost
check /x. don't break anything by opening it
don't break anything like /x
don't delete anything, /x does
""".strip().splitlines())
def test_more_than_a_caution(message):
    assert meant(message) == ([], [], ["/x"]), message


@pytest.mark.parametrize("message", ["check /x, don't open it", "check /x, don't touch it", "check /x. don't attack it or open it", "check /x, but don't run it",
                                     "check /x. Don't break anything, so don't open it", "don't break anything. leave /x alone"])
def test_a_caution_and_a_page_that_is_left_alone(message):
    assert meant(message) == ([], ["/x"], []), message


def test_a_reason_for_nothing_is_a_limit():
    assert wishes(["leave /x alone. The shop is live. It charges real cards"], AT).limits == ["It charges real cards"]
    assert wishes(["recon localhost:8000. It wipes everything"], AT).limits == ["It wipes everything"]


@pytest.mark.parametrize("message, only", [
    ("only look at /login", True), ("recon localhost:8000, only check /login", True), ("check /login only", True), ("only /login please", True),
    ("check /login, nothing else", True), ("check /login and no other pages", True), ("check /login and leave the rest alone", True),
    ("check /login, don't open anything else", True), ("just the home page of localhost:8000", True), ("recon localhost:8000, skip all other pages", True),
    ("only the home page", True), ("don't open any pages", True), ("don't follow links", True), ("don't follow any links, please", True), ("don't click on anything", True),
    ("don't open anything that deletes data", False), ("don't open pages with a form", False), ("don't open any pages under /admin", False),
    ("check /login", False), ("just check /login", False), ("not only /login", False), ("don't only check /login", False), ("I only have one form", False),
    ("only check the headers", False), ("recon localhost:8000, what else is there?", False)])
def test_no_other_pages(message, only):
    message = message if AT in message else f"recon {AT}. {message}"
    assert wishes([message], AT).only is only and wishes([message, "yes, do that"], AT).only is only
    assert wishes([message, "recon localhost:9000"], "localhost:9000").only is False


@pytest.mark.parametrize("messages, asked, only", [
    # of a recon as such: no other step
    (["recon localhost:8000, nothing else"], [], False), (["recon localhost:8000 and nothing more"], [], False), (["recon localhost:8000, leave the rest alone"], [], False),
    (["recon localhost:8000, check /login", "recon localhost:8000 again, nothing else"], [], False),
    # of pages, also those in the message before
    (["is /login safe?", "recon localhost:8000, nothing else"], ["/login"], True),
    (["is /login safe?", "yes, nothing else"], ["/login"], True), (["is /login safe?", "yes, no other pages please"], ["/login"], True),
    (["is /login safe?", "yes, and don't open anything else"], ["/login"], True), (["recon localhost:8000 and don't open anything else"], [], True),
    (["recon localhost:8000, no other pages"], [], True), (["I have a page /login", "yes, nothing else"], [], False),
    # none at all
    (["check /login", "only the home page"], [], True), (["check /login", "don't open any pages"], [], True),
    (["check /login, nothing else", "is /about safe?"], ["/about"], False)])
def test_what_nothing_else_is_about(messages, asked, only):
    found = wishes(messages, AT)
    assert (found.asked, found.only) == (asked, only)


# --- pasted texts ---

def test_a_pasted_text():
    """Only clear exclusions count in it, and words that sound like a limit lead to the question."""
    log = "GET /login 200\nPOST /login 302\nlook at /wp-login.php\n" * 20
    assert meant(log) == ([], [], []) and wishes([log + "do not worry"], AT).only is False
    assert meant(log + "never open /reset-db") == ([], ["/reset-db"], [])
    assert meant(log + "careful with /drop") == ([], [], ["/drop"])


@pytest.mark.parametrize("text", ["/a" * 25_000, "a" + " " * 50_000 + "b", "and " * 12_000 + "x", "no a b c " * 5_000, "/a, " * 12_000, "leave /a " * 6_000,
                                  "don't open /a, " * 4_000, "".join(f"skip /p{i}, " for i in range(4_000)), "".join(f"/p{i} is not ok. " for i in range(3_000)),
                                  "don't open " * 5_000, "don't open the " + "page " * 10_000, "/a and " * 8_000 + "are off limits", "leave " + "/a and " * 8_000,
                                  "/a* " * 12_000, "/x/{id} " * 7_000, "http://localhost:8000/a " * 2_500],
                         ids=["one path", "spaces", "and", "no", "paths", "leave", "don't", "skip", "not", "verbs", "names", "list", "open end", "stars", "ids", "urls"])
def test_a_long_text_is_read_in_a_moment(text):
    begin = time.perf_counter()
    wishes(["recon localhost:8000, is /login safe?", text, "yes"], AT)
    assert time.perf_counter() - begin < 5
