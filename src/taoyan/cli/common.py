"""What every command shares: where the data is, exit codes and error messages."""
from __future__ import annotations

import os
import shlex
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import NoReturn

import typer

from taoyan.audit.log import AuditError, verify
from taoyan.scope.models import Decision, Denied, Reason
from taoyan.state import EngineLocked, StateDir, StateDirError
from taoyan.store.db import RunRow, StoreError
from taoyan.tools.run import NO_MODEL, Core, NoDataError, open_core

FAILED, USAGE, REFUSED = 1, 2, 3
_MOST = 10                  # names in one line


def data_root() -> Path:
    return Path(os.environ.get("TAOYAN_ROOT") or ".").resolve()


def fail(message: str, code: int = FAILED) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(code)


@contextmanager
def opened(*, create: bool = False) -> Iterator[Core]:
    """The core for one command, with every known problem turned into a message."""
    try:
        with open_core(data_root(), create=create) as core:
            yield core
    except NoDataError as e:
        fail(f"{e}.\nRun this from your TaoYan folder, or set TAOYAN_ROOT to it. "
             "`taoyan target add` creates the data.")
    except EngineLocked:
        fail("another TaoYan command is running in this folder; wait for it to finish")
    except AuditError as e:
        fail(f"the audit log cannot be used: {e}\n{log_help(StateDir(data_root()).audit_path)}")
    except (StateDirError, StoreError) as e:
        fail(str(e))


def recent_runs(count: int) -> list[RunRow]:
    """The newest runs that may go to a model, or none if the data cannot be opened now. The caller can do
    without them. Runs made without AI stay on this computer."""
    try:
        with open_core(data_root()) as core:
            return [r for r in core.store.runs() if r.planner != NO_MODEL][:count]
    except (NoDataError, EngineLocked, AuditError, StateDirError, StoreError):
        return []


def listed(names: Sequence[str]) -> str:
    """`a, b and c`"""
    shown = list(names) if len(names) <= _MOST else [*names[:_MOST], f"{len(names) - _MOST} more"]
    return " and ".join([", ".join(shown[:-1]), shown[-1]] if len(shown) > 1 else shown)


def log_help(path: Path) -> str:
    """How to go on. A damaged log is never repaired or replaced silently: the owner should know."""
    try:
        verify(path)
    except AuditError:
        aside = path.with_name(f"audit-damaged-{datetime.now():%Y%m%d-%H%M%S}.jsonl")
        return ("A crash can cut off the last line. Any other damage means that something changed the file.\n"
                "To keep it and go on with a new log:\n"
                f"  mv {shlex.quote(str(path))} {shlex.quote(str(aside))}")
    return "The records in it are intact. If the disk is full, make room and try again."


def refusal(refused: Decision | Denied) -> str:
    text = f"refused ({refused.reason.value}): {refused.detail}"
    if refused.reason is Reason.not_registered:
        whose = "every device in it is" if "/" in refused.hostname else "it is"
        text += f"\nIf {whose} yours, register it: taoyan target add {refused.hostname}"
    return text
