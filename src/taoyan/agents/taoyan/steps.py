"""What a move of the front model does, or why that is not possible. A target is always one that the owner typed."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from taoyan.agents.taoyan.front import Chat, Move
from taoyan.agents.taoyan.targets import (
    is_described,
    means_network,
    named_last,
    scan_target,
    typed_target,
    why_no_scan,
    why_not,
)
from taoyan.scope.site import Site

_CHOICES = 4


class Impossible(Exception):
    """A step that cannot be done. The text is for the owner."""

    def __init__(self, text: str, sorry: bool = True) -> None:
        super().__init__(text)
        self.sorry = sorry


@dataclass(frozen=True)
class Step:
    """Two that are equal do the same."""
    action: str
    name: str                   # of the run, the site or the device. Empty for the network that this computer is in
    site: Site | None = field(default=None, compare=False)


def step(move: Move, chat: Chat, runs: Sequence[str]) -> Step:
    """What `move`, which is no reply, does. `runs` are the ids of those that the model can choose from."""
    typed = chat.typed()
    if move.action == "open_run":
        return Step("open_run", runs[move.run - 1])
    target = next(iter(named_last([move.target or ""])), move.target)      # only the address of `the VM at 192.168.64.5`
    if move.action == "scan":
        return _scan(target, typed)
    # Without a target, the one that the owner named last is meant, never an older one in its place.
    wanted, *others = [target] if target else named_last(typed) or [chat.about]
    if others:
        raise Impossible(f"Which one do you mean: {' or '.join([wanted, *others][:_CHOICES])}?", sorry=False)
    if means_network(wanted):
        return _scan(wanted, typed)
    site = typed_target(wanted, typed)
    if site is not None:
        return Step("recon", str(site), site)
    if reason := why_not(wanted, typed):
        raise Impossible(f"I cannot look at that target: {reason}.")
    if is_described(wanted):
        raise Impossible("Which site do you mean? Type its address, such as localhost:8000.", sorry=False)
    raise Impossible("I only look at a target that you typed yourself, with its port. Type it in one message, such as "
                     "localhost:8000.")


def _scan(wanted: str | None, typed: Sequence[str]) -> Step:
    if reason := why_no_scan(wanted, typed):
        raise Impossible(f"I cannot scan that: {reason}. Give me the address of one device, such as 192.168.254.20, or ask "
                         "for your whole network.")
    target = scan_target(wanted, typed)
    if target is None:
        raise Impossible("I only scan a device whose address you typed yourself, such as 192.168.254.20.")
    return Step("scan", target)
