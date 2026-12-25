"""One open chat: asks the front model what to do with a message, checks its answer and carries it out."""
from __future__ import annotations

from urllib.parse import urlsplit

import typer

from taoyan.agents.taoyan.front import Chat, decide
from taoyan.agents.taoyan.targets import typed_target, why_not
from taoyan.cli.common import fail, opened, recent_runs, refusal
from taoyan.cli.recon import Performed, perform
from taoyan.cli.show import browser_notes, render_run, summary_lines
from taoyan.cli.target import register_local
from taoyan.llm.provider import Model, ModelUnavailable
from taoyan.scope.models import Denied
from taoyan.scope.site import Site
from taoyan.store.db import RunRow
from taoyan.tools.results import CheckResult, UrlData, load_data, plain
from taoyan.tools.run import Core

_RUNS = 5
_GOAL, _GOAL_MESSAGES = 300, 3
_MAX_LINES, _MAX_LINE = 60, 2000


class Session:
    def __init__(self, model: Model) -> None:
        self._model = model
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
        move = decide(self._model.fresh(), self._chat, listed)
        if move is not None and move.action == "open_run":
            self._open(rows[move.run - 1])
            move = decide(self._model.fresh(), self._chat, listed, only_reply=True)
        if move is None:
            self._say("I did not get that. Can you say it in other words?")
        elif move.action == "reply":
            self._say(move.text)
        else:
            site = typed_target(move.target, self._chat.typed())
            if site is None and (reason := why_not(move.target, self._chat.typed())):
                self._say(f"I cannot look at that target: {reason}.")
            elif site is None:
                self._say("I only look at a target that you typed yourself, with its port. "
                          "Type it in one message, such as localhost:8000.")
            else:
                self._recon(site, message)

    def _recon(self, site: Site, message: str) -> None:
        with opened(create=site.local) as core:
            if core.registry.find(site.name) is None:
                if not site.local:
                    self._say(f"{site.name} is not registered. If it is yours, register it in another terminal: "
                              f"taoyan target add {site.name}")
                    return
                register_local(core, site.name)
            try:
                done = perform(core, site.typed, self._model.fresh(), goal=self._goal(message))
            except Denied as e:
                fail(refusal(e))
            typer.echo(_report(core, done))
        self._chat.about, self._chat.results = str(site), done.run.results
        points = " ".join(p.text for p in done.summary.points) if done.summary else "There is no summary."
        self._note(f"The recon of {site} is done. {points}")

    def _open(self, row: RunRow) -> None:
        with opened() as core:
            saved = core.store.results(row.id)
        self._chat.about = row.hostname
        self._chat.results = [CheckResult(number=r.number, check=r.check, status=r.status, detail=r.detail,
                                          data=load_data(r.data_json) if r.data_json else None) for r in saved]

    def _goal(self, message: str) -> str:
        """The owner's words: this message, and the ones before it as far as there is room."""
        goal = message
        for earlier in self._chat.typed()[-_GOAL_MESSAGES:-1][::-1]:
            if len(earlier) + len(goal) + 3 > _GOAL:
                break
            goal = f"{earlier} / {goal}"
        return goal

    def _say(self, text: str) -> None:
        lines = [plain(line, _MAX_LINE) for line in text.strip().splitlines()[:_MAX_LINES]]
        typer.echo("TaoYan: " + "\n".join(lines))
        self._note(text)

    def _note(self, text: str) -> None:
        self._chat.messages.append(("taoyan", text))


def _report(core: Core, done: Performed) -> str:
    """What the owner asked about first. Without a summary, everything that was found."""
    saved = f"\nSaved. To see everything: taoyan show {done.run.id[:8]}"
    if done.summary is None:
        return f"\n{render_run(core, done.run.id)}\n{saved}"
    forms = [f"  {urlsplit(page.url).path}: {form.line()}" for r in done.run.results if isinstance(r.data, UrlData)
             for page in r.data.pages for form in page.forms]
    lines = ["", *(["Forms found:", *dict.fromkeys(forms)] if forms else ["No forms on the pages that were opened."])]
    notes = browser_notes(r.data for r in done.run.results)
    lines += ["", *notes] if notes else []
    if done.note:
        lines += ["", f"Note: {done.note}"]
    return "\n".join([*lines, "", *summary_lines(done.summary), saved])
