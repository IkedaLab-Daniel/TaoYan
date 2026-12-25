"""The lab: what `look.py` prints, shown with the crew. It adds faces, colors, movement and what they say, but no facts, and
leaves none out. All text goes through `Text`: what a site, a device or a model wrote is never read as markup."""
from __future__ import annotations

import os
import random
import re
import signal
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager

from rich.box import ROUNDED
from rich.cells import cell_len
from rich.console import Console, ConsoleOptions, ConsoleRenderable, Group, RenderableType, RenderResult
from rich.live import Live
from rich.padding import Padding
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from taoyan.cli.crew import ASLEEP, CHARACTER, CREW, DAISY, DANDELION, TAOYAN, Member, Says
from taoyan.cli.devices import count, devices_of, missing, ports
from taoyan.cli.keyboard import in_front, unseen
from taoyan.cli.look import Look, Report, checked, scanned, starting
from taoyan.scope.models import Check
from taoyan.tools.results import CheckResult, DeviceData, NetworkData, UrlData, plain
from taoyan.tools.run import Run, Watcher

_PER_SECOND = 8             # how often moving lines are drawn
_LOCKED = 0.5               # seconds at most that Ctrl-Z waits for a drawing to be complete
_WAKES = 0.15               # seconds between two that wake up
_SIDE = 2                   # cells left of everything
_NAME = 9                   # cells for a name before a face
_BESIDE = 22                # cells for both, with the flower
_NARROW = 20                # with fewer cells beside them, a text starts below them
_THREE = 79                 # cells for three agents beside each other
_LONGEST_BAR = 30
_NARROWEST = 40             # cells inside a card
_LISTED = 30                # so many open ports of a device in a network get a line each
_LEAST = 2                  # cells of a line, so that every character fits
_FURTHER = 4                # cells that a long fact goes on to the right of its beginning, where no other fact begins
_MAX_PATH = 200
_POINT = re.compile(r"(?:[-*•✓✗]|\d{1,2}[.)]) ")      # of a list
_COMMAND = re.compile(r"(?<=: )(?=(?:taoyan|\.venv/bin/\w+) )")
_MARKS = {"✓": "green", "-": "yellow", "✗": "red"}
_BEGINS = {Check.dns_lookup: "Looking up its DNS records", Check.url_recon: "Opening the home page",
           Check.osint_recon: "Looking up its registration", Check.subdomain_enum: "Looking for names below it"}
# The scientist, with room for the eyes and the flower at the ear, and a flask.
_SCENE = ((" ∧,,,∧{flower}    ", "┬─┬"), ("( {eyes[0]}ω{eyes[1]} )    ", "│°│"), ("/  v  \\づ ", "╱ o ╲"),
          ("|__:__|  ", "╱▄▄▄▄▄╲"))
# The flask of a scan: what is around the inside of each row, and how wide that is.
_FLASK = (("   │", 3, "│   "), ("   │", 3, "│   "), ("  ╱", 5, "╲  "), (" ╱", 7, "╲ "),
          ("╱", 9, "╲"))
_FLASK_WIDTH = 11


class Lab(Look):
    character = CHARACTER

    def __init__(self, console: Console, sleep: Callable[[float], None] = time.sleep,
                 choose: Callable[[Sequence[str]], str] = random.choice) -> None:
        self._console = console
        self._sleep = sleep
        self._choose = choose
        self._last: dict[Says, str] = {}        # the line of each that was said last
        self._doing = ""            # what the moving line says

    def welcome(self) -> str:
        awake: list[Member] = []
        with self._moving(lambda: self._boot(awake), auto_refresh=False) as live:
            live.refresh()
            for who in (TAOYAN, *CREW):
                if who.awake:
                    self._sleep(_WAKES)
                    awake.append(who)
                    live.refresh()
        self._console.print(Text("\n   Messages and results go to Groq.\n"
                                 "   /help shows what you can ask, /quit ends the chat.\n"))
        return self.speak(TAOYAN, TAOYAN.begins)

    def bye(self) -> None:
        self._console.print()
        self.speak(TAOYAN, TAOYAN.ends)

    def say(self, lines: list[str], sorry: bool = False, remark: str = "") -> None:
        self._console.print()
        self._print(TAOYAN, TAOYAN.trouble if sorry else TAOYAN.glad, lines, remark)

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
            self.tell(DANDELION, result, checked(result))
        run.on_check = begins
        self._console.print()
        self.speak(DANDELION, DANDELION.begins)
        with self._working(DANDELION):
            yield ended

    def returned(self, run: Run, complete: bool) -> None:
        if complete and any(r.status == "ok" and isinstance(r.data, UrlData) for r in run.results):
            self.speak(DANDELION, DANDELION.ends)

    def asked(self, used: int, allowed: int) -> None:
        self._print(DANDELION, DANDELION.calm, [f"requests to Groq: {used} of {allowed}"])

    @contextmanager
    def scan(self) -> Iterator[Watcher]:
        experiment = Experiment(self)
        self._console.print()
        with self._moving(experiment.draw, transient=True):
            yield experiment

    def report(self, report: Report, saved: str | None = None) -> None:
        self._console.print()
        self._console.print(Padding(_card(report), (0, 0, 0, _SIDE)))
        if saved:
            self._console.print()
            lines = rows(self._console, saved, self._console.width - _SIDE)
            self._console.print(Trimmed(Padding(Group(*lines), (0, 0, 0, _SIDE))))

    # --- drawing ---

    @contextmanager
    def _moving(self, draw: Callable[[], RenderableType], **kw: bool) -> Iterator[Live]:
        """Shows what `draw` gives, again and again. Nothing may be asked meanwhile."""
        live = Moving(get_renderable=lambda: Trimmed(draw()), console=self._console, refresh_per_second=_PER_SECOND, **kw)
        try:
            with unseen() as live.hide, live.stoppable(), live:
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

    def speak(self, who: Member, says: Says | None) -> str:
        """One of these lines, which is returned. It is another one than the last time, if there are several."""
        if says is None or not says.lines:
            return ""
        line = self._choose([line for line in says.lines if line != self._last.get(says)] or says.lines)
        self._last[says] = line
        self._print(who, says.face, [line])
        return line

    def _print(self, who: Member, face: str, lines: Sequence[str], remark: str = "") -> None:
        self._console.print(Trimmed(self._line(who, face, lines, self._console.width, remark)))

    def _line(self, who: Member, face: str, lines: Sequence[str], width: int, remark: str = "") -> RenderableType:
        """Name, face and text, and a remark in the color of `who`. Further lines start below the text, so that they cannot
        look like someone else's."""
        name = Text.assemble(" " * _SIDE, (f"{who.flower} {who.name:<{_NAME}} ", f"bold {who.color}"), (face, who.color))
        is_narrow = width < _BESIDE + _NARROW
        width -= 0 if is_narrow else _BESIDE
        said = [row for line in lines for row in rows(self._console, line, width)]
        for row in rows(self._console, remark, width) if remark else ():
            row.stylize(who.color)
            said.append(row)
        if is_narrow:
            return Group(name, *said)
        grid = Table.grid()
        grid.add_column(width=_BESIDE, no_wrap=True)
        grid.add_column(width=width, overflow="fold")
        grid.add_row(name, Group(*said))
        return grid

    def _boot(self, awake: Sequence[Member]) -> RenderableType:
        eyes = "^^" if TAOYAN in awake else "--"
        scene = Text("\n").join(Text.assemble((left.format(eyes=eyes, flower=TAOYAN.flower), TAOYAN.color),
                                              (right, DANDELION.color)) for left, right in _SCENE)
        top = Table.grid(padding=(0, 4, 0, 0))
        top.add_row(scene, Text.assemble("\n", ("T A O Y A N   L A B", f"bold {TAOYAN.color}"),
                                         "\nRecon for sites, machines and networks you own."))
        crew = Table.grid(padding=(0, 3, 0, 0))
        below = 2 if self._console.width >= _THREE else 3
        columns = [CREW[i:i + below] for i in range(0, len(CREW), below)]
        for beside in zip(*columns):
            crew.add_row(*(_badge(who, who in awake, max(len(other.name) for other in column))
                           for who, column in zip(beside, columns)))
        return Padding(Group(Text(), top, Text(), crew), (0, 0, 0, _SIDE + 1))


class Moving(Live):
    """Lines that move only while this program has the terminal. After Ctrl-Z, and in the background, the shell has it."""

    def __init__(self, **kw: object) -> None:
        super().__init__(**kw)
        self.hide: Callable[[bool], None] = lambda hidden: None     # what is typed
        self._away = False
        try:
            self._terminal = self.console.file.fileno()
        except OSError:         # not a real one
            self._terminal = None

    def refresh(self) -> None:
        with self._lock:
            if self._terminal is None or in_front(self._terminal):
                if self._away:
                    self._away = False
                    self.hide(True)
                    self.console.show_cursor(False)
                super().refresh()
            else:
                self._leave()

    def process_renderables(self, renderables: list[ConsoleRenderable]) -> list[ConsoleRenderable]:
        return renderables if self._away else super().process_renderables(renderables)

    def _leave(self) -> None:
        """Forget what was drawn: other lines are below it now."""
        self._away, self._live_render._shape = True, None

    @contextmanager
    def stoppable(self) -> Iterator[None]:
        """Ctrl-Z removes the moving lines before it stops the program."""
        ours = threading.current_thread() is threading.main_thread() and signal.getsignal(signal.SIGTSTP) is signal.SIG_DFL
        if not ours or self._terminal is None:
            yield
            return
        signal.signal(signal.SIGTSTP, self._stop)
        try:
            yield
        finally:
            signal.signal(signal.SIGTSTP, signal.SIG_DFL)

    def _stop(self, *_: object) -> None:
        # The program was interrupted anywhere, maybe while it draws. So this does not wait without an end, and writes
        # past everything that could be half done.
        locked = self._lock.acquire(timeout=_LOCKED)
        try:
            if not self._away:
                os.write(self._terminal, f"{self._live_render.position_cursor()}\x1b[?25h".encode())
                self._leave()
            self.hide(False)
            signal.signal(signal.SIGTSTP, signal.SIG_DFL)
            signal.raise_signal(signal.SIGTSTP)         # stops here, until the shell lets it go on
            signal.signal(signal.SIGTSTP, self._stop)
        finally:
            if locked:
                self._lock.release()


class Experiment(Watcher):
    """A scan that goes on. Its flask fills with what was really tried."""

    def __init__(self, lab: Lab) -> None:
        self._lab = lab
        self._who, self._doing = DAISY, ""
        self._done, self._total, self._open, self._what = 0, 0, 0, ""
        self._left: list[str] = []          # the devices of a network that were not looked at yet
        self._fine = True                   # until something is refused or fails

    def started(self, name: str) -> None:
        self._who, self._doing = DANDELION if "/" in name else DAISY, starting(name)
        self._lab.speak(self._who, self._who.begins)

    def progress(self, done: int, total: int, found: int) -> None:
        self._done, self._total, self._open = done, total, found
        if done == total and found:
            self._doing = "Asking the open ports what they are"

    def found(self, result: CheckResult) -> None:
        d = result.data
        self._fine = self._fine and result.status == "ok"
        self._lab.tell(self._who, result, scanned(result))
        if isinstance(d, NetworkData):
            self._who, self._left = DAISY, [x.address for x in d.devices]
            self._total, self._what = len(d.devices), " device" if len(d.devices) == 1 else " devices"
            if self._left and self._fine:
                self._lab.speak(DAISY, DAISY.begins)
        elif self._left:                    # also a device that could not be looked at
            self._left.pop(0)
            self._done += 1
            self._open += len(d.ports) + d.more if isinstance(d, DeviceData) else 0
        if self._left:
            self._doing = f"Looking at {self._left[0]}"
        elif self._fine and isinstance(d, DeviceData):
            self._lab.speak(DAISY, DAISY.ends)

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


class Card:
    """A result in a frame, as wide as what is in it. The lines of `blocks` are text, or drawn already."""

    def __init__(self, name: str, blocks: Sequence[Sequence[str | RenderableType]], left: str, right: str,
                 color: str) -> None:
        self._name, self._blocks, self._left, self._right, self._color = name, blocks, left, right, color

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        room = options.max_width - 4            # the frame, and a space at each side
        blocks = [block for block in self._blocks if block]
        title = Text.assemble("SPECIMEN ", (self._name, "bold"))
        if title.cell_len > room - 2:
            title, blocks = Text("SPECIMEN"), [[self._name], *blocks]
        lines = [line for i, block in enumerate(blocks) for line in ([""] if i else []) + [*block]]
        body = Group(*(part for line in lines for part in
                       (rows(console, line, room, _FURTHER) if isinstance(line, str) else [line])))
        ends = cell_len(self._left) + cell_len(self._right) + 4         # with the spaces around them
        wide = min(max(console.measure(body, options=options.update(width=room)).maximum, title.cell_len + 2, ends + 2,
                       _NARROWEST), room)
        foot = Text.assemble(self._left, " ", ("─" * (wide - ends), self._color), " ", self._right)
        yield Panel(body, ROUNDED, title=title, title_align="left", subtitle=foot, subtitle_align="left",
                    width=wide + 4, padding=(0, 1), border_style=self._color)


class Trimmed:
    """`inside` without spaces at the ends of its lines. They would wrap when the window is made smaller."""

    def __init__(self, inside: RenderableType) -> None:
        self._inside = inside

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        for line in console.render_lines(self._inside, options, pad=False):
            text = Text.assemble(*((part.text, part.style or "") for part in line))
            text.rstrip()
            yield text


def _card(report: Report) -> Card:
    """The words are those of the plain lines."""
    network, devices = devices_of(report.devices)
    name, left = report.name, count(report.checks, "check")
    if network is not None:
        left = count(len(devices), "device")
    elif devices:
        _, label, d = devices[0]
        name += f"  {label}" if label else ""
        left = f"{len(d.ports) + d.more:,} open of {d.tried:,}"
    found = [_network(devices)] if network is not None else [line for _, _, d in devices for line in _device(d)]
    return Card(name, [report.head, found, *([note] for note in missing(report.devices)), *report.blocks], left,
                f"filed: {report.id[:8]}", (DAISY if devices else DANDELION).color)


def _device(d: DeviceData) -> list[str | RenderableType]:
    if not d.ports:
        return [ports(d)]
    grid = _columns(2, 3)
    for p in d.ports:
        grid.add_row(Text(str(p.port)), Text(p.what()), Text(p.about()))
    return [grid, *([f"and {count(d.more, 'more open port')}"] if d.more else [])]


def _network(devices: Sequence[tuple[str, str, DeviceData | None]]) -> RenderableType:
    named = any(label for _, label, _ in devices)
    grid = _columns(2, 3 if named else 2)
    for address, label, d in devices:
        grid.add_row(Text(address), *([Text(label)] if named else []), _open(d))
    return grid


def _open(d: DeviceData | None) -> RenderableType:
    """The open ports of one device in a network."""
    if d is None or d.more or not 0 < len(d.ports) <= _LISTED:
        return Text(ports(d))
    grid = _columns(1, 2)
    for p in d.ports:
        number, _, rest = p.line().partition(" ")
        grid.add_row(Text(number), Text(rest))
    return grid


def _columns(between: int, number: int) -> Table:
    """A table without lines. Its first column is never broken."""
    grid = Table.grid(padding=(0, between, 0, 0))
    grid.add_column(no_wrap=True)
    for _ in range(number - 1):
        grid.add_column(overflow="fold")
    return grid


def _badge(who: Member, awake: bool, wide: int) -> Text:
    name = f"{who.flower} {who.name:<{wide}} "
    if awake:
        return Text.assemble((name, f"bold {who.color}"), (who.calm, who.color), " awake")
    return Text(name + ASLEEP, "dim")


def rows(console: Console, line: str, width: int, further: int = 0) -> list[Text]:
    """One line of text. If it is too long, it goes on below itself, `further` to the right than it began, or below the
    text of its point. A command at its end then gets a line of its own, so that it can be copied."""
    text = line.lstrip(" ")
    left = min(len(line) - len(text), width // 3)
    if point := _POINT.match(text):
        further = len(point[0])
    parts = [Text(part) for part in (_COMMAND.split(text, 1) if left + cell_len(text) > width else [text])]
    if text[:1] in _MARKS and text[1:3] == " [":
        parts[0].stylize(_MARKS[text[0]], 0, 1)
    first, *others = parts[0].wrap(console, max(width - left, _LEAST))
    if others:                          # there is less room for them
        rest = parts[0][len(first):]
        parts[0] = rest[len(rest) - len(rest.plain.lstrip()):]
    others = [line for part in parts[0 if others else 1:] for line in part.wrap(console, max(width - left - further, _LEAST))]
    return [Text(" " * left) + first, *(Text(" " * (left + further)) + other for other in others)]
