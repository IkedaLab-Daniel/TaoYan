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
