"""One open chat: asks the front model what to do with a message, checks its answer and carries it out."""
from __future__ import annotations

from collections.abc import Sequence
from urllib.parse import urlsplit

import typer

from taoyan.agents.fixed import visited
from taoyan.agents.taoyan.front import AFTER_STEP, EFFORT, Chat, Move, decide, impossible, not_shown, remark_of
from taoyan.agents.taoyan.orders import order, orders_scan
from taoyan.agents.taoyan.steps import Impossible, Step, step
from taoyan.agents.taoyan.targets import asks_for_scan, named_last, typed_target
from taoyan.agents.taoyan.wishes import Wishes, asked_pages, wishes
from taoyan.agents.taoyan.words import unaddressed, wanted
from taoyan.cli.common import fail, listed, opened, recent_runs, refusal
from taoyan.cli.look import Look, Report
from taoyan.cli.recon import PLANNER, Performed, perform
from taoyan.cli.scan import perform_scan
from taoyan.cli.show import browser_notes, closed_notes, debug_notes, report_of, summary_lines
from taoyan.cli.target import is_yes, register_local, register_network
from taoyan.llm.provider import Model, ModelUnavailable
from taoyan.scope.left_alone import as_named
from taoyan.scope.models import Denied
from taoyan.scope.site import Site, as_network, is_local
from taoyan.tools.results import UrlData, plain
from taoyan.tools.run import Core

_RUNS = 5
_DECISIONS = 4              # of the model for one message
_GOAL, _GOAL_MESSAGES = 300, 3
_MAX_LINES, _MAX_LINE = 60, 2000


class Session:
    def __init__(self, model: Model, look: Look, greeting: str = "") -> None:
        """`greeting` is what TaoYan said when the chat began. The first message can be an answer to it."""
        self._model = model
        self._look = look
        self._chat = Chat([("taoyan", greeting)] if greeting else [])
        self._opened: dict[str, set[str]] = {}      # pages, by site
        # What the owner said about pages: after how many messages, at which site, which page, and whether to open it.
        self._answers: list[tuple[int, str, str, bool]] = []

    def answer(self, message: str) -> None:
        """Do what one message asks for. Whatever goes wrong is said, and the chat can go on."""
        self._chat.messages.append(("owner", message))
        try:
            self._act(unaddressed(message))
        except ModelUnavailable as e:
            typer.echo(f"No answer: {e}. Try again later." + (
                "" if self._is_limited() else " Without a model: taoyan recon NAME --no-ai"))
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
        move, hint, left, done = order(message), "", _DECISIONS, []
        by_rule = move is not None
        kept, sent_back = None, False       # a reply that the model was asked to think over: better than none
        refused = False                     # then nobody jokes
        while True:
            if move is None:
                left -= 1
                move = self._decide(listed, left == 0, hint, kept)
            if move is None:
                self._say("That is what I found so far." if done else
                          "I did not get that. Can you say it in other words?", sorry=not done)
                return
            if move.action == "reply":
                # The last decision can only be a reply, so there is no use in asking for a step then.
                pages = self._not_opened(message) if left > 1 and not sent_back else []
                if not pages:
                    self._say(move.text, remark="" if refused else remark_of(move, self._chat))
                    return
                move, hint, kept, sent_back = None, not_shown(pages), move, True
                continue
            try:
                now = step(move, self._chat, [r.id for r in rows])
                if now in done:
                    raise Impossible("this was done already, and the results above show it")
                done += self._do(now, message, by_rule and not done, bool(done) or kept is not None)
            except Impossible as e:
                if kept is not None:
                    self._say(kept.text)
                    return
                if not done:
                    self._say(str(e), e.sorry)
                    return
                move, hint, left, refused = None, impossible(str(e)), 1, True
                continue
            if now.action == "recon" and not self._more(message, done):
                return                  # the summary is the answer
            move, hint, kept = None, AFTER_STEP if left > 1 else "", None

    def _do(self, now: Step, message: str, by_rule: bool, later: bool) -> list[Step]:
        """Do one step, and return it with those that would do the same. `later`: something is known that the owner can be
        told if it is refused, or if they say no."""
        try:
            if now.action == "open_run":
                self._open(now.name)
            elif now.action == "recon":
                self._recon(now.site)
            else:
                # What a site or a device said may have led the model here. Then a word such as `devices` is no order.
                strict = later or bool(self._chat.results)
                asked = by_rule or (orders_scan(message, now.name) if strict else asks_for_scan(message))
                return [Step("scan", name) for name in self._scan(now.name, asked)]
        except typer.Exit:
            if not later:
                raise
            raise Impossible("it was refused or the owner said no, and the owner saw why") from None
        return [now]

    def _not_opened(self, message: str) -> list[str]:
        """The pages that the owner asks for in this message and that the results do not show, apart from those that stay
        closed."""
        if not named_last(self._chat.typed()):      # there is nothing to open them at
            return []
        about = self._chat.about
        named = [typed_target(word, [message]) for word in named_last([message])]
        others = [s for s in named if s is not None and str(s) != about
                  and (s.port is not None or s.name != about.rpartition(":")[0])]       # `localhost` is `localhost:8000` too
        # A public site beside the one that is talked about is mostly a source, such as Django's documentation.
        site = next((str(s) for s in others if s.local), about or next(map(str, others), ""))
        pages = [p for r in self._chat.results if isinstance(r.data, UrlData) for p in r.data.pages] if site == about else []
        opened = {urlsplit(p.url).path.rstrip("/") for p in pages}
        missing = [path for path in asked_pages([message], site) if path.rstrip("/") not in opened]
        return [path for path in missing if path in self._wishes(site).asked]

    def _more(self, message: str, done: list[Step]) -> bool:
        """Whether the message asks for a scan too, or names another target that nothing was done with."""
        if asks_for_scan(message) and all(s.action != "scan" for s in done):
            return True
        seen = {s.name for s in done} | {s.site.name for s in done if s.site}
        sites = [typed_target(word, [message]) for word in named_last([wanted(message)])]
        return any(site is not None and str(site) not in seen for site in sites)

    def _recon(self, site: Site) -> None:
        with opened(create=site.local) as core:
            if not core.registry.entries(site.name):    # with one that does not count here and now, the gate says why
                if not site.local:
                    raise Impossible(f"{site.name} is not registered. If it is yours, register it in another terminal: "
                                     f"taoyan target add {site.name}")
                register_local(core, site.name)
            found = self._decided(str(site))
            try:
                done = perform(core, site.typed, self._model.fresh(), self._look, goal=self._goal(), pages=found.asked,
                               left_alone=found.left_alone, limits=found.limits, only=found.only)
            except Denied as e:
                fail(refusal(e))
            self._look.report(_report(core, done), f"Saved. To see everything: taoyan show {done.run.id[:8]}")
        self._opened.setdefault(str(site), set()).update(visited(done.run))
        self._chat.about, self._chat.results = str(site), done.run.results
        points = " ".join(p.text for p in done.summary.points) if done.summary else "There is no summary."
        closed = f" Left alone, as the owner asked: {_named(found.left_alone.paths)}." if found.left_alone.paths else ""
        self._note(f"The recon of {site} is done.{closed} {points}")

    def _wishes(self, site: str | None) -> Wishes:
        """What the owner wants at this site. When asked about a page, their no counts at every site, and a yes only there."""
        return wishes(self._chat.typed(), site, self._opened.get(site, ()) if site else (),
                      [(number, path, yes) for number, at, path, yes in self._answers if at == site or not yes], self._chat.replies())

    def _decided(self, site: str) -> Wishes:
        """The same, after the owner was asked about the pages that their words leave open."""
        found = self._wishes(site)
        if not found.unclear:
            return found
        yes = is_yes(f"Not sure about {_named(found.unclear)}. Open {'it' if len(found.unclear) == 1 else 'them'} too?")
        self._answers += [(len(self._chat.typed()), site, path, yes) for path in found.unclear]
        return self._wishes(site)

    def _is_limited(self) -> bool:
        """Whether the owner limited anything in this chat. A recon without a model does not know about that."""
        found = self._wishes(None)
        return bool(found.left_alone.paths or found.unclear or found.limits or found.only)

    def _scan(self, target: str, asked: bool) -> set[str]:
        """Scan a device that the owner typed, or without one their network. Neither the model nor a website can start it:
        the owner asked for it in this message, or says yes to it now. Returns every name for what was scanned."""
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
            is_here = as_network(name) and self._is_here(core, name)
        self._look.report(Report(done.run.id, name, [], [r.data for r in done.run.results if r.data is not None],
                                 [[f"Note: {done.note}"]] if done.note else [], len(done.run.results)),
                          f"Saved. To see it again: taoyan show {done.run.id[:8]}")
        self._chat.about, self._chat.results = name, done.run.results
        if pressed:
            raise KeyboardInterrupt
        self._note(f"The scan of {name} is done.")
        return {name, ""} if is_here else {name}

    @staticmethod
    def _is_here(core: Core, network: str) -> bool:
        try:
            return core.here() == network
        except Denied:          # it is in several, or was just left
            return False

    def _open(self, run: str) -> None:
        with opened() as core:
            row = core.store.run(run)
            self._chat.about, self._chat.results = row.hostname, core.saved_results(run)
        typer.echo(f"  Opened the run of {row.hostname} from {row.started_at:%Y-%m-%d %H:%M}.")

    def _goal(self) -> str:
        """The owner's own words: the last message, and the ones before it as far as there is room."""
        *before, goal = [text for who, text in self._chat.messages if who == "owner"][-_GOAL_MESSAGES:]
        for earlier in before[::-1]:
            if len(earlier) + len(goal) + 3 > _GOAL:
                break
            goal = f"{earlier} / {goal}"
        return goal

    def _decide(self, runs: list[str], only_reply: bool, hint: str, kept: Move | None) -> Move | None:
        """The model's decision. If it gives none, or the owner does not wait for it, `kept`."""
        try:
            with self._look.thinking():
                return decide(self._model.fresh(EFFORT), self._chat, runs, only_reply, hint, self._look.character) or kept
        except (ModelUnavailable, KeyboardInterrupt):
            if kept is None:
                raise
            return kept

    def _say(self, text: str, sorry: bool = False, remark: str = "") -> None:
        self._look.say([plain(line, _MAX_LINE) for line in text.strip().splitlines()[:_MAX_LINES]], sorry, remark)
        if remark:
            self._chat.remarks[len(self._chat.messages)] = remark
        self._note(text)

    def _note(self, text: str) -> None:
        self._chat.messages.append(("taoyan", text))


def _named(paths: Sequence[str]) -> str:
    return listed([as_named(path) for path in paths])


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
