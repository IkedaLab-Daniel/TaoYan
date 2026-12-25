"""Private state directory (var/): database, audit log, STOP file and the engine lock."""
from __future__ import annotations

import errno
import fcntl
import os
import stat
from pathlib import Path


class EngineLocked(Exception):
    """Another engine already holds this project's lock."""


class StateDirError(Exception):
    """var/ is unsafe."""


def sync_fd(fd: int, *, directory: bool = False) -> None:
    """Flush to stable storage. On macOS os.fsync does not reach the platter, so also use
    F_FULLFSYNC where it exists. A directory may not support F_FULLFSYNC; then os.fsync alone
    is accepted for it. Every other failure propagates."""
    os.fsync(fd)
    full = getattr(fcntl, "F_FULLFSYNC", None)
    if full is None:
        return
    try:
        fcntl.fcntl(fd, full)
    except OSError as e:
        if directory and e.errno in (errno.ENOTSUP, errno.EINVAL, errno.ENOTTY):
            return
        raise


def sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        sync_fd(fd, directory=True)
    finally:
        os.close(fd)


class StateDir:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.var = self.root / "var"
        self.audit_path = self.var / "audit.jsonl"
        self.db_path = self.var / "taoyan.db"
        self.stop_path = self.var / "STOP"
        self.lock_path = self.var / "engine.lock"
        self._lock_file = None
        self._shutting_down = False

    def prepare(self) -> None:
        """Create var/ as 0700; refuse symlinks, foreign owners, open modes."""
        try:
            if not stat.S_ISDIR(os.stat(self.root).st_mode):
                raise StateDirError(f"{self.root} is not a directory")
        except FileNotFoundError:
            raise StateDirError(f"{self.root} does not exist") from None
        try:
            os.mkdir(self.var, 0o700)
        except FileExistsError:
            pass
        self._check_private_dir(self.var)
        for d in (self.root, self.var):  # make newly created entries durable
            sync_dir(d)

    @staticmethod
    def _check_private_dir(d: Path) -> None:
        st = os.lstat(d)
        if stat.S_ISLNK(st.st_mode):
            raise StateDirError(f"{d} is a symlink")
        if not stat.S_ISDIR(st.st_mode):
            raise StateDirError(f"{d} is not a directory")
        if st.st_uid != os.geteuid():
            raise StateDirError(f"{d} is not owned by the current user")
        if st.st_mode & 0o077:
            raise StateDirError(f"{d} is accessible to group or others")

    def begin_shutdown(self) -> None:
        """This engine is ending: from now on it stops runs as the STOP file does. For any thread."""
        self._shutting_down = True

    @property
    def shutting_down(self) -> bool:
        return self._shutting_down

    def stop_requested(self) -> bool:
        """True during shutdown, or if STOP exists in any form (a dangling symlink counts).
        Any error other than 'not found' propagates: never answer False on doubt."""
        if self._shutting_down:
            return True
        try:
            os.lstat(self.stop_path)
        except FileNotFoundError:
            return False
        return True

    def acquire_lock(self) -> None:
        """Take the exclusive engine lock; held until this object dies or the process exits."""
        if self._lock_file is not None:
            return
        fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        f = os.fdopen(fd, "r+b")
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            f.close()
            if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
                raise EngineLocked(f"{self.lock_path} is held by another engine") from None
            raise
        self._lock_file = f

    def release_lock(self) -> None:
        """Give the lock up, if this object holds it."""
        if self._lock_file is not None:
            self._lock_file.close()
            self._lock_file = None
