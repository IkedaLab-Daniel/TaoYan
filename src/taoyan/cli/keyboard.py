"""What is typed or pasted ahead."""
from __future__ import annotations

import os
import select
import sys
import termios
import tty
from collections.abc import Callable, Iterator
from contextlib import contextmanager

_QUIET = 0.3        # seconds without anything new that end a paste. A busy computer can pause for 0.1


def read_ahead() -> str:
    """Everything that was typed or pasted and not read yet, also a line without its end.

    A terminal holds only about 1,000 characters, so a long paste arrives in pieces while it is read. In its
    normal mode a terminal also hides a line until Enter is pressed.
    """
    if not sys.stdin.isatty():
        return ""
    terminal, got = sys.stdin.fileno(), b""
    normal = termios.tcgetattr(terminal)
    try:
        tty.setcbreak(terminal, termios.TCSANOW)
        while select.select([terminal], [], [], _QUIET)[0] and (piece := os.read(terminal, 4096)):
            got += piece
    finally:
        termios.tcsetattr(terminal, termios.TCSANOW, normal)
    return got.decode(errors="replace").replace("\r\n", "\n").replace("\r", "\n")


@contextmanager
def unseen() -> Iterator[Callable[[bool], None]]:
    """What is typed meanwhile is not shown, because it would tear moving lines apart. The next prompt still gets it.
    Gives what shows it again for a while (False) and hides it once more (True)."""
    if not sys.stdin.isatty() or not in_front(sys.stdin.fileno()):
        yield lambda hidden: None
        return
    terminal = sys.stdin.fileno()
    normal = termios.tcgetattr(terminal)

    def hide(hidden: bool) -> None:
        if in_front(terminal):
            modes = [*normal[:3], normal[3] & ~termios.ECHO, *normal[4:]] if hidden else normal
            termios.tcsetattr(terminal, termios.TCSANOW, modes)
    try:
        hide(True)
        yield hide
    finally:
        hide(False)


def in_front(terminal: int) -> bool:
    """False for a job in the background of a shell. The system would stop it if it changed the terminal."""
    try:
        return os.tcgetpgrp(terminal) == os.getpgrp()
    except OSError:         # not the terminal that this program was started from
        return True
