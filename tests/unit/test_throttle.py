from taoyan.llm.throttle import Throttle


def make(clock, requests=10, tokens=8000):
    return Throttle(requests, tokens, clock.sleep, clock.monotonic)


def test_no_wait_below_the_limits(clock):
    t = make(clock)
    for _ in range(4):
        t.wait_for(2000)
        t.record(2000)
    assert clock.slept == []


def test_waits_for_the_window(clock):
    t = make(clock)
    t.record(8000)
    clock.elapsed = 10
    t.wait_for(100)
    assert clock.elapsed == 60


def test_waits_only_until_enough_is_free(clock):
    t = make(clock)
    t.record(3000)
    clock.elapsed = 20
    t.record(5000)
    t.wait_for(3000)
    assert clock.elapsed == 60


def test_request_limit(clock):
    t = make(clock, requests=2)
    t.record(1)
    t.record(1)
    t.wait_for(1)
    assert clock.elapsed == 60


def test_a_request_above_the_limit_waits_for_an_empty_window_only(clock):
    t = make(clock, tokens=1000)
    t.record(10)
    t.wait_for(5000)
    assert clock.elapsed == 60
