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

from taoyan.cli.crew import ASLEEP, CREW, TAOYAN, XUN, Member
from taoyan.cli.keyboard import unseen
from taoyan.cli.look import Look, checked
from taoyan.scope.models import Check
from taoyan.tools.results import CheckResult, plain
from taoyan.tools.run import Run

_PER_SECOND = 8             # how often moving lines are drawn
_WAKES = 0.15               # seconds between two that wake up
_SIDE = 2                   # cells left of everything
_BESIDE = 22                # cells for a name and a face
_THREE = 76                 # cells for three agents beside each other
_MAX_PATH = 200
_COMMAND = re.compile(r"(?<=: )(?=(?:taoyan|\.venv/bin/\w+) )")
_MARKS = {"✓": "green", "-": "yellow", "✗": "red"}
_BEGINS = {Check.dns_lookup: "Looking up its DNS records", Check.url_recon: "Opening the home page",
           Check.osint_recon: "Looking up its registration", Check.subdomain_enum: "Looking for names below it"}
# The scientist, with room for the eyes, and a flask.
_SCENE = ((" ∧,,,∧     ", "┬─┬"), ("( {eyes[0]}ω{eyes[1]} )    ", "│°│"), ("/  v  \\づ ", "╱ o ╲"),
          ("|__:__|  ", "╱▄▄▄▄▄╲"))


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
            self._print(XUN, XUN.glad if result.status == "ok" else XUN.trouble, [checked(result)])
        run.on_check = begins
        self._console.print()
        with self._working(XUN):
            yield ended

    def asked(self, used: int, allowed: int) -> None:
        self._print(XUN, XUN.calm, [f"requests to Groq: {used} of {allowed}"])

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
            return Group(*above, self._line(who, self._face(who), [self._doing + "." * (self._beat() % 4)]))
        with self._moving(draw, transient=True):
            yield

    def _beat(self) -> int:
        return int(self._console.get_time() * 3)

    def _face(self, who: Member) -> str:
        return who.works[self._beat() // 2 % len(who.works)]

    def _print(self, who: Member, face: str, lines: Sequence[str]) -> None:
        self._console.print(Trimmed(self._line(who, face, lines)))

    def _line(self, who: Member, face: str, lines: Sequence[str]) -> RenderableType:
        """Name, face and text. Further lines start below the text, so that they cannot look like someone else's."""
        width = max(self._console.width - _BESIDE, 1)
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
