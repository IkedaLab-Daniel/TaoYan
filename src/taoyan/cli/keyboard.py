"""Reading what was typed or pasted ahead."""
from __future__ import annotations

import os
import select
import sys
import termios
import tty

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
