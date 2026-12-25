"""How the owner's sentences are read, and which words say what is not wanted."""
import time

import pytest

from taoyan.agents.taoyan.words import is_question, limits, sentences, unaddressed, wanted


def read(message):
    return [[" ".join(part.words) for part in parts] for parts in sentences(message)]


@pytest.mark.parametrize("message, parts", [
    ("recon localhost:8000, is /login safe? Thanks!", [["recon localhost:8000", "is /login safe"], ["Thanks"]]),
    ("look at http://localhost:8000/a.php?x=1. Then /b.", [["look at http://localhost:8000/a.php?x=1"], ["Then /b"]]),
    ("don't open these:\n- /a\n- /b", [["dont open these"], ["/a"], ["/b"]]), ("it’s my shop (v1.2)", [["its my shop", "v1.2"]]),
    ("not e.g. /a or i.e. /b etc. or /c", [["not e.g /a or i.e /b etc or /c"]]),        # still the same sentence
    ("check /a but not /b", [["check /a", "but not /b"]]), ("open /a and don't open /b", [["open /a", "and dont open /b"]]),
    ("see /a and /b - now", [["see /a and /b", "now"]]), ("recon x -> /login", [["recon x", "/login"]]), ("", []), (" ?! ", []),
])
def test_sentences_and_their_parts(message, parts):
    assert read(message) == parts


def only(message):
    (part,), = sentences(message)
    return part


@pytest.mark.parametrize("text", ["is /login safe", "and what about /x", "Why is it slow?", "isn't it safe", "can you see it", "what's there"])
def test_questions(text):
    assert is_question(only(text))


@pytest.mark.parametrize("text", ["open /login", "do not open it", "don't", "it is safe?", "/login is slow", "so be it"])
def test_no_questions(text):
    """A question mark alone makes none."""
    assert not is_question(only(text))


@pytest.mark.parametrize("text", """
do not open /x
please don't
not that one
no
no scan please
never touch /x
without /x
the exception is /x
leave /x alone
stay away from /x
keep it closed
hands off
off-limits
that one is off limits
but /x
everything apart from /x
/x deletes everything
/x will wipe the database
careful with /x
hold off on /x
is it ok to not open /x
can you leave it alone
why was /x not opened
I don't want you to open it
you don't need to look at it
no /x
not before I say so
/x is not for you
is it safe to open /x
what happens if I open /x
""".strip().splitlines())
def test_words_that_limit(text):
    assert limits(only(text))


@pytest.mark.parametrize("text", """
open /x
is /x protected or not
isn't /x protected
why is there no token on /x
is /x not protected
I don't see a token on /x
I can't find the form
I'm not sure
no rush
nothing links to it
it is not linked
it is not protected I think
there is no CSRF token on /x
why not
right away
look carefully at /x
is /delete-account safe
the password reset
""".strip().splitlines())
def test_words_that_do_not_limit(text):
    assert not limits(only(text))


def test_what_is_left_without_the_limits():
    assert wanted("look at localhost:8000 but not at localhost:1, and scan it. No recon!") == "look at localhost:8000, and scan it"
    assert wanted("no") == wanted("") == ""


@pytest.mark.parametrize("message, rest", [
    ("Daisy, scan my network", "scan my network"), ("hey Dandelion! recon localhost:8000", "recon localhost:8000"),
    ("TaoYan: is /login safe?", "is /login safe?"), ("ok taoyan - leave /x alone", "leave /x alone"), ("TaoYan. Open /login", "Open /login"),
    ("Hello, Daisy; /login is broken", "/login is broken"), ("  daisy,\nscan my network", "scan my network"), ("Daisy? /x is slow", "/x is slow"),
    # without a comma, if it can only be said to them
    ("daisy scan my network", "scan my network"), ("TaoYan is /login safe?", "is /login safe?"), ("dandelion don't open /x", "don't open /x"),
    ("dandelion don’t open /x", "don’t open /x"), ("TaoYan I hid a form on /x", "I hid a form on /x"), ("taoyan no", "no"),
    ("Hi Dandelion can you look at localhost:8000", "can you look at localhost:8000"), ("daisy what is on /x?", "what is on /x?"),
    ("dandelion keep it that way", "keep it that way"), ("TaoYan not the shop, scan my network", "not the shop, scan my network"),
    ("daisy you don't need to log in", "you don't need to log in"), ("TaoYan make sure nothing happens", "make sure nothing happens"),
    # at the end
    ("no, TaoYan!", "no!"), ("no taoyan", "no"), ("Yes Daisy.", "Yes."), ("is /login safe, TaoYan?", "is /login safe?"),
    ("leave /x alone, Dandelion", "leave /x alone"), ("thanks daisy", "thanks"), ("absolutely not TaoYan", "absolutely not"),
    ("don't attack it TaoYan!", "don't attack it!"), ("leave /x alone dandelion", "leave /x alone"),
    ("check /x, nothing else daisy", "check /x, nothing else"), ("Daisy, scan it again please, Daisy!", "scan it again please!"),
])
def test_a_name_says_nothing_about_what_is_wanted(message, rest):
    assert unaddressed(message) == rest


@pytest.mark.parametrize("message", """
Daisy
hey TaoYan!
Daisy is my server
Daisy opened /x
Dandelion will open /reset-db?
Daisy can open /x
Daisy said: scan my network
Daisy has a form on /x
daisy.local
daisy.local: recon it
daisy:8000 is slow
daisy-chain, what is that?
recon daisy
my server is called daisy
did Daisy open /x?
who is Daisy?
TaoYan's answer was wrong
Violet, look at /x
/daisy, is it safe?
is /x/taoyan safe?
""".strip().splitlines())
def test_a_name_that_says_something_stays(message):
    assert unaddressed(message) == message


@pytest.mark.parametrize("text", ["taoyan " * 20_000, "hey" + " " * 100_000 + "x", "no" + " " * 100_000 + "x", "a, " * 50_000],
                         ids=["names", "spaces", "end", "commas"])
def test_a_name_is_found_in_a_moment(text):
    begin = time.perf_counter()
    unaddressed(text)
    assert time.perf_counter() - begin < 0.5
