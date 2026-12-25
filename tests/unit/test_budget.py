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
    now[0] = 300
    assert b.reached() == "the limit of 5 minutes"
