"""The temporary folder of one browser."""
from __future__ import annotations

import os
import shutil
import tempfile
import time

_PREFIX = "taoyan-browser-"
_SECONDS = 3.0


def make() -> str:
    return tempfile.mkdtemp(prefix=_PREFIX)


def remove(folder: str) -> None:
    """Delete it, again if needed: for a moment after a browser has ended, its helpers can still write into it."""
    if not os.path.basename(folder).startswith(_PREFIX):
        return
    end = time.monotonic() + _SECONDS
    while os.path.exists(folder) and time.monotonic() < end:
        shutil.rmtree(folder, ignore_errors=True)
        time.sleep(0.05)
