import time

import pytest

from taoyan.scope.left_alone import LeftAlone

AT = "http://localhost:8000"


def covers(paths, address, but=()):
    return LeftAlone(tuple(paths.split()), tuple(but)).covers(address if "://" in address else AT + address)


@pytest.mark.parametrize("address", """
    /reset-db
    /reset-db/
    //reset-db
    /./reset-db
    /x/../reset-db
    /x/%2e%2e/reset-db
    /Reset-DB
    /reset%2Ddb
    /reset%252Ddb
    /%72eset-db
    /x%2Freset-db
    /x%5Creset-db
    /reset-db?now=1
    /reset-db#top
    /reset-db;jsessionid=1
    /reset-db;v=1/now
    /reset-db.php
    /reset-db%20
    /reset-db/confirm
    /reset-db/confirm/1
    /shop/reset-db
    /shop/v2/reset-db/now
    https://www.example.com/reset-db
    http://localhost:8000//www.example.com/reset-db
""".split())
def test_every_spelling_of_a_page_belongs_to_it(address):
    assert covers("/reset-db", address)


@pytest.mark.parametrize("address", """
    / /reset /reset-dbx /reset-db-help /reset-db_2 /xreset-db /x-reset-db /db /login /?page=/reset-db /login#/reset-db
    /login?next=/reset-db http://reset-db/ http://reset-db:8000/login
""".split())
def test_other_pages_do_not(address):
    assert not covers("/reset-db", address)


@pytest.mark.parametrize("address", ["/reset", "/shop/reset"])
def test_the_page_can_be_written_in_any_spelling_too(address):
    for written in ("/Reset", "/reset/", "//reset", "/x/../reset", "/r%65set", "/reset?x=1"):
        assert covers(written, address)


def test_a_part_of_a_longer_path():
    assert covers("/admin/users", "/admin/users/1") and covers("/admin/users", "/shop/admin/users")
    assert not covers("/admin/users", "/admin") and not covers("/admin/users", "/admin/x/users")


@pytest.mark.parametrize("pattern, inside, outside", [
    ("/users/*/delete", "/users/5/delete /shop/users/x/delete/now", "/users/5 /users/delete /users/5/6/delete"),
    ("/admin/*", "/admin /admin/x /admin/x/y", "/administrator"),
    ("/admin/**", "/admin /admin/x", "/administrator"),
    ("/reset*", "/reset /reset-db /resetall/x /shop/reset2", "/x-reset"),
    ("/*.cgi", "/run.cgi /cgi-bin/run.cgi", "/run.php"),
    ("/a*b*c", "/abc /a1b2c /aXbXbXc", "/ab /a/b/c"),
])
def test_a_star_stands_for_anything_but_a_slash(pattern, inside, outside):
    assert all(covers(pattern, address) for address in inside.split())
    assert not any(covers(pattern, address) for address in outside.split())


def test_what_only_looks_like_a_pattern():
    assert covers("/a.b", "/a.b") and not covers("/a.b", "/aXb") and covers("/a(b)[c]+", "/a(b)[c]+") and covers("/x$y", "/x$y")


def test_pages_that_the_owner_asked_for_in_an_area_that_is_left_alone():
    asked = ["/admin/login"]
    assert not covers("/admin", "/admin/login", asked) and not covers("/admin", "/Admin/login/?next=x", asked)
    for address in ("/admin", "/admin/", "/admin/users", "/admin/login/reset", "/shop/admin/login"):
        assert covers("/admin", address, asked)


def test_nothing_is_left_alone_without_a_name():
    assert not LeftAlone().covers(AT + "/") and not LeftAlone().covers(AT + "/x")
    for nothing in ("", "/", "//", "/.", "/*", "/**", "/*/*"):
        assert not LeftAlone((nothing,)).covers(AT + "/") and not LeftAlone((nothing,)).covers(AT + "/x")


def test_the_home_page_is_never_left_alone():
    assert not covers("/a /b* /*x", "/") and not covers("/a /b* /*x", "http://localhost:8000")


def test_long_addresses_are_compared_in_a_moment():
    began = time.perf_counter()
    for pattern in ("/" + "*a" * 100, "/" + "a*" * 100 + "b", "/*a" * 60, "/" + "a" * 200):
        for address in ("/" + "a" * 60_000, "/a" * 30_000, "/" + "%2561" * 12_000, "/../a" * 12_000):
            covers(pattern, address)
    assert time.perf_counter() - began < 2
