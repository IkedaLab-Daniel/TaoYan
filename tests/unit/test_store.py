import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from taoyan.store.db import CandidateRow, Store, StoreError

T0 = datetime(2026, 12, 23, 9, 0, tzinfo=timezone(timedelta(hours=8)))
T1 = T0 + timedelta(days=30)


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "t.db")
    yield s
    s.close()


def add(store, hostname="a.example.com"):
    return store.add_target(hostname, "I own it", T0, T1, T0)


def run(store, run_id="r1", hostname="a.example.com"):
    target = store.current_target(hostname) or add(store, hostname)
    store.create_run(run_id, target.id, hostname, "none", T0)


def test_target_round_trip(store):
    t = add(store)
    assert store.current_target("a.example.com") == t
    assert (t.statement, t.valid_from, t.valid_until, t.created_at, t.revoked_at) == ("I own it", T0, T1, T0, None)


def test_revoked_target_is_kept_but_not_current(store):
    t = add(store)
    store.revoke_target(t.id, T1)
    assert store.current_target("a.example.com") is None
    assert [x.revoked_at for x in store.targets()] == [T1]


def test_newest_entry_is_current(store):
    add(store)
    second = add(store)
    assert store.current_target("a.example.com") == second


def test_result_numbers_are_per_run(store):
    run(store, "r1")
    run(store, "r2")
    numbers = [store.add_result(r, "dns_lookup", {}, "ok", "", None, T0) for r in ("r1", "r1", "r2", "r2")]
    assert numbers == [1, 2, 1, 2]


def test_result_round_trip(store):
    run(store)
    store.add_result("r1", "url_recon", {"path": "/a"}, "ok", "done", '{"x":1}', T0)
    [r] = store.results("r1")
    assert (r.number, r.check, r.params, r.status, r.detail, r.data_json, r.created_at) == (
        1, "url_recon", {"path": "/a"}, "ok", "done", '{"x":1}', T0)


def test_interrupt_open_runs(store):
    run(store, "done")
    store.close_run("done", "completed", None, None, T1)
    run(store, "open")
    assert store.interrupt_open_runs(T1) == 1
    assert (store.run("open").status, store.run("open").finished_at) == ("interrupted", T1)
    assert store.run("done").status == "completed"


def test_runs_newest_first_and_by_host(store):
    run(store, "r1")
    run(store, "r2", "b.example.com")
    run(store, "r3")
    assert [r.id for r in store.runs()] == ["r3", "r2", "r1"]
    assert [r.id for r in store.runs("a.example.com")] == ["r3", "r1"]
    assert store.run("nope") is None


def test_candidates_are_unique(store):
    run(store)
    store.add_candidates("r1", "crt.sh", ["x.a.example.com", "x.a.example.com"])
    store.add_candidates("r1", "crt.sh", ["x.a.example.com"])
    store.add_candidates("r1", "certificate", ["x.a.example.com"])
    assert store.candidates("r1") == [CandidateRow("x.a.example.com", "certificate"),
                                      CandidateRow("x.a.example.com", "crt.sh")]


def test_data_survives_reopening(tmp_path):
    s = Store(tmp_path / "t.db")
    t = add(s)
    s.close()
    again = Store(tmp_path / "t.db")
    assert again.targets() == [t]
    again.close()


def test_file_is_private(store, tmp_path):
    assert (tmp_path / "t.db").stat().st_mode & 0o777 == 0o600


def test_newer_schema_is_refused(tmp_path):
    db = sqlite3.connect(tmp_path / "t.db")
    db.execute("PRAGMA user_version = 99")
    db.close()
    with pytest.raises(StoreError, match="newer"):
        Store(tmp_path / "t.db")


def test_not_a_database_is_refused(tmp_path):
    (tmp_path / "t.db").write_text("hello " * 400)
    with pytest.raises(StoreError):
        Store(tmp_path / "t.db")


def test_unknown_run_is_refused(store):
    with pytest.raises(StoreError):
        store.add_result("nope", "dns_lookup", {}, "ok", "", None, T0)


def test_a_database_of_version_1_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    store = Store(path)
    t = add(store)
    store.close()
    db = sqlite3.connect(path)
    db.executescript("ALTER TABLE targets DROP COLUMN router; PRAGMA user_version = 1;")
    db.close()
    for _ in range(2):
        store = Store(path)
        assert store.current_target("a.example.com") == t and t.router is None
        store.close()
    db = sqlite3.connect(path)
    assert db.execute("PRAGMA user_version").fetchone() == (2,)
    db.close()


def test_the_router_of_a_network_is_kept(store):
    t = store.add_target("10.9.8.0/24", "", T0, T1, T0, router="aa:00:00:00:00:01")
    assert store.current_target("10.9.8.0/24") == t and t.router == "aa:00:00:00:00:01"


def test_runs_of_a_machine_under_the_entry_of_its_network(store):
    net = store.add_target("10.9.8.0/24", "", T0, T1, T0)
    for run_id, name in (("r1", "10.9.8.20:8000"), ("r2", "10.9.8.2:8000"), ("r3", "10.9.8.20"), ("r4", "10.9.8.0/24")):
        store.create_run(run_id, net.id, name, "none", T0)
    assert [r.id for r in store.runs("10.9.8.20", "10.9.8.20")] == ["r3", "r1"]
    assert [r.id for r in store.runs("10.9.8.20:8000")] == ["r1"]
    assert len(store.runs("10.9.8.0/24", "10.9.8.0/24")) == 4
