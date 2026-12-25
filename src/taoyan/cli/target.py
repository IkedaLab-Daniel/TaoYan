"""Registering targets. Only a person at a terminal can add or remove one."""
from __future__ import annotations

import sys
from datetime import date

import typer

from taoyan.cli.common import USAGE, fail, opened
from taoyan.scope.gate import ResolveError
from taoyan.scope.hostname import HostnameError, parse_hostname
from taoyan.scope.registry import RegistryError
from taoyan.tools.run import Core

app = typer.Typer(no_args_is_help=True, help="Register the sites you own.")


def _is_interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _require_person() -> None:
    if not _is_interactive():
        fail("targets can only be changed by a person at a terminal")


def _hostname(raw: str) -> str:
    try:
        return parse_hostname(raw)
    except HostnameError as e:
        fail(str(e), USAGE)


def _points_to(core: Core, name: str) -> str:
    try:
        return ", ".join(core.addresses(name)) or "no address"
    except ResolveError as e:
        return str(e)


@app.command()
def add(hostname: str) -> None:
    """Register one exact hostname that you own."""
    _require_person()
    name = _hostname(hostname)
    with opened(create=True) as core:
        typer.echo(f"Hostname:   {name}\nPoints to:  {_points_to(core, name)}")
        statement = typer.prompt("Why are you allowed to test this?")
        until = typer.prompt("Valid until (YYYY-MM-DD, at most 90 days away)?")
        again = typer.prompt("Retype the hostname to confirm")
        if again.strip().lower() != name:
            fail("The names differ. Nothing was registered.")
        try:
            target = core.add_target(name, statement, date.fromisoformat(until.strip()))
        except ValueError:
            fail("The date must look like 2027-01-31. Nothing was registered.")
        except RegistryError as e:
            fail(f"{e}. Nothing was registered.")
        typer.echo(f"\nRegistered {target.hostname} until the end of {until.strip()}: {target.statement}")


@app.command(name="list")
def list_() -> None:
    """Show every entry, including expired and removed ones."""
    with opened() as core:
        now = core.now()
        for t in core.registry.all():
            state = ("removed" if t.revoked_at else "expired" if now >= t.valid_until else "active")
            typer.echo(f"{t.hostname:<40} {state:<8} ends {t.valid_until:%Y-%m-%d %H:%M}  {t.statement}")


@app.command()
def remove(hostname: str) -> None:
    """Withdraw the permission for a hostname. The entry is kept as history."""
    _require_person()
    name = _hostname(hostname)
    with opened() as core:
        if not typer.confirm(f"Remove {name}?"):
            fail("Nothing was removed.")
        try:
            core.remove_target(name)
        except RegistryError as e:
            fail(f"{e}: {name}")
        typer.echo(f"Removed {name}")
