"""`taoyan chat`: reading what the owner types. What is done with it is in `session.py`."""
from __future__ import annotations

import typer

from taoyan.cli import recon, target
from taoyan.cli.common import fail
from taoyan.cli.keyboard import read_ahead
from taoyan.cli.look import PLAIN, choose
from taoyan.tools.results import plain

_SHOWN = 2000               # characters of a pasted line that are shown
_HELP = """Ask in your own words, for example:
  Recon localhost:8000, is /login CSRF protected?
  Recon test, look at localhost:8000. I hid a form there, see if you can find it.
  Recon localhost:8000, but leave /reset-db alone.
  Does it set any cookies?
  What did the last run of a.example.com show?
  Scan my network and find my other MacBook.
TaoYan only looks at a target that you typed yourself, or at your own network after you registered it.
/quit ends the chat."""


def chat(plain: bool = PLAIN) -> None:
    """Talk with TaoYan: ask for a recon or a scan, or about what was found."""
    if not target.is_interactive():
        fail("the chat needs a terminal, with a person at it")
    look = choose(plain)
    model, problem = recon.load_model(look)
    if model is None:
        fail(f"The chat needs a model, but {problem}.\nWithout one you can use: taoyan recon NAME --no-ai")
    # Only now: these need the AI packages, which are optional.
    from taoyan.cli.session import Session
    try:
        import readline  # noqa: F401 - gives input() line editing, a history and lines of any length
    except ImportError:
        pass
    session = Session(model, look, greeting=look.welcome())
    while (message := read_message()) is not None:
        first, *more = message.lower().split(maxsplit=1) or [""]
        if first in ("/quit", "/exit") or (first in ("quit", "exit") and not more):
            look.bye()
            break
        if first == "/help" or (first.startswith("/") and not more):
            typer.echo(_HELP)
        elif first in ("/recon", "/reconn", "/scan"):       # typed like a command
            session.answer(message.strip()[1:])
        elif first:             # also `/login: is it safe?`
            session.answer(message)


def read_message() -> str | None:
    """The owner's next message, or None at the end. Lines that were pasted together are one message."""
    try:
        message = input("\nYou: ") + "\n"
        while more := read_ahead():
            *lines, unfinished = more.split("\n")
            for line in lines:
                typer.echo(plain(line, _SHOWN))
            message += more
            if unfinished:          # a paste without a line end at its end: nothing is sent before Enter
                message += input(plain(unfinished, _SHOWN)) + "\n"
    except (EOFError, KeyboardInterrupt):
        typer.echo()
        return None
    return message.rstrip("\n")
