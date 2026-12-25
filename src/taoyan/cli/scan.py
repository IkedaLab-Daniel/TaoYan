"""`taoyan scan`."""
from __future__ import annotations

import signal

import typer

from taoyan.cli.common import FAILED, REFUSED, fail, opened, refusal
from taoyan.cli.look import PLAIN, Look, choose
from taoyan.cli.show import report_of
from taoyan.scope.models import Denied
from taoyan.tools.run import NO_MODEL, Core, Scanned

_CTRL_C = 130               # the exit code that shells use for it


def perform_scan(core: Core, target: str | None, planner: str, look: Look) -> tuple[Scanned, bool]:
    """One scan from its start to its saved end, with its progress on the screen, and whether Ctrl-C ended it. That
    ends it as the STOP file does, so what was found is saved; a second one does not wait for that. Raises Denied if
    the scope check does not allow the scan."""
    pressed, before = False, signal.getsignal(signal.SIGINT)

    def press(*_: object) -> None:
        nonlocal pressed
        pressed = True
        signal.signal(signal.SIGINT, before)
        core.stop()
    normal = before is signal.default_int_handler       # not in the background of a script, where it is ignored
    if normal:
        signal.signal(signal.SIGINT, press)
    try:
        with look.scan() as watcher:
            return core.scan(target, planner, watcher), pressed
    finally:
        if normal:
            signal.signal(signal.SIGINT, before)


def scan(target: str = typer.Argument(None, help="A device in your network, such as 192.168.254.20, a machine you "
                                                 "registered, or a network. Without it: the network you are in."),
         plain: bool = PLAIN) -> None:
    """Find the devices in your network and what runs on them, or every open port of one. Uses no AI."""
    look = choose(plain)
    with opened() as core:
        try:
            done, pressed = perform_scan(core, target, NO_MODEL, look)
        except Denied as e:
            fail(refusal(e), REFUSED)
        look.report(report_of(core, done.run.id), f"Saved. To see it again: taoyan show {done.run.id[:8]}")
    if pressed or not done.complete:
        raise typer.Exit(_CTRL_C if pressed else FAILED)
