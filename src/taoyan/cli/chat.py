"""`taoyan chat`: reading what the owner types. What is done with it is in `session.py`."""
from __future__ import annotations

import select
import sys

import typer

from taoyan.cli import recon, target
from taoyan.cli.common import fail

_HELP = """Ask in your own words, for example:
  Recon test, look at localhost:8000. I hid a form there, see if you can find it.
  Does it set any cookies?
  What did the last run of a.example.com show?
TaoYan only looks at a target that you typed yourself. /quit ends the chat."""


def chat() -> None:
    """Talk with TaoYan: ask for a recon, or about what was found."""
    if not target.is_interactive():
        fail("the chat needs a terminal, with a person at it")
    model, problem = recon.load_model()
    if model is None:
        fail(f"The chat needs a model, but {problem}.\nWithout one you can use: taoyan recon NAME --no-ai")
    # Only now: these need the AI packages, which are optional.
    from taoyan.cli.session import Session
    try:
        import readline  # noqa: F401 - gives input() line editing, a history and lines of any length
    except ImportError:
        pass
    typer.echo("Messages and results go to Groq. /help shows what you can ask, /quit ends the chat.")
    session = Session(model)
    while (message := read_message()) is not None:
        word = message.strip().lower()
        if word in ("/quit", "/exit", "quit", "exit"):
            break
        if word.startswith("/"):
            typer.echo(_HELP)
        elif word:
            session.answer(message)


def read_message() -> str | None:
    """The owner's next message, or None at the end. Lines that were pasted together are one message."""
    try:
        lines = [input("\nYou: ")]
    except (EOFError, KeyboardInterrupt):
        typer.echo()
        return None
    try:
        while sys.stdin.isatty() and select.select([sys.stdin], [], [], 0.05)[0]:
            lines.append(input())
    except (EOFError, KeyboardInterrupt):
        pass
    return "\n".join(lines)
