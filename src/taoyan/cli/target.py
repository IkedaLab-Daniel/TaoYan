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
from taoyan.scope.network import UNSEEN
from taoyan.scope.registry import RegistryError
from taoyan.scope.site import LOCALHOST, Site, as_network, is_local, parse_site
from taoyan.tools.run import Core

app = typer.Typer(no_args_is_help=True, help="Register the sites, machines and networks you own.")


def is_interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _require_person() -> None:
    if not is_interactive():
        fail("targets can only be changed by a person at a terminal")


def _name(raw: str) -> str:
    """The name to register. A port is accepted and left out: an entry for a machine covers all of them."""
    try:
        return as_network(raw) or parse_site(raw).name
    except HostnameError as e:
        fail(str(e), USAGE)


def _points_to(core: Core, name: str) -> str:
    try:
        return ", ".join(core.addresses(name)) or "no address"
    except ResolveError as e:
        return str(e)


def is_yes(question: str) -> bool:
    read_ahead()        # and forget it: what was typed or pasted before the question cannot be its answer
    # Not asked again: the next line of a paste could be a y.
    return typer.prompt(f"{question} [y/N]", default="n", show_default=False).strip().lower() in ("y", "yes")


def register_network(core: Core, name: str) -> None:
    """Ask the person, and register the network that this computer is in if they say yes."""
    try:
        new = core.new_network(name)
        link = new.link
        where, only = ("without a router", "") if link.router is None else (
            f"through the router at {link.router}", ", and only while this computer is at this router")
        hidden = link.router is not None and link.router_id is None
        if hidden:
            only = f", and only while the router is at {link.router}"
        typer.echo(f"Network:  {new.name}, {where}\n"
                   f"TaoYan may then connect to every device in it, on every port, until {new.ends:%Y-%m-%d %H:%M}{only}.\n"
                   "That includes phones, TVs and whatever guests connect. Do not register a network that other people "
                   "use too.\nResults of `taoyan scan` stay here. In the chat they go to Groq, and through the MCP server "
                   "to the app that uses it.")
        if hidden:
            typer.echo("macOS hides the hardware address of this router, so TaoYan cannot tell it from another network with "
                       "the same numbers. Use it only here until the entry ends.")
        if not is_yes("Is every device in it yours?"):
            fail("Nothing was registered.")
        core.add_network(new)
    except RegistryError as e:
        fail(f"{name}: {e}. Nothing was registered.")


def register_local(core: Core, name: str) -> None:
    """Ask the person, and register the machine if they say yes. There is no statement and no end date: the
    machine is the owner's own and nobody else can be affected."""
    try:
        core.registry.check_new_local(name)
        typer.echo(f"Machine:  {name}{' (this computer)' if name == LOCALHOST else ''}\n"
                   "TaoYan may then look at every port of it, until you remove it.\n"
                   "Results of a run go to the AI that plans it: Groq, or the app that uses the MCP server. With --no-ai "
                   "they stay here. Only register a machine that is yours.")
        if not is_yes("Register it?"):
            fail("Nothing was registered.")
        core.add_local_target(name)
    except RegistryError as e:
        fail(f"{e}: {name}")


def _add_local(core: Core, name: str) -> None:
    register_local(core, name)
    example = shlex.quote(str(Site(name, 8000)))
    typer.echo(f"\nRegistered {name}. Next: taoyan recon {example} (with the port of your app)")


@app.command()
def add(name: str = typer.Argument(help="A hostname, `localhost`, a private IP such as 192.168.64.5, or your network, "
                                        "such as 192.168.254.0/24.")) -> None:
    """Register one site, machine or network that you own."""
    _require_person()
    name = _name(name)
    with opened(create=True) as core:
        if as_network(name):
            register_network(core, name)
            typer.echo(f"\nRegistered {name}. Next: taoyan scan")
            return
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
            state = ("removed" if t.revoked_at else "expired" if not t.active(now) else
                     "active" if core.counts(t) else "not here")
            where = t.statement if not as_network(t.hostname) else "only " + (
                "where there is no router" if t.router is None else "at its router" if not t.router.startswith(UNSEEN)
                else f"where the router is at {t.router.removeprefix(UNSEEN)}")
            ends = f"ends {t.valid_until:%Y-%m-%d %H:%M}  {where}" if t.valid_until else "no end date, every port"
            typer.echo(f"{t.hostname:<40} {state:<8} {ends}")


@app.command()
def remove(name: str) -> None:
    """Withdraw the permission for a site, machine or network. The entry is kept as history."""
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
