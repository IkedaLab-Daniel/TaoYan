"""Showing the devices of a scan. What a device says is printed as plain text, never as markup."""
from __future__ import annotations

from collections.abc import Sequence

from taoyan.tools.results import Data, DeviceData, NetworkData


def device_lines(results: Sequence[Data | None]) -> list[str]:
    """The devices of a scan and their open ports, and what may be missing."""
    looked = {d.address: d for d in results if isinstance(d, DeviceData)}
    network = next((d for d in results if isinstance(d, NetworkData)), None)
    if network is None:
        lines = [line for d in looked.values() for line in _alone(d)]
    else:
        labels = {d.address: looked[d.address].label() if d.address in looked else d.role or "" for d in network.devices}
        wide = [max(map(len, column), default=0) for column in (labels, labels.values())]
        lines = [f"{network.network}: {count(len(labels), 'device')}"]
        lines += ["  " + "  ".join([address.ljust(wide[0]), *([label.ljust(wide[1])] if wide[1] else []),
                                    _ports(looked.get(address))]) for address, label in labels.items()]
    notes = [network.note()] if network is not None else []
    # A router that says nothing is usual. One that cannot even be reached is a sign that macOS keeps devices away.
    notes += [f"{d.address}: {note}" for d in looked.values()
              if (d.role is None or d.role == "router" and not d.reachable) and (note := d.note())]
    return lines + [line for note in notes if note for line in ("", note)]


def count(number: int, what: str) -> str:
    return f"{number:,} {what}{'' if number == 1 else 's'}"


def _ports(d: DeviceData | None) -> str:
    if d is None:
        return "not looked at"
    if not d.ports:
        return "no open port found" if d.refused else "no answer on any port"
    return ", ".join(p.line() for p in d.ports) + (f" and {d.more:,} more" if d.more else "")


def _alone(d: DeviceData) -> list[str]:
    label = d.label()
    more = [f"  and {count(d.more, 'more open port')}"] if d.more else []
    return [f"{d.address}{'  ' + label if label else ''}: {count(len(d.ports) + d.more, 'open port')} of {d.tried:,}",
            *(f"  {p.line()}" for p in d.ports), *more]
