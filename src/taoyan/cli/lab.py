"""The lab: what `look.py` prints, shown with the crew. It adds faces, colors and movement, but no facts, and leaves
none out. All text goes through `Text`: what a site, a device or a model wrote is never read as markup."""
from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager

from rich.cells import cell_len
from rich.console import Console, ConsoleOptions, Group, RenderableType, RenderResult
from rich.live import Live
from rich.padding import Padding
from rich.table import Table
from rich.text import Text

from taoyan.cli.crew import ASLEEP, CE, CREW, TAOYAN, XUN, Member
from taoyan.cli.keyboard import unseen
from taoyan.cli.look import Look, checked, scanned, starting
from taoyan.scope.models import Check
from taoyan.tools.results import CheckResult, DeviceData, NetworkData, plain
from taoyan.tools.run import Run, Watcher

_PER_SECOND = 8             # how often moving lines are drawn
_WAKES = 0.15               # seconds between two that wake up
_SIDE = 2                   # cells left of everything
_BESIDE = 22                # cells for a name and a face
_THREE = 76                 # cells for three agents beside each other
_LONGEST_BAR = 30
_MAX_PATH = 200
_COMMAND = re.compile(r"(?<=: )(?=(?:taoyan|\.venv/bin/\w+) )")
_MARKS = {"✓": "green", "-": "yellow", "✗": "red"}
_BEGINS = {Check.dns_lookup: "Looking up its DNS records", Check.url_recon: "Opening the home page",
           Check.osint_recon: "Looking up its registration", Check.subdomain_enum: "Looking for names below it"}
# The scientist, with room for the eyes, and a flask.
_SCENE = ((" ∧,,,∧     ", "┬─┬"), ("( {eyes[0]}ω{eyes[1]} )    ", "│°│"), ("/  v  \\づ ", "╱ o ╲"),
          ("|__:__|  ", "╱▄▄▄▄▄╲"))
# The flask of a scan: what is around the inside of each row, and how wide that is.
_FLASK = (("   │", 3, "│   "), ("   │", 3, "│   "), ("  ╱", 5, "╲  "), (" ╱", 7, "╲ "),
          ("╱", 9, "╲"))
_FLASK_WIDTH = 11


class Lab(Look):
    def __init__(self, console: Console, sleep: Callable[[float], None] = time.sleep) -> None:
        self._console = console
        self._sleep = sleep
        self._doing = ""            # what the moving line says

    def welcome(self) -> None:
        awake: list[Member] = []
        with self._moving(lambda: self._boot(awake), auto_refresh=False) as live:
            live.refresh()
            for who in (TAOYAN, *CREW):
                if who.awake:
                    self._sleep(_WAKES)
                    awake.append(who)
                    live.refresh()
        self._console.print(Text("\n   Messages and results go to Groq.\n"
                                 "   /help shows what you can ask, /quit ends the chat."))

    def say(self, lines: list[str], sorry: bool = False) -> None:
        self._console.print()
        self._print(TAOYAN, TAOYAN.trouble if sorry else TAOYAN.glad, lines)

    @contextmanager
    def thinking(self) -> Iterator[None]:
        with self._working(TAOYAN, above=[Text()]):     # so that the answer comes where this was
            yield

    def wait(self, seconds: float) -> None:
        before, self._doing = self._doing, f"Waiting {seconds:.0f} s for Groq's limit per minute"
        try:
            self._sleep(seconds)
        finally:
            self._doing = before

    @contextmanager
    def recon(self, run: Run, planned: bool) -> Iterator[Callable[[CheckResult], None]]:
        def begins(check: Check, params: dict) -> None:
            self._doing = f"Following {plain(params['path'], _MAX_PATH)}" if "path" in params else _BEGINS[check]

        def ended(result: CheckResult) -> None:
            if planned:
                self._doing = "Thinking"
            self.tell(XUN, result, checked(result))
        run.on_check = begins
        self._console.print()
        with self._working(XUN):
            yield ended

    def asked(self, used: int, allowed: int) -> None:
        self._print(XUN, XUN.calm, [f"requests to Groq: {used} of {allowed}"])

    @contextmanager
    def scan(self) -> Iterator[Watcher]:
        experiment = Experiment(self)
        self._console.print()
        with self._moving(experiment.draw, transient=True):
            yield experiment

    # --- drawing ---

    @contextmanager
    def _moving(self, draw: Callable[[], RenderableType], **kw: bool) -> Iterator[Live]:
        """Shows what `draw` gives, again and again. Nothing may be asked meanwhile."""
        live = Live(get_renderable=lambda: Trimmed(draw()), console=self._console, refresh_per_second=_PER_SECOND, **kw)
        try:
            with unseen(), live:
                yield live
        finally:            # also if Ctrl-C came just while it began or ended
            live.stop()
            self._console.show_cursor(True)

    @contextmanager
    def _working(self, who: Member, above: Sequence[RenderableType] = ()) -> Iterator[None]:
        """A line that says what `who` does, and is gone afterwards."""
        self._doing = "Thinking"
        def draw() -> RenderableType:
            return Group(*above, self.at_work(who, self._doing, self._console.width))
        with self._moving(draw, transient=True):
            yield

    def beat(self) -> int:
        """Counts on while something moves."""
        return int(self._console.get_time() * 3)

    def width(self) -> int:
        return self._console.width

    def at_work(self, who: Member, doing: str, width: int) -> RenderableType:
        dots = "" if doing.endswith(".") else "." * (self.beat() % 4)
        return self._line(who, who.works[self.beat() // 2 % len(who.works)], [doing + dots], width)

    def tell(self, who: Member, result: CheckResult, text: str) -> None:
        """One result, by the agent that got it."""
        self._print(who, who.glad if result.status == "ok" else who.trouble, [text])

    def _print(self, who: Member, face: str, lines: Sequence[str]) -> None:
        self._console.print(Trimmed(self._line(who, face, lines, self._console.width)))

    def _line(self, who: Member, face: str, lines: Sequence[str], width: int) -> RenderableType:
        """Name, face and text. Further lines start below the text, so that they cannot look like someone else's."""
        width = max(width - _BESIDE, 1)
        grid = Table.grid()
        grid.add_column(width=_BESIDE, no_wrap=True)
        grid.add_column(width=width, overflow="fold")
        sign = who.sign + " " * (4 - cell_len(who.sign))
        grid.add_row(Text.assemble(" " * _SIDE, (f"{sign} {who.name:<6} ", f"bold {who.color}"), (face, who.color)),
                     Group(*(row for line in lines for row in rows(line, width))))
        return grid

    def _boot(self, awake: Sequence[Member]) -> RenderableType:
        eyes = "^^" if TAOYAN in awake else "--"
        scene = Text("\n").join(Text.assemble((left.format(eyes=eyes), TAOYAN.color), (right, XUN.color))
                                for left, right in _SCENE)
        top = Table.grid(padding=(0, 4, 0, 0))
        top.add_row(scene, Text.assemble("\n", (f"{TAOYAN.sign}  T A O Y A N   L A B", f"bold {TAOYAN.color}"),
                                         "\nRecon for sites, machines and networks you own."))
        crew = Table.grid(padding=(0, 5, 0, 0))
        below = 2 if self._console.width >= _THREE else 3
        for i in range(below):
            crew.add_row(*(_badge(who, who in awake) for who in CREW[i::below]))
        return Padding(Group(Text(), top, Text(), crew), (0, 0, 0, _SIDE + 1))


class Experiment(Watcher):
    """A scan that goes on. Its flask fills with what was really tried."""

    def __init__(self, lab: Lab) -> None:
        self._lab = lab
        self._who, self._doing = CE, ""
        self._done, self._total, self._open, self._what = 0, 0, 0, ""
        self._left: list[str] = []          # the devices of a network that were not looked at yet

    def started(self, name: str) -> None:
        self._who, self._doing = XUN if "/" in name else CE, starting(name)

    def progress(self, done: int, total: int, found: int) -> None:
        self._done, self._total, self._open = done, total, found
        if done == total and found:
            self._doing = "Asking the open ports what they are"

    def found(self, result: CheckResult) -> None:
        d = result.data
        self._lab.tell(self._who, result, scanned(result))
        if isinstance(d, NetworkData):
            self._who, self._left = CE, [x.address for x in d.devices]
            self._total, self._what = len(d.devices), " device" if len(d.devices) == 1 else " devices"
        elif isinstance(d, DeviceData) and self._left:
            self._left.pop(0)
            self._done, self._open = self._done + 1, self._open + len(d.ports) + d.more
        if self._left:
            self._doing = f"Looking at {self._left[0]}"

    def draw(self) -> RenderableType:
        if not self._doing:                 # the scope check still decides whether there is a scan
            return Text()
        level = self._done / self._total if self._total else 0
        width = self._lab.width() - _SIDE - _FLASK_WIDTH - 1
        beside = [Text(), self._lab.at_work(self._who, self._doing, width)]
        if self._total:
            beside += [Text(), self._bar(level, width - 2 * _SIDE)]
        grid = Table.grid()
        grid.add_column(width=_FLASK_WIDTH + _SIDE + 1)
        grid.add_column()
        grid.add_row(Padding(flask(level, self._lab.beat(), self._who.color), (0, 0, 0, _SIDE)), Group(*beside))
        return grid

    def _bar(self, level: float, width: int) -> Text:
        total = f"{self._total:,}"
        numbers = f"{self._done:>{len(total)},} / {total}{self._what}   {self._open:,} open"
        # As long as it can be, and always the same: the numbers beside it get longer.
        cells = max(min(width - 2 * len(total) - len(self._what) - 18, _LONGEST_BAR), 1)
        full = int(level * cells)
        return Text.assemble(" " * _SIDE + "[", ("█" * full, self._who.color), ("░" * (cells - full), "dim"),
                             "]  " + numbers)


def flask(level: float, beat: int, color: str) -> Text:
    """A flask that is filled up to `level`, from 0 to 1. Its surface rises by an eighth of a row at a time."""
    filled = int(level * 8 * len(_FLASK))
    lines = ["   ┬───┬   "]
    for i, (left, width, right) in enumerate(_FLASK):
        above = len(_FLASK) - 1 - i         # rows below this one
        eighths = min(max(filled - 8 * above, 0), 8)
        inside = " ▁▂▃▄▅▆▇█"[eighths] * width
        if filled and not eighths and (beat + i) % 2:
            at = (beat * 2 + i * 3) % width
            inside = inside[:at] + "°o"[(beat + i) // 2 % 2] + inside[at + 1:]
        lines.append(left + inside + right)
    return Text("\n".join([*lines, "╰─────────╯"]), color)


class Trimmed:
    """`inside` without spaces at the ends of its lines. They would wrap when the window is made smaller."""

    def __init__(self, inside: RenderableType) -> None:
        self._inside = inside

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        for line in console.render_lines(self._inside, options, pad=False):
            text = Text.assemble(*((part.text, part.style or "") for part in line))
            text.rstrip()
            yield text


def _badge(who: Member, awake: bool) -> Text:
    name = f"{who.sign} {who.name:<5} "
    if awake:
        return Text.assemble((name, f"bold {who.color}"), (who.calm, who.color), " awake")
    return Text(name + ASLEEP, "dim")


def rows(line: str, width: int) -> list[RenderableType]:
    """One line of text. If it is too long, it goes on below itself, as far to the right as it began. A command at its
    end then gets a line of its own, so that it can be copied."""
    text = line.lstrip(" ")
    left = min(len(line) - len(text), width // 3)
    parts = _COMMAND.split(text, 1) if left + cell_len(text) > width else [text]
    shown = [Text(part) for part in parts]
    if text[:1] in _MARKS and text[1:3] == " [":
        shown[0].stylize(_MARKS[text[0]], 0, 1)
    return [Padding(part, (0, 0, 0, left)) for part in shown]
