"""Registering targets. Only a person at a terminal can add or remove one."""
from __future__ import annotations

import shlex
import sys
from datetime import date

import typer

from taoyan.cli.common import USAGE, fail, opened
from taoyan.cli.keyboard import read_ahead
from taoyan.scope.gate import ResolveError
from taoyan.scope.hostname import HostnameError
from taoyan.scope.registry import RegistryError
from taoyan.scope.site import LOCALHOST, Site, is_local, parse_site
from taoyan.tools.run import Core

app = typer.Typer(no_args_is_help=True, help="Register the sites and machines you own.")


def is_interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _require_person() -> None:
    if not is_interactive():
        fail("targets can only be changed by a person at a terminal")


def _name(raw: str) -> str:
    """The name to register. A port is accepted and left out: an entry for a machine covers all of them."""
    try:
        return parse_site(raw).name
    except HostnameError as e:
        fail(str(e), USAGE)


def _points_to(core: Core, name: str) -> str:
    try:
        return ", ".join(core.addresses(name)) or "no address"
    except ResolveError as e:
        return str(e)


def register_local(core: Core, name: str) -> None:
    """Ask the person, and register the machine if they say yes. There is no statement and no end date: the
    machine is the owner's own and nobody else can be affected."""
    try:
        core.registry.check_new_local(name)
        typer.echo(f"Machine:  {name}{' (this computer)' if name == LOCALHOST else ''}\n"
                   "TaoYan may then look at every port of it that you name, until you remove it.\n"
                   "Results of a run go to the AI that plans it: Groq, or the app that uses the MCP server. With --no-ai "
                   "they stay here. Only register a machine that is yours.")
        read_ahead()        # and forget it: what was typed or pasted before the question cannot be its answer
        answer = typer.prompt("Register it? [y/N]", default="n", show_default=False)
        if answer.strip().lower() not in ("y", "yes"):      # not asked again: the next line of a paste could be a y
            fail("Nothing was registered.")
        core.add_local_target(name)
    except RegistryError as e:
        fail(f"{e}: {name}")


def _add_local(core: Core, name: str) -> None:
    register_local(core, name)
    example = shlex.quote(str(Site(name, 8000)))
    typer.echo(f"\nRegistered {name}. Next: taoyan recon {example} (with the port of your app)")


@app.command()
def add(name: str = typer.Argument(help="A hostname, `localhost` or a private IP such as 192.168.64.5.")) -> None:
    """Register one site or machine that you own."""
    _require_person()
    name = _name(name)
    with opened(create=True) as core:
        if is_local(name):
            _add_local(core, name)
            return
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
            state = "removed" if t.revoked_at else "active" if t.active(now) else "expired"
            ends = f"ends {t.valid_until:%Y-%m-%d %H:%M}  {t.statement}" if t.valid_until else "no end date, every port"
            typer.echo(f"{t.hostname:<40} {state:<8} {ends}")


@app.command()
def remove(name: str) -> None:
    """Withdraw the permission for a site or machine. The entry is kept as history."""
    _require_person()
    name = _name(name)
    with opened() as core:
        if not typer.confirm(f"Remove {name}?"):
            fail("Nothing was removed.")
        try:
            core.remove_target(name)
        except RegistryError as e:
            fail(f"{e}: {name}")
        typer.echo(f"Removed {name}")
