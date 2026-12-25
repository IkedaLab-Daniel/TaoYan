"""Pasting at a real terminal: a program at a pseudo-terminal, with line editing on as in the chat."""
import ast
import os
import pty
import re
import select
import subprocess
import sys
import time

import pytest

from conftest import read_audit
from taoyan.cli import chat

LIMIT = 20          # seconds, only reached when a test fails
LOG = "".join(f"log line {i:03} from the page that I copied\n" for i in range(200))       # 8,000 characters
READ = "from taoyan.cli.chat import read_message; print('<message %r>' % read_message()); "
ASK = ("from taoyan.cli import common, target\n"
       "with common.opened(create=True) as core: target.register_local(core, 'localhost')")


# These tests are not about time, and a busy computer can stop typing for a moment. So the program waits longer.
PATIENT = "from taoyan.cli import keyboard; keyboard._QUIET = 1.0\n"


class Terminal:
    def __init__(self, code, root):
        self._fd, program = pty.openpty()
        self._child = subprocess.Popen([sys.executable, "-c", "import readline, select, sys; " + code], stdin=program,
                                       stdout=program, stderr=program, env={**os.environ, "TAOYAN_ROOT": str(root)})
        os.close(program)
        os.set_blocking(self._fd, False)
        self.shown = ""

    def _turn(self, typed=b""):
        """Read what is shown, and type as much as the program takes. Returns the rest."""
        readable, writable, _ = select.select([self._fd], [self._fd] if typed else [], [], 0.05)
        if readable:
            try:
                self.shown += os.read(self._fd, 65536).decode(errors="replace").replace("\r", "")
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

    def until(self, text):
        end = time.monotonic() + LIMIT
        while text not in self.shown:
            assert time.monotonic() < end, f"{text!r} did not come:\n{self.shown[-2000:]}"
            self._turn()

    def close(self):
        self._child.kill()
        self._child.wait()
        os.close(self._fd)


@pytest.fixture
def at_terminal(tmp_path):
    opened = []

    def start(code, patient=True):
        opened.append(Terminal(PATIENT * patient + code, tmp_path))
        return opened[-1]
    yield start
    for terminal in opened:
        terminal.close()


def assert_message(shown, text):
    """`text` came as one message. The line editor of macOS can damage a line around character 1,000 of a paste."""
    messages = [ast.literal_eval(m) for m in re.findall(r"<message (.*)>\n", shown)]
    assert len(messages) == 1
    wanted, got = text.split("\n"), messages[0].split("\n")
    assert (got[0], got[-1]) == (wanted[0], wanted[-1])
    assert len(set(wanted) - set(got)) <= (2 if len(text) > 1000 else 0) and (len(text) > 1000 or messages[0] == text)


# A terminal sends a pasted line end as \r.
@pytest.mark.parametrize("end", ["\n", "\r"])
@pytest.mark.parametrize("text", ["look at this:\nlocalhost:8000\ny", "one\n\nthree é", "look at localhost:8000\n" + LOG + "bye"])
def test_a_paste_is_one_message(at_terminal, text, end):
    terminal = at_terminal(READ * 2)
    terminal.until("You: ")
    terminal.type(text.replace("\n", end) + end)
    terminal.until("'>\n")
    assert_message(terminal.shown, text)
    terminal.type("next" + end)
    terminal.until("<message 'next'>")


@pytest.mark.parametrize("end", ["\n", "\r"])
@pytest.mark.parametrize("before", ["look at localhost:8000\n", "look at localhost:8000\n" + LOG])
def test_a_paste_without_a_last_line_end_waits_for_enter(at_terminal, before, end):
    terminal = at_terminal(READ)
    terminal.until("You: ")
    terminal.type((before + "I hid a form there").replace("\n", end))
    terminal.until("I hid a form there")            # the person sees all of it, and can go on typing
    terminal.wait(0.4)
    assert "<message" not in terminal.shown
    terminal.type(", find it" + end)
    terminal.until("'>\n")
    assert_message(terminal.shown, before + "I hid a form there, find it")


def test_a_short_pause_does_not_end_a_paste(at_terminal):
    terminal = at_terminal(READ, patient=False)
    terminal.until("You: ")
    for line in ("one\n", "two\n", "three\n"):
        terminal.type(line)
        terminal.wait(0.15)
    terminal.until("<message 'one\\ntwo\\nthree'>")


@pytest.mark.parametrize("pieces, typed, message", [
    (["two\n", "three\n"], ["one"], "one\ntwo\nthree"), (["two\n", "\n", "three"], ["one", ""], "one\ntwo\n\nthree"),
    (["tw", "three\n"], ["one", "o"], "one\ntwo\nthree"), ([], ["one"], "one")])
def test_a_paste_in_pieces(monkeypatch, pieces, typed, message):
    monkeypatch.setattr(chat, "read_ahead", lambda: pieces.pop(0) if pieces else "")
    monkeypatch.setattr("builtins.input", lambda prompt: typed.pop(0))
    assert chat.read_message() == message


@pytest.mark.parametrize("lines", ["y\n", LOG[:3000] + "\ny\nmore\n", LOG + "y\n" + LOG])
def test_a_paste_cannot_answer_the_question(at_terminal, tmp_path, lines):
    # It arrives while the program is busy, as when the model thinks.
    terminal = at_terminal("print('busy'); select.select([sys.stdin], [], [])\n" + ASK)
    terminal.until("busy")
    terminal.type(lines)
    terminal.until("Register it? [y/N]: ")
    terminal.type("n\n")
    terminal.until("Nothing was registered.")
    assert "log line" not in terminal.shown.partition("[y/N]")[2] and read_audit(tmp_path) == []


@pytest.mark.parametrize("answer, registered", [("y", True), ("YES ", True), ("yep", False), ("log line\ny", False)])
def test_only_a_plain_yes_registers(at_terminal, tmp_path, answer, registered):
    terminal = at_terminal(ASK + "\nprint('done')")
    terminal.until("Register it? [y/N]: ")
    terminal.type(answer + "\n")
    terminal.until("done" if registered else "Nothing was registered.")
    assert [e["event"] for e in read_audit(tmp_path)] == (["target_added"] if registered else [])
