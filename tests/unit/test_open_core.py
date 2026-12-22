import pytest

from conftest import read_audit
from fakes import NOW, PUBLIC
from taoyan.scope.gate import ResolveError
from taoyan.scope.models import Reason
from taoyan.state import EngineLocked
from taoyan.tools.run import NoDataError, open_core


@pytest.fixture
def opened(tmp_path, clock, resolver):
    def open_(**kw):
        return open_core(tmp_path, clock=clock, resolver=resolver, **kw)
    return open_


def test_missing_data_folder_is_not_created(opened, tmp_path):
    with pytest.raises(NoDataError):
        with opened():
            pass
    assert list(tmp_path.iterdir()) == []


def test_create_then_reopen(opened):
    with opened(create=True) as core:
        core.add_target("a.example.com", "mine", NOW.date())
    with opened() as core:
        assert core.registry.find("a.example.com").statement == "mine"


def test_only_one_at_a_time(opened):
    with opened(create=True):
        with pytest.raises(EngineLocked):
            with opened():
                pass
    with opened():
        pass


def test_adding_and_removing_is_audited(opened, tmp_path):
    with opened(create=True) as core:
        core.add_target("a.example.com", "I own it", NOW.date())
        core.remove_target("a.example.com")
    added, removed = read_audit(tmp_path)
    assert (added["event"], added["hostname"], added["statement"]) == ("target_added", "a.example.com", "I own it")
    assert added["valid_until"].startswith("2026-12-24")
    assert (removed["event"], removed["hostname"]) == ("target_removed", "a.example.com")


def test_target_is_not_added_if_it_cannot_be_audited(opened, monkeypatch):
    with opened(create=True) as core:
        monkeypatch.setattr(core.audit, "append", lambda *a, **k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            core.add_target("a.example.com", "mine", NOW.date())
        assert core.registry.all() == []


def test_check_scope_and_addresses(opened):
    with opened(create=True) as core:
        assert core.check_scope("a.example.com").reason is Reason.not_registered
        core.add_target("a.example.com", "mine", NOW.date())
        assert core.check_scope("a.example.com").allowed
        assert core.addresses("a.example.com") == [PUBLIC]
        with pytest.raises(ResolveError):
            core.addresses("nope.example.com")
