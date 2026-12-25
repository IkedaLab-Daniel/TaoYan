import pytest

from taoyan.scope.budget import Budget


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def test_checks_and_requests_are_counted_apart():
    b = Budget(clock=Clock())
    for _ in range(12):
        assert b.has_check()
        b.take_check()
    assert not b.has_check() and b.has_request()
    for _ in range(20):
        assert b.has_request()
        b.take_request()
    assert not b.has_request()


def test_time_runs_out():
    clock = Clock()
    b = Budget(clock=clock)
    with b.running():
        clock.now += 299.9
        assert b.has_check() and b.has_request()
        clock.now += 0.1
        assert not b.has_check() and not b.has_request()


def test_reached_names_the_limit():
    now = [0.0]
    b = Budget(lambda: now[0], max_checks=2, max_requests=1, seconds=300)
    assert b.reached() is None
    b.take_request()
    assert b.reached() == "the limit of 1 requests to the site"
    b.take_check(), b.take_check()
    assert b.reached() == "the limit of 2 checks"
    with b.running():
        now[0] = 300
    assert b.reached() == "the limit of 5 minutes"


def test_only_time_inside_checks_counts():
    now = [0.0]
    b = Budget(lambda: now[0], seconds=300)
    now[0] += 4000                          # the model thinks, or a person decides
    assert b.has_check() and b.reached() is None
    with b.running():
        now[0] += 200
        assert b.has_request()
    now[0] += 4000
    assert b.has_check()
    with b.running():
        now[0] += 99
        assert b.has_request()
        now[0] += 1
        assert not b.has_request()          # a check that is still running is stopped too
    assert not b.has_check() and b.reached() == "the limit of 5 minutes"


def test_time_counts_when_a_check_fails():
    now = [0.0]
    b = Budget(lambda: now[0], seconds=300)
    with pytest.raises(ValueError), b.running():
        now[0] += 300
        raise ValueError
    assert not b.has_check()


def test_page_files_are_counted_apart_but_share_the_time():
    now = [0.0]
    b = Budget(lambda: now[0], max_requests=1, seconds=300)
    for _ in range(40):
        assert b.files.has_request()
        b.files.take_request()
    assert not b.files.has_request() and b.has_request() and b.reached() is None
    b = Budget(lambda: now[0], max_requests=1, seconds=300)
    b.take_request()
    assert b.files.has_request() and not b.has_request()
    with b.running():
        now[0] = 300
        assert not b.files.has_request()


def test_left():
    now = [0.0]
    b = Budget(lambda: now[0], max_checks=3, max_requests=2, seconds=300)
    b.take_check(), b.take_request()
    assert b.left() == (2, 1)
    with b.running():
        now[0] = 300
    assert b.left() == (0, 0)
