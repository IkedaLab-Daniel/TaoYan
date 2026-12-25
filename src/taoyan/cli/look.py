"""How everything is shown. `Look` prints plain lines: for a script, a file, `--plain`, and a terminal that cannot show
more. At any other terminal, `Lab` in `lab.py` shows the same with the crew."""
from __future__ import annotations

import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import urlsplit

import typer

from taoyan.cli.devices import count, device_lines
from taoyan.cli.keyboard import in_front
from taoyan.scope.site import LOCALHOST
from taoyan.tools.results import CheckResult, DeviceData, NetworkData, UrlData
from taoyan.tools.run import Run, Watcher

PLAIN = typer.Option(False, "--plain", help="Plain lines, without the lab and its crew.")
_MARKS = {"ok": "✓", "unavailable": "-", "failed": "✗", "refused": "✗"}
_EVERY = 10.0               # seconds between two lines about the progress of a scan
_MIN_WIDTH = 60             # cells that the lab needs


@dataclass(frozen=True)
class Report:
    """What a run found. A block is lines that belong together."""
    id: str
    name: str                                   # the site, machine or network
    head: list[str]                             # when it was and how it ended, and its note. Empty right after it
    devices: list[NetworkData | DeviceData]     # of a scan
    blocks: list[list[str]]
    checks: int = 0


class Look:
    """Prints all that a recon, a scan, a past run and the chat show."""

    character = ""      # what the model is told about TaoYan's character. Without one it makes no remarks

    def welcome(self) -> str:
        """The chat begins. Returns what TaoYan said."""
        typer.echo("Messages and results go to Groq. /help shows what you can ask, /quit ends the chat.")
        return ""

    def bye(self) -> None:
        """The owner has ended the chat."""

    def say(self, lines: list[str], sorry: bool = False, remark: str = "") -> None:
        """TaoYan says something. `sorry` if that is not what the owner hoped for."""
        typer.echo("TaoYan: " + "\n".join(lines))

    @contextmanager
    def thinking(self) -> Iterator[None]:
        """While the model is asked what to do or say."""
        yield

    def wait(self, seconds: float) -> None:
        """Until the model may be asked again."""
        typer.echo(f"  waiting {seconds:.0f} s for Groq's limit per minute")
        time.sleep(seconds)

    @contextmanager
    def recon(self, run: Run, planned: bool) -> Iterator[Callable[[CheckResult], None]]:
        """While a recon runs, `planned` by a model or not. Gives what takes each result."""
        yield lambda result: typer.echo(checked(result))

    def asked(self, used: int, allowed: int) -> None:
        """How often a recon asked the model."""
        typer.echo(f"  requests to Groq: {used} of {allowed}")

    def returned(self, run: Run, complete: bool) -> None:
        """A recon has ended, `complete` or stopped before its end."""

    @contextmanager
    def scan(self) -> Iterator[Watcher]:
        """While a scan runs."""
        yield Shown()

    def report(self, report: Report, saved: str | None = None) -> None:
        """What a run found. `saved` says how to see it again, right after it."""
        head = [f"{report.name}  {report.head[0]}", *report.head[1:]] if report.head else []
        text = "\n\n".join("\n".join(block) for block in (head, device_lines(report.devices), *report.blocks) if block)
        typer.echo(f"\n{text}\n\n{saved}" if saved else text)


class Shown(Watcher):
    """Tells in plain lines how a scan goes on."""

    def __init__(self) -> None:
        self._told = 0.0

    def started(self, name: str) -> None:
        self._told = time.monotonic()
        typer.echo(starting(name))

    def progress(self, done: int, total: int, found: int) -> None:
        if time.monotonic() - self._told >= _EVERY:
            self._told = time.monotonic()
            typer.echo(f"  {done:,} of {total:,} ports")

    def found(self, result: CheckResult) -> None:
        typer.echo(scanned(result))


def choose(plain: bool) -> Look:
    """The look for this command."""
    if plain or not sys.stdout.isatty() or not in_front(sys.stdout.fileno()):
        return Look()
    from rich.console import Console
    console = Console()
    if not console.is_interactive or console.options.ascii_only or console.width < _MIN_WIDTH:
        return Look()
    from taoyan.cli.lab import Lab
    return Lab(console)


# --- the words that every look uses ---


def checked(result: CheckResult) -> str:
    """One check of a recon: `✓ [2] url_recon  /products.php`"""
    path = urlsplit(result.data.pages[0].url).path if isinstance(result.data, UrlData) else "/"
    return "  ".join([f"{_MARKS[result.status]} [{result.number}] {result.check}", *([path] if path != "/" else []),
                      *([result.detail] if result.detail else [])])


def starting(name: str) -> str:
    silent = "" if name == LOCALHOST else " If its firewall keeps silent, this takes up to 6 minutes."
    return f"Looking for devices in {name}" if "/" in name else f"Looking at every port of {name}.{silent}"


def scanned(result: CheckResult) -> str:
    """One step of a scan: `✓ [2] 192.168.254.20: 3 open ports`"""
    d = result.data
    what = (count(len(d.devices), "device") if isinstance(d, NetworkData) else
            f"{d.address}: {count(len(d.ports) + d.more, 'open port')}" if isinstance(d, DeviceData) else "")
    return "  ".join([f"{_MARKS[result.status]} [{result.number}] {what}".rstrip(),
                      *([result.detail] if result.detail else [])])
