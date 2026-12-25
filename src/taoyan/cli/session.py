"""One open chat: asks the front model what to do with a message, checks its answer and carries it out."""
from __future__ import annotations

from urllib.parse import urlsplit

import typer

from taoyan.agents.taoyan.front import Chat, Move, decide
from taoyan.agents.taoyan.targets import asks_for_scan, named_last, scan_target, typed_target, why_no_scan, why_not
from taoyan.cli.common import fail, opened, recent_runs, refusal
from taoyan.cli.look import Look, Report
from taoyan.cli.recon import PLANNER, Performed, perform
from taoyan.cli.scan import perform_scan
from taoyan.cli.show import browser_notes, closed_notes, report_of, summary_lines
from taoyan.cli.target import is_yes, register_local, register_network
from taoyan.llm.provider import Model, ModelUnavailable
from taoyan.scope.models import Denied
from taoyan.scope.site import Site, as_network, is_local
from taoyan.store.db import RunRow
from taoyan.tools.results import UrlData, plain
from taoyan.tools.run import Core

_RUNS = 5
_CHOICES = 4
_GOAL, _GOAL_MESSAGES = 300, 3
_MAX_LINES, _MAX_LINE = 60, 2000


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
        rows = recent_runs(_RUNS)
        listed = [f"{r.hostname}, {r.started_at:%Y-%m-%d %H:%M}, {r.status}" for r in rows]
        move = self._decide(listed)
        if move is not None and move.action == "open_run":
            self._open(rows[move.run - 1])
            move = self._decide(listed, only_reply=True)
        if move is None:
            self._say("I did not get that. Can you say it in other words?", sorry=True)
        elif move.action == "reply":
            self._say(move.text)
        elif move.action == "scan":
            self._scan(move.target, message)
            move = self._decide(listed, only_reply=True)
            self._say(move.text if move else "That is what the scan found.")
        else:
            # Without a target, the one that the owner named last is meant, never an older one in its place.
            wanted, *others = [move.target] if move.target else named_last(self._chat.typed()) or [self._chat.about]
            site = typed_target(wanted, self._chat.typed())
            if others:
                self._say(f"Which one do you mean: {' or '.join([wanted, *others][:_CHOICES])}?")
            elif site is None and (reason := why_not(wanted, self._chat.typed())):
                self._say(f"I cannot look at that target: {reason}.", sorry=True)
            elif site is None:
                self._say("I only look at a target that you typed yourself, with its port. "
                          "Type it in one message, such as localhost:8000.", sorry=True)
            else:
                self._recon(site, message)

    def _recon(self, site: Site, message: str) -> None:
        with opened(create=site.local) as core:
            if not core.registry.entries(site.name):    # with one that does not count here and now, the gate says why
                if not site.local:
                    self._say(f"{site.name} is not registered. If it is yours, register it in another terminal: "
                              f"taoyan target add {site.name}", sorry=True)
                    return
                register_local(core, site.name)
            try:
                done = perform(core, site.typed, self._model.fresh(), self._look, goal=self._goal(message))
            except Denied as e:
                fail(refusal(e))
            self._look.report(_report(core, done), f"Saved. To see everything: taoyan show {done.run.id[:8]}")
        self._chat.about, self._chat.results = str(site), done.run.results
        points = " ".join(p.text for p in done.summary.points) if done.summary else "There is no summary."
        self._note(f"The recon of {site} is done. {points}")

    def _scan(self, proposed: str | None, message: str) -> None:
        """Scan the owner's network, or a device that they typed. Neither the model nor a website can start it: the
        owner asked for it in this message, or says yes to it now."""
        if reason := why_no_scan(proposed, self._chat.typed()):
            self._say(f"I cannot scan that: {reason}. Give me the address of one device, such as 192.168.254.20, or "
                      "ask for your whole network.", sorry=True)
            raise typer.Exit
        target = scan_target(proposed, self._chat.typed())
        if target is None:
            self._say("I only scan a device whose address you typed yourself, such as 192.168.254.20.", sorry=True)
            raise typer.Exit
        asked = asks_for_scan(message)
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

    def _goal(self, message: str) -> str:
        """The owner's words: this message, and the ones before it as far as there is room."""
        goal = message
        for earlier in self._chat.typed()[-_GOAL_MESSAGES:-1][::-1]:
            if len(earlier) + len(goal) + 3 > _GOAL:
                break
            goal = f"{earlier} / {goal}"
        return goal

    def _decide(self, runs: list[str], only_reply: bool = False) -> Move | None:
        with self._look.thinking():
            return decide(self._model.fresh(), self._chat, runs, only_reply=only_reply)

    def _say(self, text: str, sorry: bool = False) -> None:
        self._look.say([plain(line, _MAX_LINE) for line in text.strip().splitlines()[:_MAX_LINES]], sorry)
        self._note(text)

    def _note(self, text: str) -> None:
        self._chat.messages.append(("taoyan", text))


def _report(core: Core, done: Performed) -> Report:
    """What the owner asked about first. Without a summary, everything that was found."""
    if done.summary is None:
        return report_of(core, done.run.id)
    data = [r.data for r in done.run.results]
    forms = [f"  {urlsplit(page.url).path}: {form.line()}" for d in data if isinstance(d, UrlData)
             for page in d.pages for form in page.forms]
    return Report(done.run.id, str(done.run.site), [], [], [
        ["Forms found:", *dict.fromkeys(forms)] if forms else ["No forms on the pages that were opened."],
        [*closed_notes(data), *browser_notes(data)], [f"Note: {done.note}"] if done.note else [], summary_lines(done.summary)], len(data))
