from datetime import date, datetime, timedelta, timezone

import pytest

from taoyan.scope.hostname import HostnameError
from taoyan.scope.registry import Registry, RegistryError
from taoyan.store.db import Store

PH = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 23, 9, 0, tzinfo=PH)
TODAY = NOW.date()
DAY_30 = TODAY + timedelta(days=30)


class Clock:
    now = NOW

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def reg(tmp_path, clock):
    store = Store(tmp_path / "t.db")
    yield Registry(store, clock)
    store.close()


def test_add_and_find(reg):
    added = reg.add("A.example.com", "  I own it ", DAY_30)
    assert reg.find("a.example.com") == added
    assert (added.hostname, added.statement, added.valid_from) == ("a.example.com", "I own it", NOW)


def test_valid_until_is_the_end_of_that_day(reg):
    assert reg.add("a.example.com", "mine", date(2026, 12, 23)).valid_until == datetime(2026, 12, 24, tzinfo=PH)


def test_exact_name_only(reg):
    reg.add("example.com", "mine", DAY_30)
    assert reg.find("www.example.com") is None


@pytest.mark.parametrize("statement", ["", "   ", "x" * 501, "a\x1b[31m", None])
def test_statement_is_required(reg, statement):
    with pytest.raises(RegistryError):
        reg.add("a.example.com", statement, DAY_30)
    assert reg.all() == []


@pytest.mark.parametrize("days, ok", [(-1, False), (0, True), (90, True), (91, False)])
def test_end_date_limits(reg, days, ok):
    until = TODAY + timedelta(days=days)
    if ok:
        reg.add("a.example.com", "mine", until)
    else:
        with pytest.raises(RegistryError):
            reg.add("a.example.com", "mine", until)


def test_invalid_hostname(reg):
    with pytest.raises(HostnameError):
        reg.add("https://a.example.com", "mine", DAY_30)


def test_duplicate_is_refused_until_expired(reg, clock):
    reg.add("a.example.com", "mine", DAY_30)
    with pytest.raises(RegistryError, match="already registered"):
        reg.add("a.example.com", "again", DAY_30)
    clock.now = NOW + timedelta(days=40)
    renewed = reg.add("a.example.com", "renewed", clock.now.date())
    assert reg.find("a.example.com") == renewed


def test_remove(reg):
    reg.add("a.example.com", "mine", DAY_30)
    assert reg.remove("a.example.com").revoked_at == NOW
    assert reg.find("a.example.com") is None and len(reg.all()) == 1
    with pytest.raises(RegistryError, match="not registered"):
        reg.remove("a.example.com")


def test_remove_after_renewal_leaves_nothing_current(reg, clock):
    reg.add("a.example.com", "mine", TODAY)
    clock.now = NOW + timedelta(days=2)
    reg.add("a.example.com", "renewed", clock.now.date())
    reg.remove("a.example.com")
    assert reg.find("a.example.com") is None


# --- machines of the owner's own ---

@pytest.mark.parametrize("raw, name", [("localhost", "localhost"), ("127.0.0.1", "localhost"), ("192.168.64.5", "192.168.64.5")])
def test_add_lab_machine(reg, raw, name):
    added = reg.add_local(raw)
    assert (added.hostname, added.statement, added.valid_from, added.valid_until) == (name, "", NOW, None)
    assert reg.find(name) == added and reg.all() == [added]


def test_lab_machine_is_added_once(reg, clock):
    reg.add_local("localhost")
    clock.now = NOW + timedelta(days=1000)
    with pytest.raises(RegistryError, match="already registered"):
        reg.add_local("::1")
    assert reg.remove("127.0.0.1").hostname == "localhost"
    assert reg.find("localhost") is None
    assert reg.add_local("localhost").active(clock.now)


@pytest.mark.parametrize("raw", ["a.example.com", "8.8.8.8", "169.254.169.254", "localhost:8000", "myvm", ""])
def test_the_short_way_is_only_for_lab_machines(reg, raw):
    with pytest.raises((RegistryError, HostnameError)):
        reg.add_local(raw)
    assert reg.all() == []


@pytest.mark.parametrize("raw", ["localhost", "127.0.0.1", "192.168.64.5"])
def test_the_public_way_is_not_for_lab_machines(reg, raw):
    with pytest.raises(HostnameError):
        reg.add(raw, "mine", DAY_30)


def test_damaged_public_entry_can_be_replaced(reg):
    reg.add("a.example.com", "mine", DAY_30)
    reg._store._write("UPDATE targets SET valid_until = ''", ())
    assert reg.add("a.example.com", "again", DAY_30).active(NOW)
