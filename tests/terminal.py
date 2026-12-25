"""Terminals for tests: a real one with a program at it, and the screen that a person sees."""
import os
import pty
import re
import select
import signal
import subprocess
import sys
import termios
import time
from io import StringIO

from rich.cells import cell_len
from rich.console import Console

from taoyan.cli.lab import Lab

LIMIT = 20          # seconds, only reached when a test fails


class Terminal:
    """A Python program at a pseudo-terminal, with line editing on as in the chat."""

    def __init__(self, code, root, columns=80, rows=24, **env):
        self._fd, program = pty.openpty()
        termios.tcsetwinsize(program, (rows, columns))
        self._child = subprocess.Popen(
            [sys.executable, "-c", "import readline, select, sys; " + code], stdin=program, stdout=program, stderr=program,
            env={k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "COLUMNS", "LINES")}
            | {"TAOYAN_ROOT": str(root), "TERM": "xterm-256color"} | env)
        os.close(program)
        os.set_blocking(self._fd, False)
        self.sent = b""             # everything, as it was sent

    @property
    def shown(self):
        return self.sent.decode(errors="replace").replace("\r", "")

    def _turn(self, typed=b""):
        """Read what is shown, and type as much as the program takes. Returns the rest."""
        readable, writable, _ = select.select([self._fd], [self._fd] if typed else [], [], 0.05)
        if readable:
            try:
                self.sent += os.read(self._fd, 65536)
            except OSError:         # the program has ended
                return b""
        try:
            return typed[os.write(self._fd, typed[:512]):] if writable else typed
        except BlockingIOError:     # there is no room for that much yet
            return typed

    def type(self, text):
        rest, end = text.encode(), time.monotonic() + LIMIT
        while rest:
            assert time.monotonic() < end, f"the program does not read:\n{self.shown[-2000:]}"
            rest = self._turn(rest)

    def wait(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self._turn()

    def until(self, text, times=1):
        end = time.monotonic() + LIMIT
        while self.shown.count(text) < times:
            assert time.monotonic() < end, f"{text!r} did not come:\n{self.shown[-2000:]}"
            self._turn()

    def ctrl_c(self):
        self._child.send_signal(signal.SIGINT)

    def echoes(self):
        """Whether what is typed can be seen."""
        return bool(termios.tcgetattr(self._fd)[3] & termios.ECHO)

    def ended(self):
        """Wait for the end of the program. Returns its exit code."""
        end = time.monotonic() + LIMIT
        while self._child.poll() is None:
            assert time.monotonic() < end, f"the program does not end:\n{self.shown[-2000:]}"
            self._turn()
        self.wait(0.1)
        return self._child.returncode

    def close(self):
        self._child.kill()
        self._child.wait()
        os.close(self._fd)


class Screen:
    """What is on a terminal after a program printed something. It knows what TaoYan may send, and fails at all else."""

    def __init__(self, width=80):
        self.width, self.cursor = width, True
        self._rows, self._x, self._y = [[]], 0, 0

    def feed(self, text):
        for code, char in re.findall(r"\x1b\[([0-9;?]*[A-Za-z])|(.)", text, re.DOTALL):
            if code:
                self._control(code)
            elif char == "\n":
                self._x, self._y = 0, self._y + 1
                self._rows += [[]] * (self._y == len(self._rows))
            elif char == "\r":
                self._x = 0
            else:
                assert char.isprintable(), f"{char!r} was sent to the terminal"
                self._put(char)
        return self

    def _control(self, code):
        if code in ("?25l", "?25h"):
            self.cursor = code == "?25h"
        elif code == "2K":
            self._rows[self._y] = []
        elif re.fullmatch(r"\d+A", code):
            self._y -= int(code[:-1])
            assert self._y >= 0, "above the first line"
        else:
            assert code.endswith("m"), f"unknown control sequence {code!r}"

    def _put(self, char):
        cells = cell_len(char)
        if self._x + cells > self.width:
            self.feed("\n")
        row = self._rows[self._y] = self._rows[self._y] + [" "] * (self._x + cells - len(self._rows[self._y]))
        row[self._x:self._x + cells] = [char] + [""] * (cells - 1)
        self._x += cells

    def lines(self):
        rows = ["".join(row).rstrip() for row in self._rows]
        while rows and not rows[-1]:
            rows.pop()
        return rows


def bare(text):
    """Only what a text says, without frames, spaces and line ends."""
    return re.sub(r"[\s│╭╮╰╯─]+", "", text)


def lab_console(width=80, height=24, file=None, **env):
    """A console as at a real terminal. It would read markup and emoji codes in a `str`, so the lab may not use one."""
    return Console(file=file or StringIO(), force_terminal=True, legacy_windows=False, width=width, height=height,
                   _environ={"TERM": "xterm-256color"} | env)


class Stage:
    """A lab at a terminal of its own. `sleep` is what it does instead of waiting. Of the fixed lines it says the first,
    and the second if that was the last one."""

    def __init__(self, width=80, height=24, sleep=None, **env):
        self.console, self.slept = lab_console(width, height, **env), []
        self.lab = Lab(self.console, sleep or self.slept.append, choose=lambda lines: lines[0])

    @property
    def raw(self):
        return self.console.file.getvalue()

    @property
    def text(self):
        """Everything that was ever on the screen, without its colors."""
        return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", self.raw)

    @property
    def screen(self):
        return Screen(self.console.width).feed(self.raw)

    @property
    def lines(self):
        return self.screen.lines()

    def until(self, text):
        end = time.monotonic() + LIMIT
        while text not in self.text:
            assert time.monotonic() < end, f"{text!r} did not come: {self.raw!r}"
            time.sleep(0.01)
