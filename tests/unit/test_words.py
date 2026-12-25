"""How the owner's sentences are read, and which words say what is not wanted."""
import pytest

from taoyan.agents.taoyan.words import is_question, limits, sentences, wanted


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
