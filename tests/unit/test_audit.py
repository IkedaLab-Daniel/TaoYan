import hashlib
import errno
import json
import os
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from taoyan.audit.log import GENESIS, AuditError, AuditLog, verify


def clock():
    return datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


def make(tmp_path, n=3):
    p = tmp_path / "audit.jsonl"
    log = AuditLog(p, clock)
    for i in range(n):
        log.append("allow", f"r{i}", target="a", n=i)
    return p


def lines(p):
    return p.read_text().splitlines()


def rewrite(p, ls):
    p.write_text("".join(x + "\n" for x in ls))


def edit_field(p):
    ls = lines(p)
    d = json.loads(ls[1])
    d["target"] = "evil"
    ls[1] = json.dumps(d, sort_keys=True, separators=(",", ":"))
    rewrite(p, ls)


def delete_first_line(p):
    rewrite(p, lines(p)[1:])


def delete_middle_line(p):
    ls = lines(p)
    del ls[1]
    rewrite(p, ls)


def swap_lines(p):
    ls = lines(p)
    ls[0], ls[1] = ls[1], ls[0]
    rewrite(p, ls)


def torn_last_line(p):
    p.write_text(p.read_text()[:-20])


def missing_final_newline(p):
    p.write_text(p.read_text()[:-1])


def invalid_json(p):
    ls = lines(p)
    ls[1] = "{not json"
    rewrite(p, ls)


def blank_line(p):
    ls = lines(p)
    ls.insert(1, "")
    rewrite(p, ls)


def non_object(p):
    ls = lines(p)
    ls[1] = "[1]"
    rewrite(p, ls)


def duplicate_key(p):
    ls = lines(p)
    ls[1] = ls[1][:-1] + ',"event":"x"}'
    rewrite(p, ls)


def reencoded_noncanonical(p):
    ls = lines(p)
    ls[1] = json.dumps(json.loads(ls[1]), indent=1).replace("\n", "")
    rewrite(p, ls)


def nul_bytes(p):
    p.write_bytes(p.read_bytes() + b"\x00\x00")


TAMPERS = [edit_field, delete_first_line, delete_middle_line, swap_lines, torn_last_line,
           missing_final_newline, invalid_json, blank_line, non_object, duplicate_key,
           reencoded_noncanonical, nul_bytes]


def test_chain_verifies_and_resumes(tmp_path):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p, clock)
    log.append("allow", "r1", target="a")
    log.append("start", "r1")
    AuditLog(p, clock).append("finish", "r1")
    assert len(p.read_text().splitlines()) == 3 and len(verify(p)) == 64


def test_record_shape_and_hash(tmp_path):
    p = tmp_path / "a.jsonl"
    AuditLog(p, clock).append("allow", "r1", target="a", ports=[80, 443], ok=True, x=None)
    rec = json.loads(lines(p)[0])
    assert rec["time"] == "2026-11-25T12:00:00+00:00"
    assert rec["event"] == "allow" and rec["run_id"] == "r1"
    assert rec["prev"] == GENESIS and rec["ports"] == [80, 443]
    body = {k: v for k, v in rec.items() if k != "hash"}
    canon = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    assert rec["hash"] == hashlib.sha256(canon.encode()).hexdigest()
    assert verify(p) == rec["hash"]


def test_missing_and_empty_are_valid_new_logs(tmp_path):
    p = tmp_path / "a.jsonl"
    assert verify(p) == GENESIS
    p.write_text("")
    os.chmod(p, 0o600)
    assert verify(p) == GENESIS
    AuditLog(p, clock).append("allow", "r")
    assert json.loads(lines(p)[0])["prev"] == GENESIS


def test_file_mode_is_0600(tmp_path):
    p = make(tmp_path, 1)
    assert (p.stat().st_mode & 0o777) == 0o600


@pytest.mark.parametrize("tamper", TAMPERS)
def test_tampering_blocks_startup(tmp_path, tamper):
    p = make(tmp_path)
    tamper(p)
    with pytest.raises(AuditError):
        AuditLog(p, clock)
    with pytest.raises(AuditError):
        verify(p)


def test_tampered_file_is_not_modified_by_failed_open(tmp_path):
    p = make(tmp_path)
    torn_last_line(p)
    before = p.read_bytes()
    with pytest.raises(AuditError):
        AuditLog(p, clock)
    assert p.read_bytes() == before


def test_write_failure_raises_and_poisons(tmp_path, monkeypatch):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p, clock)
    log.append("allow", "r1")

    def boom(fd):
        raise OSError("disk")

    monkeypatch.setattr(os, "fsync", boom)
    with pytest.raises(AuditError):
        log.append("allow", "r2")
    monkeypatch.undo()
    with pytest.raises(AuditError):
        log.append("allow", "r3")


def test_clock_failure_poisons(tmp_path):
    calls = {"n": 0}

    def bad():
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("clock")
        return clock()

    log = AuditLog(tmp_path / "a.jsonl", bad)
    log.append("allow", "r1")
    with pytest.raises(AuditError):
        log.append("allow", "r2")
    with pytest.raises(AuditError):
        log.append("allow", "r3")


def test_short_writes_are_completed(tmp_path, monkeypatch):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p, clock)
    real = os.write

    def short(fd, data):
        return real(fd, bytes(data)[:7])

    monkeypatch.setattr(os, "write", short)
    log.append("allow", "r1", target="a")
    log.append("allow", "r2")
    monkeypatch.undo()
    assert len(lines(p)) == 2 and len(verify(p)) == 64


def test_zero_write_poisons(tmp_path, monkeypatch):
    log = AuditLog(tmp_path / "a.jsonl", clock)
    monkeypatch.setattr(os, "write", lambda fd, data: 0)
    with pytest.raises(AuditError):
        log.append("allow", "r1")
    monkeypatch.undo()
    with pytest.raises(AuditError):
        log.append("allow", "r2")


def test_concurrent_appends_keep_the_chain(tmp_path):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p, clock)
    errs = []

    def work(t):
        try:
            for i in range(50):
                log.append("check", f"t{t}", i=i)
        except Exception as e:  # pragma: no cover
            errs.append(e)

    ts = [threading.Thread(target=work, args=(t,)) for t in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs
    assert len(lines(p)) == 400 and len(verify(p)) == 64


def test_symlinked_log_refused(tmp_path):
    real = tmp_path / "real.jsonl"
    real.write_text("")
    link = tmp_path / "link.jsonl"
    link.symlink_to(real)
    with pytest.raises(AuditError):
        AuditLog(link, clock)
    with pytest.raises(AuditError):
        verify(link)


def test_non_regular_file_refused(tmp_path):
    d = tmp_path / "dir.jsonl"
    d.mkdir()
    with pytest.raises(AuditError):
        AuditLog(d, clock)


def test_open_permissions_refused(tmp_path):
    p = make(tmp_path, 1)
    os.chmod(p, 0o644)
    with pytest.raises(AuditError):
        AuditLog(p, clock)


def test_newlines_cannot_forge_records(tmp_path):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p, clock)
    forged = 'x\n{"event":"allow","hash":"0","prev":"0","run_id":"z","time":"t"}'
    log.append("allow", "r1", note=forged, nested=[forged], d={"k\n": "v "})
    assert len(lines(p)) == 1
    verify(p)
    AuditLog(p, clock).append("finish", "r1")
    assert len(lines(p)) == 2


@pytest.mark.parametrize("key", ["time", "event", "run_id", "prev", "hash"])
def test_reserved_field_names_rejected_without_poison(tmp_path, key):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p, clock)
    with pytest.raises(AuditError):
        log.append("allow", "r1", **{key: "x"})
    assert p.read_text() == ""
    log.append("allow", "r1")  # not poisoned
    assert len(lines(p)) == 1


class Weird:
    pass


@pytest.mark.parametrize("bad", [1.5, float("nan"), float("inf"), Weird(), {1, 2}, b"x",
                                 {1: "a"}, [Weird()], {"a": 1.5}, datetime(2026, 1, 1), pytest.param(10**5000, id="bigint"),
                                 pytest.param([10**5000], id="bigint-list"),
                                 pytest.param({"k": -(10**5000)}, id="bigint-dict")])
def test_non_json_safe_values_rejected_without_poison(tmp_path, bad):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p, clock)
    with pytest.raises(AuditError):
        log.append("allow", "r1", v=bad)
    assert p.read_text() == ""
    log.append("allow", "r1")
    assert len(lines(p)) == 1


def test_event_and_run_id_must_be_strings(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl", clock)
    with pytest.raises(AuditError):
        log.append(5, "r")
    with pytest.raises(AuditError):
        log.append("e", None)
    log.append("e", "r")


def test_strings_are_capped_including_nested(tmp_path):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p, clock)
    log.append("allow", "r1", ok="x" * 4096, nested=["y" * 4096], d={"k": "z" * 4096})
    for kw in ({"s": "x" * 4097}, {"s": ["x" * 4097]}, {"s": {"k": "x" * 4097}},
               {"s": {"x" * 4097: 1}}, {"s": [[["x" * 4097]]]}):
        with pytest.raises(AuditError):
            log.append("allow", "r1", **kw)
    with pytest.raises(AuditError):
        log.append("e" * 4097, "r")
    with pytest.raises(AuditError):
        log.append("e", "r" * 4097)
    log.append("allow", "r2")  # still healthy
    assert len(lines(p)) == 2


def test_excessive_nesting_rejected(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl", clock)
    deep: list = []
    for _ in range(5000):
        deep = [deep]
    with pytest.raises(AuditError):
        log.append("allow", "r1", v=deep)


def test_tuples_become_lists_and_bools_survive(tmp_path):
    p = tmp_path / "a.jsonl"
    AuditLog(p, clock).append("allow", "r", t=(1, 2), b=True)
    rec = json.loads(lines(p)[0])
    assert rec["t"] == [1, 2] and rec["b"] is True


def test_appended_to_externally_poisons(tmp_path):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p, clock)
    log.append("allow", "r1")
    with open(p, "ab") as f:
        f.write(b"junk\n")
    with pytest.raises(AuditError):
        log.append("allow", "r2")
    with pytest.raises(AuditError):
        log.append("allow", "r3")


def test_truncated_externally_poisons(tmp_path):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p, clock)
    log.append("allow", "r1")
    log.append("allow", "r2")
    with open(p, "r+b") as f:
        f.truncate(10)
    with pytest.raises(AuditError):
        log.append("allow", "r3")


def test_replaced_file_poisons(tmp_path):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p, clock)
    log.append("allow", "r1")
    old = p.read_bytes()
    p.rename(tmp_path / "moved.jsonl")
    p.write_bytes(old)
    os.chmod(p, 0o600)  # same size, different inode
    with pytest.raises(AuditError):
        log.append("allow", "r2")
    with pytest.raises(AuditError):
        log.append("allow", "r3")


def test_deleted_file_poisons(tmp_path):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p, clock)
    log.append("allow", "r1")
    p.unlink()
    with pytest.raises(AuditError):
        log.append("allow", "r2")
    assert not p.exists()


def test_swapped_for_symlink_poisons(tmp_path):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p, clock)
    log.append("allow", "r1")
    p.rename(tmp_path / "moved.jsonl")
    p.symlink_to(tmp_path / "moved.jsonl")
    with pytest.raises(AuditError):
        log.append("allow", "r2")


def test_new_log_syncs_parent_directory(tmp_path, monkeypatch):
    import stat as st
    synced = []
    real = os.fsync

    def spy(fd):
        if st.S_ISDIR(os.fstat(fd).st_mode):
            synced.append(os.fstat(fd).st_ino)
        real(fd)

    monkeypatch.setattr(os, "fsync", spy)
    AuditLog(tmp_path / "a.jsonl", clock)
    assert tmp_path.stat().st_ino in synced


def test_dir_sync_failure_at_open_raises(tmp_path, monkeypatch):
    import stat as st
    real = os.fsync

    def boom(fd):
        if st.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError("dir sync")
        real(fd)

    monkeypatch.setattr(os, "fsync", boom)
    with pytest.raises(AuditError):
        AuditLog(tmp_path / "a.jsonl", clock)


def test_full_fsync_is_used_and_its_failure_poisons(tmp_path, monkeypatch):
    import fcntl
    if not hasattr(fcntl, "F_FULLFSYNC"):
        pytest.skip("no F_FULLFSYNC on this platform")
    log = AuditLog(tmp_path / "a.jsonl", clock)
    calls = []
    real = fcntl.fcntl

    def spy(fd, cmd, *a):
        if cmd == fcntl.F_FULLFSYNC:
            calls.append(fd)
        return real(fd, cmd, *a)

    monkeypatch.setattr(fcntl, "fcntl", spy)
    log.append("allow", "r1")
    assert calls

    def boom(fd, cmd, *a):
        if cmd == fcntl.F_FULLFSYNC:
            raise OSError(5, "io")
        return real(fd, cmd, *a)

    monkeypatch.setattr(fcntl, "fcntl", boom)
    with pytest.raises(AuditError):
        log.append("allow", "r2")
    monkeypatch.undo()
    with pytest.raises(AuditError):
        log.append("allow", "r3")


def test_fstat_oserror_becomes_audit_error(tmp_path, monkeypatch):
    p = make(tmp_path, 1)

    def boom(fd):
        raise OSError(5, "io")

    with monkeypatch.context() as m:
        m.setattr(os, "fstat", boom)
        with pytest.raises(AuditError):
            verify(p)
        with pytest.raises(AuditError):
            AuditLog(p, clock)


def test_pread_oserror_becomes_audit_error(tmp_path, monkeypatch):
    p = make(tmp_path, 1)

    def boom(*a):
        raise OSError(5, "io")

    monkeypatch.setattr(os, "pread", boom)
    with pytest.raises(AuditError):
        verify(p)


def test_closed_log_takes_no_records(tmp_path):
    p = make(tmp_path, 1)
    log = AuditLog(p, clock)
    log.close()
    log.close()
    with pytest.raises(AuditError):
        log.append("allow", "r9")
    assert len(lines(p)) == 1


def test_a_record_cut_short_by_a_full_disk_is_taken_back(tmp_path, monkeypatch):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p, clock)
    log.append("allow", "r1")
    before, write, sizes = p.read_bytes(), os.write, []

    def disk_fills_up(fd, data):
        sizes.append(len(data))
        if len(sizes) > 1:
            raise OSError(errno.ENOSPC, "No space left on device")
        return write(fd, bytes(data)[:60])
    monkeypatch.setattr(os, "write", disk_fills_up)
    with pytest.raises(AuditError):
        log.append("allow", "r2")
    monkeypatch.undo()
    assert p.read_bytes() == before
    with pytest.raises(AuditError):         # still closed for this run
        log.append("allow", "r3")
    log.close()
    again = AuditLog(p, clock)
    again.append("allow", "r4")
    again.close()
    verify(p)
