"""`taoyan recon`."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import typer

from taoyan.agents.fixed import run_fixed
from taoyan.cli.common import FAILED, REFUSED, data_root, fail, opened, refusal
from taoyan.cli.show import render_run
from taoyan.scope.models import Denied
from taoyan.tools.results import CheckResult, Summary, UrlData
from taoyan.tools.run import NO_MODEL, Core, Run

if TYPE_CHECKING:
    from taoyan.llm.provider import Model

PLANNER = "groq"
MARKS = {"ok": "✓", "unavailable": "-", "failed": "✗", "refused": "✗"}


def _progress(result: CheckResult) -> None:
    path = urlsplit(result.data.pages[0].url).path if isinstance(result.data, UrlData) else "/"
    typer.echo("  ".join([f"{MARKS[result.status]} [{result.number}] {result.check}", *([path] if path != "/" else []),
                          *([result.detail] if result.detail else [])]))


def _wait(seconds: float) -> None:
    typer.echo(f"  waiting {seconds:.0f} s for Groq's limit per minute")
    time.sleep(seconds)


def load_model() -> tuple[Model | None, str | None]:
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
    return Model(settings, sleep=_wait), None


@dataclass(frozen=True)
class Performed:
    run: Run
    summary: Summary | None     # as saved
    note: str | None
    complete: bool              # False if the run was stopped before its end


def perform(core: Core, name: str, model: Model | None, problem: str | None = None,
            goal: str | None = None) -> Performed:
    """One recon from its start to its saved end, with its progress on the screen. Raises Denied if the
    scope check does not allow it. `problem` is why there is no model."""
    notes = [f"ran without AI: {problem}"] if problem else []
    summary = None
    run = core.start_run(name, PLANNER if model else NO_MODEL)
    if model is None:
        complete = run_fixed(core, run, _progress)
        limit = run.budget.reached()
        if not complete:
            notes.append(f"stopped early: {run.results[-1].detail}")
        elif limit:
            notes.append(f"reached {limit}")
    else:
        from taoyan.agents.xun.graph import run_xun
        allowed = model.calls_left
        outcome = run_xun(core, run, model, _progress, goal)
        summary, complete = outcome.summary, outcome.complete
        notes += [outcome.note] if outcome.note else []
        typer.echo(f"  requests to Groq: {allowed - model.calls_left} of {allowed}")
    note = "; ".join(notes) or None
    summary = core.finish_run(run, summary, status="completed" if complete else "interrupted", note=note)
    return Performed(run, summary, note, complete)


def recon(name: str = typer.Argument(help="Such as my-site.example.com, localhost:8000 or 192.168.64.5:8080."),
          no_ai: bool = typer.Option(False, "--no-ai", help="Run every check in a fixed order.")) -> None:
    """Map a site or machine you registered."""
    model, problem = (None, None) if no_ai else load_model()
    with opened() as core:
        try:
            done = perform(core, name, model, problem)
        except Denied as e:
            fail(refusal(e), REFUSED)
        typer.echo(f"\n{render_run(core, done.run.id)}\n\nSaved. To see it again: taoyan show {done.run.id[:8]}")
    if not done.complete:
        raise typer.Exit(FAILED)
