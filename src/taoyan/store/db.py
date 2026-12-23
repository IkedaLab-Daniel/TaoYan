"""The SQLite database. All SQL in the project is in this file."""
from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from taoyan.scope.models import Target

SCHEMA_VERSION = 2
_SCHEMA = """
CREATE TABLE targets (
    id INTEGER PRIMARY KEY,
    hostname TEXT NOT NULL,
    statement TEXT NOT NULL,
    valid_from TEXT NOT NULL,
    valid_until TEXT NOT NULL,
    created_at TEXT NOT NULL,
    revoked_at TEXT,
    router TEXT
);
CREATE INDEX targets_by_hostname ON targets (hostname);
CREATE TABLE runs (
    seq INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    target_id INTEGER NOT NULL REFERENCES targets (id),
    hostname TEXT NOT NULL,
    planner TEXT NOT NULL,
    status TEXT NOT NULL,
    note TEXT,
    summary_json TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE results (
    run_id TEXT NOT NULL REFERENCES runs (id),
    number INTEGER NOT NULL,
    check_name TEXT NOT NULL,
    params_json TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT NOT NULL,
    data_json TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, number)
);
CREATE TABLE candidates (
    run_id TEXT NOT NULL REFERENCES runs (id),
    hostname TEXT NOT NULL,
    source TEXT NOT NULL,
    PRIMARY KEY (run_id, hostname, source)
);
"""
_FROM_1 = "ALTER TABLE targets ADD COLUMN router TEXT;"
_TARGET = "id, hostname, statement, valid_from, valid_until, created_at, revoked_at, router"
_RUN = "id, hostname, planner, status, note, summary_json, started_at, finished_at"


class StoreError(Exception):
    """The database cannot be used."""


@dataclass(frozen=True)
class RunRow:
    id: str
    hostname: str
    planner: str
    status: str
    note: str | None
    summary_json: str | None
    started_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True)
class ResultRow:
    number: int
    check: str
    params: dict
    status: str
    detail: str
    data_json: str | None
    created_at: datetime


@dataclass(frozen=True)
class CandidateRow:
    hostname: str
    source: str


def _text(at: datetime) -> str:
    if at.tzinfo is None:
        raise StoreError("times need a timezone")
    return at.isoformat()


def _time(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


def _target(row: tuple) -> Target:
    return Target(*row[:3], *map(_time, row[3:7]), row[7])


def _run(row: tuple) -> RunRow:
    return RunRow(*row[:6], *map(_time, row[6:]))


class Store:
    def __init__(self, path: Path) -> None:
        try:
            os.close(os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600))
            self._db = sqlite3.connect(path)
        except (OSError, sqlite3.Error):
            raise StoreError("the database could not be opened") from None
        try:
            self._prepare()
        except BaseException:
            self._db.close()
            raise

    def _prepare(self) -> None:
        try:
            [version] = self._db.execute("PRAGMA user_version").fetchone()
            change = {0: _SCHEMA, 1: _FROM_1}.get(version)
            if change is not None:
                self._db.executescript(f"BEGIN;{change}PRAGMA user_version = {SCHEMA_VERSION};COMMIT;")
            self._db.execute("PRAGMA foreign_keys = ON")
        except sqlite3.Error:
            raise StoreError("the database is damaged or is not a TaoYan database") from None
        if version > SCHEMA_VERSION:
            raise StoreError("the database was made by a newer version of TaoYan")

    def close(self) -> None:
        self._db.close()

    def _write(self, sql: str, values: Iterable) -> sqlite3.Cursor:
        try:
            with self._db:
                return self._db.execute(sql, tuple(values))
        except sqlite3.Error:
            raise StoreError("the database could not be written") from None

    def _read(self, sql: str, *values: object) -> list[tuple]:
        try:
            return self._db.execute(sql, values).fetchall()
        except sqlite3.Error:
            raise StoreError("the database could not be read") from None

    # --- targets ---

    def add_target(self, hostname: str, statement: str, valid_from: datetime, valid_until: datetime | None,
                   created_at: datetime, router: str | None = None) -> Target:
        """An entry without an end date has an empty text there."""
        done = self._write(
            "INSERT INTO targets (hostname, statement, valid_from, valid_until, created_at, router) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (hostname, statement, _text(valid_from), _text(valid_until) if valid_until else "", _text(created_at),
             router))
        return Target(done.lastrowid, hostname, statement, valid_from, valid_until, created_at, None, router)

    def revoke_target(self, target_id: int, at: datetime) -> None:
        self._write("UPDATE targets SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL", (_text(at), target_id))

    def current_target(self, hostname: str) -> Target | None:
        """The newest entry that is not revoked. It may have expired."""
        rows = self._read(f"SELECT {_TARGET} FROM targets WHERE hostname = ? AND revoked_at IS NULL "
                          "ORDER BY id DESC LIMIT 1", hostname)
        return _target(rows[0]) if rows else None

    def targets(self) -> list[Target]:
        return [_target(r) for r in self._read(f"SELECT {_TARGET} FROM targets ORDER BY id")]

    # --- runs ---

    def create_run(self, run_id: str, target_id: int, hostname: str, planner: str, at: datetime) -> None:
        self._write("INSERT INTO runs (id, target_id, hostname, planner, status, started_at) "
                    "VALUES (?, ?, ?, ?, 'running', ?)", (run_id, target_id, hostname, planner, _text(at)))

    def close_run(self, run_id: str, status: str, note: str | None, summary_json: str | None,
                  at: datetime) -> None:
        self._write("UPDATE runs SET status = ?, note = ?, summary_json = ?, finished_at = ? WHERE id = ?",
                    (status, note, summary_json, _text(at), run_id))

    def reopen_run(self, run_id: str) -> None:
        self._write("UPDATE runs SET status = 'running', finished_at = NULL WHERE id = ?", (run_id,))

    def interrupt_open_runs(self, at: datetime) -> int:
        """Close runs that a crash left open. Only safe while holding the project's lock."""
        return self._write("UPDATE runs SET status = 'interrupted', finished_at = ? WHERE status = 'running'",
                           (_text(at),)).rowcount

    def runs(self, name: str | None = None, target: str | None = None) -> list[RunRow]:
        """Newest first: all, or those of `name` (`localhost:8000`) and of every port of `target`."""
        return [_run(r) for r in self._read(
            f"SELECT {_RUN} FROM runs WHERE ?1 IS NULL OR hostname = ?1 OR hostname LIKE ?2 || ':%' "
            "OR target_id IN (SELECT id FROM targets WHERE hostname = ?2) ORDER BY seq DESC", name, target)]

    def run(self, run_id: str) -> RunRow | None:
        rows = self._read(f"SELECT {_RUN} FROM runs WHERE id = ?", run_id)
        return _run(rows[0]) if rows else None

    # --- results ---

    def add_result(self, run_id: str, check: str, params: dict, status: str, detail: str,
                   data_json: str | None, at: datetime) -> int:
        """Save one result and return its number within the run, from 1."""
        [[number]] = self._read("SELECT COALESCE(MAX(number), 0) + 1 FROM results WHERE run_id = ?", run_id)
        self._write("INSERT INTO results VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (run_id, number, check, json.dumps(params), status, detail, data_json, _text(at)))
        return number

    def results(self, run_id: str) -> list[ResultRow]:
        rows = self._read("SELECT number, check_name, params_json, status, detail, data_json, created_at "
                          "FROM results WHERE run_id = ? ORDER BY number", run_id)
        return [ResultRow(n, check, json.loads(params), status, detail, data, _time(at))
                for n, check, params, status, detail, data, at in rows]

    def add_candidates(self, run_id: str, source: str, hostnames: Iterable[str]) -> None:
        for hostname in hostnames:
            self._write("INSERT INTO candidates VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                        (run_id, hostname, source))

    def candidates(self, run_id: str) -> list[CandidateRow]:
        return [CandidateRow(*r) for r in self._read(
            "SELECT hostname, source FROM candidates WHERE run_id = ? ORDER BY hostname, source", run_id)]
