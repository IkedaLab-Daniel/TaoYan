"""`taoyan recon`."""
from __future__ import annotations

import typer

from taoyan.agents.fixed import run_fixed
from taoyan.cli.common import FAILED, REFUSED, fail, opened, refusal
from taoyan.cli.show import render_run
from taoyan.scope.models import Denied
from taoyan.tools.results import CheckResult

_MARKS = {"ok": "✓", "unavailable": "-", "failed": "✗", "refused": "✗"}


def _progress(result: CheckResult) -> None:
    typer.echo(f"{_MARKS[result.status]} {result.check}" + (f"  {result.detail}" if result.detail else ""))


def recon(hostname: str, no_ai: bool = typer.Option(False, "--no-ai", help="Run every check in a fixed order.")) -> None:
    """Map a site you registered."""
    note = None if no_ai else "ran without AI: it is not built yet"
    with opened() as core:
        try:
            run = core.start_run(hostname, "none")
        except Denied as e:
            fail(refusal(e), REFUSED)
        complete = run_fixed(core, run, _progress)
        if not complete:
            note = f"stopped early: {run.results[-1].detail}"
        core.finish_run(run, status="completed" if complete else "interrupted", note=note)
        typer.echo(f"\n{render_run(core, run.id)}\n\nSaved. To see it again: taoyan show {run.id[:8]}")
    if not complete:
        raise typer.Exit(FAILED)
