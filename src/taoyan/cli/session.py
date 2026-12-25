"""One open chat: asks the front model what to do with a message, checks its answer and carries it out."""
from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlsplit

import typer

from taoyan.agents.taoyan.front import AFTER_STEP, EFFORT, Chat, Move, decide, impossible, not_shown
from taoyan.agents.taoyan.orders import asked_pages, order
from taoyan.agents.taoyan.targets import asks_for_scan, named_last, scan_target, typed_target, why_no_scan, why_not
from taoyan.cli.common import fail, opened, recent_runs, refusal
from taoyan.cli.look import Look, Report
from taoyan.cli.recon import PLANNER, Performed, perform
from taoyan.cli.scan import perform_scan
from taoyan.cli.show import browser_notes, closed_notes, debug_notes, report_of, summary_lines
from taoyan.cli.target import is_yes, register_local, register_network
from taoyan.llm.provider import Model, ModelUnavailable
from taoyan.scope.models import Denied
from taoyan.scope.site import Site, as_network, is_local
from taoyan.store.db import RunRow
from taoyan.tools.results import UrlData, plain
from taoyan.tools.run import Core

_RUNS = 5
_CHOICES = 4
_DECISIONS = 4              # of the model for one message
_GOAL, _GOAL_MESSAGES = 300, 3
_MAX_LINES, _MAX_LINE = 60, 2000


class _Impossible(Exception):
    """A step that cannot be done. The text is for the owner."""

    def __init__(self, text: str, sorry: bool = True) -> None:
        super().__init__(text)
        self.sorry = sorry


@dataclass(frozen=True)
class _Step:
    """What a move does. Two that are equal do the same."""
    action: str
    name: str                   # of the run, the site or the device. Empty for the network that this computer is in
    site: Site | None = field(default=None, compare=False)


class Session:
    def __init__(self, model: Model, look: Look) -> None:
        self._model = model
        self._look = look
        self._chat = Chat()

    def answer(self, message: str) -> None:
        """Do what one message asks for. Whatever goes wrong is said, and the chat can go on."""
        self._chat.messages.append(("owner", message))
        try:
            self._act(message)
        except ModelUnavailable as e:
            typer.echo(f"No answer: {e}. Try again later. Without a model: taoyan recon NAME --no-ai")
        except KeyboardInterrupt:
            typer.echo("\nStopped. What was found so far is saved: taoyan runs")
            self._note("The owner stopped this.")
        except (typer.Exit, typer.Abort):       # the reason is already on the screen
            self._note("This was not done.")

    def _act(self, message: str) -> None:
        """Decide and act until the message is answered. A clear order needs no decision. After each step the model sees
        what it brought, and decides again."""
        rows = recent_runs(_RUNS)
        listed = [f"{r.hostname}, {r.started_at:%Y-%m-%d %H:%M}, {r.status}" for r in rows]
        move, hint, kept, sent_back = order(message), "", None, False
        left, done = _DECISIONS, []
        while True:
            if move is None:
                left -= 1
                move, kept = self._decide(listed, left == 0, hint, kept), None
            if move is None:
                self._say("That is what I found so far." if done else
                          "I did not get that. Can you say it in other words?", sorry=not done)
                return
            if move.action == "reply":
                # The last decision can only be a reply, so there is no use in asking for a step then.
                pages = self._not_opened(message) if left > 1 and not sent_back else []
                if not pages:
                    self._say(move.text)
                    return
                move, hint, kept, sent_back = None, not_shown(pages), move, True
                continue
            try:
                step = self._step(move, rows)
            except _Impossible as e:
                if not done:
                    self._say(str(e), e.sorry)
                    return
                move, hint, left = None, impossible(str(e)), 1
                continue
            if step in done:            # it goes round in circles
                move, hint, left = None, "", 1
                continue
            done.append(step)
            if step.action == "open_run":
                self._open(next(r for r in rows if r.id == step.name))
            elif step.action == "scan":
                # In a question about an earlier scan the word is no order for another.
                self._scan(step.name, asks_for_scan(message) and all(s.action != "open_run" for s in done))
            elif not self._recon(step.site, message) or not self._more(message, done):
                return                  # the summary is the answer
            move, hint = None, AFTER_STEP if left > 1 else ""

    def _step(self, move: Move, rows: list[RunRow]) -> _Step:
        """What `move` does, or why that is not possible."""
        typed = self._chat.typed()
        if move.action == "open_run":
            return _Step("open_run", rows[move.run - 1].id)
        if move.action == "scan":
            if reason := why_no_scan(move.target, typed):
                raise _Impossible(f"I cannot scan that: {reason}. Give me the address of one device, such as "
                                  "192.168.254.20, or ask for your whole network.")
            target = scan_target(move.target, typed)
            if target is None:
                raise _Impossible("I only scan a device whose address you typed yourself, such as 192.168.254.20.")
            return _Step("scan", target)
        # Without a target, the one that the owner named last is meant, never an older one in its place.
        wanted, *others = [move.target] if move.target else named_last(typed) or [self._chat.about]
        if others:
            raise _Impossible(f"Which one do you mean: {' or '.join([wanted, *others][:_CHOICES])}?", sorry=False)
        site = typed_target(wanted, typed)
        if site is not None:
            return _Step("recon", str(site), site)
        if reason := why_not(wanted, typed):
            raise _Impossible(f"I cannot look at that target: {reason}.")
        raise _Impossible("I only look at a target that you typed yourself, with its port. Type it in one message, such as "
                          "localhost:8000.")

    def _not_opened(self, message: str) -> list[str]:
        """The pages that the owner asks for in this message and that the results do not show."""
        named = named_last(self._chat.typed())
        if not named:               # there is nothing to open them at
            return []
        there = typed_target(named[0], self._chat.typed()) if named_last([message]) else None
        opened = set() if there and str(there) != self._chat.about else {
            urlsplit(page.url).path for r in self._chat.results if isinstance(r.data, UrlData) for page in r.data.pages}
        return [path for path in asked_pages([message]) if path not in opened]

    def _more(self, message: str, done: list[_Step]) -> bool:
        """Whether the message asks for a scan too, or names another target that nothing was done with."""
        if asks_for_scan(message) and all(step.action != "scan" for step in done):
            return True
        seen = {step.name for step in done} | {step.site.name for step in done if step.site}
        sites = [typed_target(word, [message]) for word in named_last([message])]
        return any(site is not None and str(site) not in seen for site in sites)

    def _recon(self, site: Site, message: str) -> bool:
        """False if nothing was done, and the owner knows why."""
        with opened(create=site.local) as core:
            if not core.registry.entries(site.name):    # with one that does not count here and now, the gate says why
                if not site.local:
                    self._say(f"{site.name} is not registered. If it is yours, register it in another terminal: "
                              f"taoyan target add {site.name}", sorry=True)
                    return False
                register_local(core, site.name)
            try:
                done = perform(core, site.typed, self._model.fresh(), self._look, goal=self._goal(message),
                               pages=asked_pages(self._chat.typed()))
            except Denied as e:
                fail(refusal(e))
            self._look.report(_report(core, done), f"Saved. To see everything: taoyan show {done.run.id[:8]}")
        self._chat.about, self._chat.results = str(site), done.run.results
        points = " ".join(p.text for p in done.summary.points) if done.summary else "There is no summary."
        self._note(f"The recon of {site} is done. {points}")
        return True

    def _scan(self, target: str, asked: bool) -> None:
        """Scan a device that the owner typed, or without one their network. Neither the model nor a website can start it:
        the owner asked for it in this message, or says yes to it now."""
        with opened(create=True) as core:
            try:
                name = target or core.here()
                if as_network(name) and not core.covered(name):
                    register_network(core, name)
                    asked = True
                elif is_local(name) and not core.registry.entries(name):    # as for a recon
                    register_local(core, name)
                    asked = True
                if not asked and not is_yes(f"Scan {name} now?"):
                    fail("Nothing was scanned.")
                done, pressed = perform_scan(core, name, PLANNER, self._look)
            except Denied as e:
                fail(refusal(e))
        self._look.report(Report(done.run.id, name, [], [r.data for r in done.run.results if r.data is not None],
                                 [[f"Note: {done.note}"]] if done.note else [], len(done.run.results)),
                          f"Saved. To see it again: taoyan show {done.run.id[:8]}")
        self._chat.about, self._chat.results = name, done.run.results
        if pressed:
            raise KeyboardInterrupt
        self._note(f"The scan of {name} is done.")

    def _open(self, row: RunRow) -> None:
        with opened() as core:
            self._chat.about, self._chat.results = row.hostname, core.saved_results(row.id)
        typer.echo(f"  Opened the run of {row.hostname} from {row.started_at:%Y-%m-%d %H:%M}.")

    def _goal(self, message: str) -> str:
        """The owner's words: this message, and the ones before it as far as there is room."""
        goal = message
        for earlier in self._chat.typed()[-_GOAL_MESSAGES:-1][::-1]:
            if len(earlier) + len(goal) + 3 > _GOAL:
                break
            goal = f"{earlier} / {goal}"
        return goal

    def _decide(self, runs: list[str], only_reply: bool, hint: str, kept: Move | None) -> Move | None:
        """The model's decision. `kept` is a reply that it was asked to think over: that is better than none."""
        try:
            with self._look.thinking():
                return decide(self._model.fresh(EFFORT), self._chat, runs, only_reply, hint) or kept
        except ModelUnavailable:
            if kept is None:
                raise
            return kept

    def _say(self, text: str, sorry: bool = False) -> None:
        self._look.say([plain(line, _MAX_LINE) for line in text.strip().splitlines()[:_MAX_LINES]], sorry)
        self._note(text)

    def _note(self, text: str) -> None:
        self._chat.messages.append(("taoyan", text))


def _report(core: Core, done: Performed) -> Report:
    """The answer first, and then the forms. Without a summary, everything that was found."""
    if done.summary is None:
        return report_of(core, done.run.id)
    data = [r.data for r in done.run.results]
    forms = [f"  {urlsplit(page.url).path}: {form.line()}" for d in data if isinstance(d, UrlData)
             for page in d.pages for form in page.forms]
    return Report(done.run.id, str(done.run.site), [], [], [
        summary_lines(done.summary),
        ["Forms found:", *dict.fromkeys(forms)] if forms else ["No forms on the pages that were opened."],
        [*debug_notes(data), *closed_notes(data), *browser_notes(data)],
        [f"Note: {done.note}"] if done.note else []], len(data))
