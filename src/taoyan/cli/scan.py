"""`taoyan scan`."""
from __future__ import annotations

import signal
import time

import typer

from taoyan.cli.common import FAILED, REFUSED, fail, opened, refusal
from taoyan.cli.devices import count
from taoyan.cli.recon import MARKS
from taoyan.cli.show import render_run
from taoyan.scope.models import Denied
from taoyan.scope.site import LOCALHOST
from taoyan.tools.results import CheckResult, DeviceData, NetworkData
from taoyan.tools.run import NO_MODEL, Core, Scanned, Watcher

_EVERY = 10.0               # seconds between two lines about the progress
_CTRL_C = 130               # the exit code that shells use for it


class Shown(Watcher):
    """Tells on the screen how a scan goes on."""

    def __init__(self) -> None:
        self._told = 0.0

    def started(self, name: str) -> None:
        self._told = time.monotonic()
        silent = "" if name == LOCALHOST else " If its firewall keeps silent, this takes up to 6 minutes."
        typer.echo(f"Looking for devices in {name}" if "/" in name else f"Looking at every port of {name}.{silent}")

    def progress(self, done: int, total: int) -> None:
        if time.monotonic() - self._told >= _EVERY:
            self._told = time.monotonic()
            typer.echo(f"  {done:,} of {total:,} ports")

    def found(self, result: CheckResult) -> None:
        d = result.data
        what = (count(len(d.devices), "device") if isinstance(d, NetworkData) else
                f"{d.address}: {count(len(d.ports) + d.more, 'open port')}" if isinstance(d, DeviceData) else "")
        typer.echo("  ".join([f"{MARKS[result.status]} [{result.number}] {what}".rstrip(),
                              *([result.detail] if result.detail else [])]))


def perform_scan(core: Core, target: str | None, planner: str) -> tuple[Scanned, bool]:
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
        return core.scan(target, planner, Shown()), pressed
    finally:
        if normal:
            signal.signal(signal.SIGINT, before)


def scan(target: str = typer.Argument(None, help="A device in your network, such as 192.168.254.20, a machine you "
                                                 "registered, or a network. Without it: the network you are in.")) -> None:
    """Find the devices in your network and what runs on them, or every open port of one. Uses no AI."""
    with opened() as core:
        try:
            done, pressed = perform_scan(core, target, NO_MODEL)
        except Denied as e:
            fail(refusal(e), REFUSED)
        typer.echo(f"\n{render_run(core, done.run.id)}\n\nSaved. To see it again: taoyan show {done.run.id[:8]}")
    if pressed or not done.complete:
        raise typer.Exit(_CTRL_C if pressed else FAILED)
