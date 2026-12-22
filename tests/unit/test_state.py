import os
import subprocess
import sys
from pathlib import Path

import pytest

from taoyan.state import EngineLocked, StateDir, StateDirError

SRC = str(Path(__file__).resolve().parents[2] / "src")


def test_paths(tmp_path):
    s = StateDir(tmp_path)
    assert s.var == tmp_path / "var"
    assert s.audit_path == tmp_path / "var" / "audit.jsonl"
    assert s.db_path == tmp_path / "var" / "taoyan.db"
    assert s.stop_path == tmp_path / "var" / "STOP"
    assert s.lock_path == tmp_path / "var" / "engine.lock"


def test_prepare_makes_private_dir(tmp_path):
    s = StateDir(tmp_path)
    s.prepare()
    s.prepare()  # idempotent
    assert s.var.is_dir() and (s.var.stat().st_mode & 0o777) == 0o700


@pytest.mark.parametrize("mode", [0o750, 0o705, 0o770, 0o777])
def test_prepare_refuses_open_var(tmp_path, mode):
    s = StateDir(tmp_path)
    s.prepare()
    os.chmod(s.var, mode)
    with pytest.raises(StateDirError, match="accessible"):
        s.prepare()


def test_prepare_refuses_symlinked_var(tmp_path):
    real = tmp_path / "elsewhere"
    real.mkdir(mode=0o700)
    (tmp_path / "var").symlink_to(real)
    with pytest.raises(StateDirError, match="symlink"):
        StateDir(tmp_path).prepare()


def test_prepare_refuses_foreign_owner(tmp_path, monkeypatch):
    s = StateDir(tmp_path)
    s.prepare()
    monkeypatch.setattr(os, "geteuid", lambda: os.stat(s.var).st_uid + 1)
    with pytest.raises(StateDirError, match="owned"):
        s.prepare()


def test_prepare_refuses_file_in_place_of_dir(tmp_path):
    (tmp_path / "var").write_text("x")
    with pytest.raises(StateDirError, match="not a directory"):
        StateDir(tmp_path).prepare()


def test_stop_not_requested_by_default(tmp_path):
    s = StateDir(tmp_path)
    s.prepare()
    assert s.stop_requested() is False


def test_stop_detected_as_file(tmp_path):
    s = StateDir(tmp_path)
    s.prepare()
    s.stop_path.write_text("")
    assert s.stop_requested() is True


def test_stop_detected_even_as_dangling_symlink(tmp_path):
    s = StateDir(tmp_path)
    s.prepare()
    s.stop_path.symlink_to(tmp_path / "nowhere")
    assert s.stop_requested() is True


def test_stop_check_error_raises_not_false(tmp_path, monkeypatch):
    s = StateDir(tmp_path)
    s.prepare()

    def boom(path, *a, **k):
        raise PermissionError("denied")

    monkeypatch.setattr(os, "lstat", boom)
    with pytest.raises(PermissionError):
        s.stop_requested()


def test_stop_check_not_a_directory_raises(tmp_path):
    (tmp_path / "var").write_text("x")  # var is a file: ENOTDIR, not "not found"
    with pytest.raises(OSError):
        StateDir(tmp_path).stop_requested()


CHILD = """
import sys
sys.path.insert(0, {src!r})
from pathlib import Path
from taoyan.state import EngineLocked, StateDir, StateDirError
s = StateDir(Path({root!r}))
try:
    s.acquire_lock()
except EngineLocked:
    sys.exit(3)
sys.exit(0)
"""


def run_child(root):
    return subprocess.run([sys.executable, "-I", "-c", CHILD.format(src=SRC, root=str(root))],
                          capture_output=True, timeout=30).returncode


def test_second_lock_holder_is_refused(tmp_path):
    s = StateDir(tmp_path)
    s.prepare()
    s.acquire_lock()
    assert run_child(tmp_path) == 3
    s.release_lock()


def test_lock_released_when_holder_dies(tmp_path):
    s = StateDir(tmp_path)
    s.prepare()
    assert run_child(tmp_path) == 0   # child takes and drops it by exiting
    s.acquire_lock()
    assert run_child(tmp_path) == 3
    s.release_lock()


def test_reacquire_same_object_is_noop(tmp_path):
    s = StateDir(tmp_path)
    s.prepare()
    s.acquire_lock()
    s.acquire_lock()
    assert run_child(tmp_path) == 3  # still held
    s.release_lock()


def test_other_object_same_root_is_refused(tmp_path):
    a, b = StateDir(tmp_path), StateDir(tmp_path)
    a.prepare()
    a.acquire_lock()
    with pytest.raises(EngineLocked):
        b.acquire_lock()
    a.release_lock()


def test_lock_symlink_refused(tmp_path):
    s = StateDir(tmp_path)
    s.prepare()
    s.lock_path.symlink_to(tmp_path / "target")
    with pytest.raises(OSError):
        s.acquire_lock()


def test_prepare_refuses_missing_root(tmp_path):
    with pytest.raises(StateDirError, match="does not exist"):
        StateDir(tmp_path / "nope").prepare()
    assert not (tmp_path / "nope").exists()


def test_prepare_syncs_root_and_var(tmp_path, monkeypatch):
    import stat as st
    synced = []
    real = os.fsync

    def spy(fd):
        if st.S_ISDIR(os.fstat(fd).st_mode):
            synced.append(os.fstat(fd).st_ino)
        real(fd)

    monkeypatch.setattr(os, "fsync", spy)
    StateDir(tmp_path).prepare()
    assert {tmp_path.stat().st_ino, (tmp_path / "var").stat().st_ino} <= set(synced)


def test_prepare_dir_sync_failure_raises(tmp_path, monkeypatch):
    def boom(fd):
        raise OSError("sync")

    monkeypatch.setattr(os, "fsync", boom)
    with pytest.raises(OSError):
        StateDir(tmp_path).prepare()


def test_released_lock_can_be_taken_again(tmp_path):
    a, b = StateDir(tmp_path), StateDir(tmp_path)
    a.prepare()
    a.release_lock()  # nothing held: fine
    a.acquire_lock()
    a.release_lock()
    b.acquire_lock()
    with pytest.raises(EngineLocked):
        a.acquire_lock()
    b.release_lock()
