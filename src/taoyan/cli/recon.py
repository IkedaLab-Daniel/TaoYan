"""`taoyan recon`."""
from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

import typer

from taoyan.agents.fixed import run_fixed
from taoyan.cli.common import FAILED, REFUSED, data_root, fail, listed, opened, refusal
from taoyan.cli.look import PLAIN, Look, choose
from taoyan.cli.show import report_of
from taoyan.scope.left_alone import LeftAlone, as_named, page_key
from taoyan.scope.models import Denied
from taoyan.tools.results import Summary, UrlData
from taoyan.tools.run import NO_MODEL, Core, Run

if TYPE_CHECKING:
    from taoyan.llm.provider import Model

PLANNER = "groq"


def load_model(look: Look) -> tuple[Model | None, str | None]:
    """The model, or None and the reason. The AI packages are optional, so they are imported here."""
    try:
        from taoyan.llm.provider import Model
        from taoyan.llm.settings import SettingsError, load_settings
    except ImportError:
        return None, "the AI packages are not installed; run: .venv/bin/pip install -e '.[agent]'"
    try:
        settings = load_settings(data_root(), os.environ)
    except SettingsError as e:
        return None, str(e)
    if settings is None:
        return None, f"there is no GROQ_API_KEY in {data_root() / '.env'}"
    return Model(settings, sleep=look.wait), None


@dataclass(frozen=True)
class Performed:
    run: Run
    summary: Summary | None     # as saved
    note: str | None
    complete: bool              # False if the run was stopped before its end


def perform(core: Core, name: str, model: Model | None, look: Look, problem: str | None = None, goal: str | None = None,
            pages: Sequence[str] = (), left_alone: LeftAlone = LeftAlone(), limits: Sequence[str] = (), only: bool = False) -> Performed:
    """One recon from its start to its saved end, with its progress on the screen. Raises Denied if the
    scope check does not allow it. `problem` is why there is no model. The rest is for a recon with one: what the owner
    asked, the pages that they asked for, and as for `run_recon`, what they do not want."""
    notes = [f"ran without AI: {problem}"] if problem else []
    summary = None
    run = core.start_run(name, PLANNER if model else NO_MODEL, left_alone)
    if model is None:
        with look.recon(run, planned=False) as on_result:
            complete = run_fixed(core, run, on_result)
        limit = run.budget.reached()
        if not complete:
            notes.append(f"stopped early: {run.results[-1].detail}")
        elif limit:
            notes.append(f"reached {limit}")
    else:
        from taoyan.agents.recon.graph import run_recon
        allowed = model.calls_left
        with look.recon(run, planned=True) as on_result:
            outcome = run_recon(core, run, model, on_result, goal, pages, limits, only)
        summary, complete = outcome.summary, outcome.complete
        notes += [outcome.note] if outcome.note else []
        look.asked(allowed - model.calls_left, allowed)
    look.returned(run, complete)
    notes += _left_alone(run)
    note = "; ".join(notes) or None
    summary = core.finish_run(run, summary, status="completed" if complete else "interrupted", note=note)
    return Performed(run, summary, note, complete)


def _left_alone(run: Run) -> list[str]:
    """The pages that stayed closed because the owner wants that, and other addresses that the site has for them."""
    closed = run.site.left_alone
    if not closed.paths:
        return []
    below = tuple(page_key(path) + "/" for path in closed.paths)
    linked = {link.value: page_key(link.value) + "/" for r in run.results if isinstance(r.data, UrlData) for link in r.data.links
              if closed.covers(r.data.base + link.value)}
    others = sorted(path for path, key in linked.items() if not key.startswith(below))
    return [f"left alone, as you asked: {listed([as_named(path) for path in closed.paths])}" + (f" (also {listed(others)})" if others else "")]


def recon(name: str = typer.Argument(help="Such as my-site.example.com, localhost:8000 or 192.168.64.5:8080."),
          no_ai: bool = typer.Option(False, "--no-ai", help="Run every check in a fixed order."),
          plain: bool = PLAIN) -> None:
    """Map a site or machine you registered."""
    look = choose(plain)
    model, problem = (None, None) if no_ai else load_model(look)
    with opened() as core:
        try:
            done = perform(core, name, model, look, problem)
        except Denied as e:
            fail(refusal(e), REFUSED)
        look.report(report_of(core, done.run.id), f"Saved. To see it again: taoyan show {done.run.id[:8]}")
    if not done.complete:
        raise typer.Exit(FAILED)
