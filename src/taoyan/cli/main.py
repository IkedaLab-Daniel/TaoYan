"""The `taoyan` command."""
from __future__ import annotations

import typer

from taoyan.audit.log import AuditError, verify
from taoyan.cli import chat, mcp, recon, scan, show, target
from taoyan.cli.common import REFUSED, data_root, fail, log_help, opened, refusal
from taoyan.state import StateDir

app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False,
                  help="Recon for sites, machines and networks you own.")
audit = typer.Typer(no_args_is_help=True, help="The log of everything that was asked and done.")
app.add_typer(target.app, name="target")
app.add_typer(audit, name="audit")
app.command()(chat.chat)
app.command()(recon.recon)
app.command()(scan.scan)
app.command()(mcp.mcp)
app.command()(show.runs)
app.command()(show.show)


@app.command()
def check(hostname: str) -> None:
    """Say whether TaoYan may contact a site, machine or network, without contacting it."""
    with opened() as core:
        decision = core.check_scope(hostname)
    if not decision.allowed:
        fail(refusal(decision), REFUSED)
    at = f" at {' or '.join(map(str, decision.addresses))}" if decision.addresses else ""
    port = "" if decision.port is None else f", port {decision.port}"
    typer.echo(f"allowed: {decision.hostname}{at}{port}")


@audit.command(name="verify")
def verify_() -> None:
    """Check that no record was changed or removed from the middle."""
    path = StateDir(data_root()).audit_path
    if not path.is_file():
        fail(f"there is no audit log in {path.parent}. Is TAOYAN_ROOT set to your TaoYan folder?")
    try:
        last = verify(path)
    except AuditError as e:
        fail(f"{e}\n{log_help(path)}")
    typer.echo(f"The audit log is intact. Last record: {last}")
