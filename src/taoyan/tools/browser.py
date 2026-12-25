"""Opens a page in a browser that has no network access. The page gets each file from the caller, who decides.

The browser runs in another process (`browser_process.py`), so that a page that never stops can be ended, and
so that the page's code is nowhere near the data, the key or the scope check.
"""
from __future__ import annotations

import base64
import json
import os
import select
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from importlib.util import find_spec

from taoyan.tools import browser_folder
from taoyan.tools.results import NO_CHROME, NO_PLAYWRIGHT

_START_SECONDS = 30.0
_PAGE_SECONDS = 15.0        # without the time that the caller takes to give files
_ENDING_SECONDS = 3.0
# A page is read when it is loaded, has had `least` seconds and got no file for `quiet` seconds, or after `most`.
_PATIENCE = {"least": 1.0, "quiet": 0.5, "most": 10.0}
_ENVIRONMENT = ("PATH", "HOME", "LANG", "DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "PLAYWRIGHT_BROWSERS_PATH")


_start = subprocess.Popen


class BrowserError(Exception):
    """The page could not be opened in the browser. The text is fixed and safe to show."""


class NotInstalled(BrowserError):
    """There is no Playwright or no Chrome."""


@dataclass(frozen=True)
class Asked:
    """What the page asks for."""
    url: str
    method: str
    kind: str           # document, script, fetch, xhr, image and so on
    moves: bool         # it would replace the page


@dataclass(frozen=True)
class Given:
    status: int
    content_type: str
    body: bytes
    policy: str | None = None       # its Content-Security-Policy


def open_page(url: str, give: Callable[[Asked], Given | None]) -> str:
    """The HTML of the page at `url` after its scripts have run. The first thing that `give` is asked for is
    the page itself. None refuses a file. What `give` raises ends the browser and goes on to the caller."""
    if find_spec("playwright") is None:
        raise NotInstalled(NO_PLAYWRIGHT)
    folder, browser = browser_folder.make(), None
    try:
        browser = _Process(folder)
        shown = _talk(browser, url, give)
        browser.finish()
        return shown
    finally:
        with _ctrl_c_waits():
            if browser is not None:
                browser.end()
            browser_folder.remove(folder)


@contextmanager
def _ctrl_c_waits() -> Iterator[None]:
    """Ctrl-C in here takes effect at the end, so that no browser and no folder is left."""
    if threading.current_thread() is not threading.main_thread():       # others never get it
        yield
        return
    pressed = []
    before = signal.signal(signal.SIGINT, lambda *_: pressed.append(True))
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)
        if pressed and callable(before):
            before(signal.SIGINT, None)


def _talk(browser: _Process, url: str, give: Callable[[Asked], Given | None]) -> str:
    browser.say({"url": url} | _PATIENCE)
    while True:
        heard = browser.hear()
        if "html" in heard:
            return str(heard["html"])
        if "ask" in heard:
            given = give(Asked(**heard["ask"]))
            browser.say(None if given is None else asdict(given) | {"body": base64.b64encode(given.body).decode()})
        elif heard.get("problem") == "missing":
            raise NotInstalled(NO_CHROME)
        else:
            raise BrowserError("the browser could not be started" if heard.get("problem") == "start"
                               else "the browser stopped")


class _Process:
    def __init__(self, folder: str) -> None:
        self._folder = folder
        self._browser: int | None = None
        self._got = b""
        self._left = _START_SECONDS
        # A session of its own: Ctrl-C in the terminal reaches only TaoYan, which then ends this.
        self._child = _start(
            [sys.executable, "-I", "-m", "taoyan.tools.browser_process"], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=folder, start_new_session=True, bufsize=0,
            env={name: os.environ[name] for name in _ENVIRONMENT if name in os.environ} | {"TMPDIR": folder})

    def say(self, message: dict | None) -> None:
        rest = memoryview(json.dumps(message).encode() + b"\n")
        try:
            while rest:
                rest = rest[self._child.stdin.write(rest):]
        except OSError:
            raise BrowserError("the browser stopped") from None

    def hear(self) -> dict:
        """The next message. The first one says that the browser runs, and starts the time of the page."""
        message = self._line()
        if "browser" in message and self._browser is None:
            self._browser, self._left = int(message["browser"]), _PAGE_SECONDS
            message = self._line()
        return message

    def _line(self) -> dict:
        since = time.monotonic()
        while b"\n" not in self._got:
            left = self._left - (time.monotonic() - since)
            if left <= 0 or not select.select([self._child.stdout], [], [], left)[0]:
                raise BrowserError("the page did not finish in time" if self._browser else
                                   "the browser did not start in time")
            piece = os.read(self._child.stdout.fileno(), 1 << 16)
            if not piece:
                raise BrowserError("the browser stopped")
            self._got += piece
        self._left -= time.monotonic() - since
        line, _, self._got = self._got.partition(b"\n")
        return json.loads(line)

    def finish(self) -> None:
        """Let the browser close by itself, if it does so soon."""
        try:
            self._child.wait(_ENDING_SECONDS)
        except subprocess.TimeoutExpired:
            pass

    def end(self) -> None:
        """End what still runs, and wait until it is gone."""
        try:
            os.killpg(self._child.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):       # it has ended
            pass
        self._child.wait()
        self._child.stdin.close()
        self._child.stdout.close()
        # Chrome is in a process group of its own. It ends when its pipe closes, unless it hangs.
        end = time.monotonic() + _ENDING_SECONDS
        while self._browser is not None and self._is_ours(self._browser):
            if time.monotonic() > end:
                break
            try:
                os.kill(self._browser, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                break
            time.sleep(0.05)

    def _is_ours(self, pid: int) -> bool:
        """True if `pid` runs and is this browser: another program may have got the number since."""
        try:
            os.kill(pid, 0)
        except (ProcessLookupError, PermissionError):
            return False
        shown = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)], capture_output=True, text=True)
        return self._folder in shown.stdout
