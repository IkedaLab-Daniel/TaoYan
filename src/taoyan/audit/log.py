"""Hash-chained, append-only JSONL audit log. If it cannot be written, nothing runs."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from taoyan.state import sync_dir, sync_fd

GENESIS = "0" * 64
MAX_STR = 4096
MAX_DEPTH = 16
RESERVED = frozenset({"time", "event", "run_id", "prev", "hash"})
_KEYS = RESERVED


class AuditError(Exception):
    """The audit log is broken, unsafe, or could not be written."""


def _canonical(obj: dict) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _hash(body: dict) -> str:
    return hashlib.sha256(_canonical(body).encode("ascii")).hexdigest()


def _pairs(pairs: list) -> dict:
    out: dict = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"duplicate key {k!r}")
        out[k] = v
    return out


def _no_const(name: str):
    raise ValueError(f"non-finite number {name}")


def _no_float(text: str):
    raise ValueError("float in audit record")


def _verify_bytes(data: bytes) -> str:
    """Check the whole chain; return the last hash. Empty data is a valid new log."""
    prev = GENESIS
    if not data:
        return prev
    if not data.endswith(b"\n"):
        raise AuditError("audit log ends in a torn line")
    for n, raw in enumerate(data[:-1].split(b"\n"), 1):
        try:
            line = raw.decode("ascii")
            rec = json.loads(line, object_pairs_hook=_pairs,
                             parse_constant=_no_const, parse_float=_no_float)
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise AuditError(f"audit log line {n} is not valid") from None
        if not isinstance(rec, dict) or not _KEYS <= rec.keys():
            raise AuditError(f"audit log line {n} is malformed")
        if not isinstance(rec["hash"], str) or rec["prev"] != prev:
            raise AuditError(f"audit chain broken at line {n}")
        body = {k: v for k, v in rec.items() if k != "hash"}
        if rec["hash"] != _hash(body) or line != _canonical(rec):
            raise AuditError(f"audit record {n} was altered")
        prev = rec["hash"]
    return prev


def verify(path: Path) -> str:
    """Verify the chain in `path`; return the last hash (GENESIS if missing or empty)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return GENESIS
    except OSError as e:
        raise AuditError(f"cannot open audit log: {e.strerror}") from None
    try:
        return _verify_bytes(_read_regular(fd))
    finally:
        os.close(fd)


def _read_regular(fd: int) -> bytes:
    try:
        st = os.fstat(fd)
    except OSError as e:
        raise AuditError(f"cannot stat audit log: {e.strerror}") from None
    if not stat.S_ISREG(st.st_mode):
        raise AuditError("audit log is not a regular file")
    chunks, off = [], 0
    while True:
        try:
            chunk = os.pread(fd, 1 << 20, off)
        except OSError as e:
            raise AuditError(f"cannot read audit log: {e.strerror}") from None
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)
        off += len(chunk)


def _check_json(value: Any, depth: int = 0) -> Any:
    if depth > MAX_DEPTH:
        raise AuditError("audit field nested too deeply")
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, str):
        if len(value) > MAX_STR:
            raise AuditError("audit string too long")
        return value
    if isinstance(value, (list, tuple)):
        return [_check_json(v, depth + 1) for v in value]
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if not isinstance(k, str) or len(k) > MAX_STR:
                raise AuditError("audit dict keys must be short strings")
            out[k] = _check_json(v, depth + 1)
        return out
    raise AuditError(f"audit value of type {type(value).__name__} is not allowed")


class AuditLog:
    def __init__(self, path: Path, clock: Callable[[], datetime]) -> None:
        self._path = Path(path)
        self._clock = clock
        self._lock = threading.Lock()
        self._poisoned = False
        self._sealed = False
        try:
            fd = os.open(self._path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        except OSError as e:
            raise AuditError(f"cannot open audit log: {e.strerror}") from None
        try:
            try:
                st = os.fstat(fd)
            except OSError as e:
                raise AuditError(f"cannot stat audit log: {e.strerror}") from None
            if not stat.S_ISREG(st.st_mode):
                raise AuditError("audit log is not a regular file")
            if st.st_uid != os.geteuid() or st.st_mode & 0o077:
                raise AuditError("audit log must be owned by the current user and private")
            data = _read_regular(fd)
            self._last = _verify_bytes(data)
            try:  # a newly created file must survive a crash
                sync_fd(fd)
                sync_dir(self._path.parent)
            except OSError as e:
                raise AuditError(f"cannot sync audit log: {e.strerror}") from None
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd
        self._ino = (st.st_dev, st.st_ino)
        self._size = len(data)

    def append(self, event: str, run_id: str, /, **fields: Any) -> None:
        with self._lock:
            if self._poisoned:
                raise AuditError("audit log is poisoned after an earlier failure")
            if self._sealed:
                raise AuditError("audit log is sealed")
            body = self._validate(event, run_id, fields)  # rejects without poisoning
            try:
                self._write(body)
            except BaseException as e:
                self._poisoned = True
                if isinstance(e, AuditError):
                    raise
                if isinstance(e, Exception):
                    raise AuditError(f"audit write failed: {e}") from None
                raise

    def seal(self, timeout: float) -> bool:
        """Take no further records, once the one being written is complete. False if it was not
        after `timeout` seconds; then nothing changed."""
        if not self._lock.acquire(timeout=timeout):
            return False
        self._sealed = True
        self._lock.release()
        return True

    def close(self) -> None:
        """Take no further records and close the file."""
        with self._lock:
            if self._fd >= 0:
                self._sealed = True
                os.close(self._fd)
                self._fd = -1

    @staticmethod
    def _validate(event: Any, run_id: Any, fields: dict) -> dict:
        for name, val in (("event", event), ("run_id", run_id)):
            if not isinstance(val, str) or len(val) > MAX_STR:
                raise AuditError(f"{name} must be a short string")
        clash = RESERVED & fields.keys()
        if clash:
            raise AuditError(f"reserved audit field names: {sorted(clash)}")
        body = {k: _check_json(v) for k, v in fields.items()}
        body["event"], body["run_id"] = event, run_id
        try:  # anything that cannot serialize is refused here, before it can poison
            _canonical(dict(body, time="", prev=GENESIS, hash=GENESIS))
        except (ValueError, TypeError, RecursionError):
            raise AuditError("audit value cannot be serialized") from None
        return body

    def _write(self, body: dict) -> None:
        st = os.fstat(self._fd)
        try:
            on_disk = os.lstat(self._path)
        except OSError:
            raise AuditError("audit log file disappeared") from None
        if ((st.st_dev, st.st_ino) != self._ino or (on_disk.st_dev, on_disk.st_ino) != self._ino
                or not stat.S_ISREG(on_disk.st_mode)
                or st.st_size != self._size or on_disk.st_size != self._size):
            raise AuditError("audit log changed since it was opened")
        stamp = self._clock()
        if not isinstance(stamp, datetime):
            raise AuditError("clock did not return a datetime")
        body["time"] = stamp.isoformat()
        body["prev"] = self._last
        record = dict(body, hash=_hash(body))
        line = (_canonical(record) + "\n").encode("ascii")
        view, written = memoryview(line), 0
        try:
            while written < len(line):
                n = os.write(self._fd, view[written:])
                if n <= 0:
                    raise AuditError("audit write made no progress")
                written += n
            sync_fd(self._fd)
        except BaseException:
            self._take_back_partial(len(line))
            raise
        self._size += len(line)
        self._last = record["hash"]

    def _take_back_partial(self, length: int) -> None:
        """Remove a record that was cut short, as on a full disk: with it, the log could not be opened
        again. Nothing was allowed because of it. A complete record stays."""
        try:
            if self._size < os.fstat(self._fd).st_size < self._size + length:
                os.ftruncate(self._fd, self._size)
                sync_fd(self._fd)
        except OSError:
            pass
