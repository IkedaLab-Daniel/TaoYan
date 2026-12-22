"""What every command shares: where the data is, exit codes and error messages."""
from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import NoReturn

import typer

from taoyan.audit.log import AuditError
from taoyan.scope.models import Decision, Denied, Reason
from taoyan.state import EngineLocked, StateDirError
from taoyan.store.db import StoreError
from taoyan.tools.run import Core, NoDataError, open_core

FAILED, USAGE, REFUSED = 1, 2, 3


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
        fail(f"the audit log cannot be used: {e}\nSee what happened with `taoyan audit verify`.")
    except (StateDirError, StoreError) as e:
        fail(str(e))


def refusal(refused: Decision | Denied) -> str:
    text = f"refused ({refused.reason.value}): {refused.detail}"
    if refused.reason is Reason.not_registered:
        text += f"\nIf it is yours, register it: taoyan target add {refused.hostname}"
    return text
