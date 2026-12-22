"""`taoyan recon`."""
from __future__ import annotations

import os
import time

import typer

from taoyan.agents.fixed import run_fixed
from taoyan.cli.common import FAILED, REFUSED, data_root, fail, opened, refusal
from taoyan.cli.show import render_run
from taoyan.scope.models import Denied
from taoyan.tools.results import CheckResult

_MARKS = {"ok": "✓", "unavailable": "-", "failed": "✗", "refused": "✗"}


def _progress(result: CheckResult) -> None:
    typer.echo(f"{_MARKS[result.status]} {result.check}" + (f"  {result.detail}" if result.detail else ""))


def _wait(seconds: float) -> None:
    typer.echo(f"  waiting {seconds:.0f} s for Groq's limit per minute")
    time.sleep(seconds)


def _load_model() -> tuple[object | None, str | None]:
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


def recon(hostname: str, no_ai: bool = typer.Option(False, "--no-ai", help="Run every check in a fixed order.")) -> None:
    """Map a site you registered."""
    model, problem = (None, None) if no_ai else _load_model()
    note = f"ran without AI: {problem}" if problem else None
    summary = None
    with opened() as core:
        try:
            run = core.start_run(hostname, "groq" if model else "none")
        except Denied as e:
            fail(refusal(e), REFUSED)
        if model is None:
            complete = run_fixed(core, run, _progress)
            if not complete:
                note = f"stopped early: {run.results[-1].detail}"
        else:
            from taoyan.agents.xun.graph import run_xun
            allowed = model.calls_left
            outcome = run_xun(core, run, model, _progress)
            summary, note, complete = outcome.summary, outcome.note, outcome.complete
            typer.echo(f"  requests to Groq: {allowed - model.calls_left} of {allowed}")
        core.finish_run(run, summary, status="completed" if complete else "interrupted", note=note)
        typer.echo(f"\n{render_run(core, run.id)}\n\nSaved. To see it again: taoyan show {run.id[:8]}")
    if not complete:
        raise typer.Exit(FAILED)
