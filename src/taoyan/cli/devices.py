"""Showing the devices of a scan. What a device says is printed as plain text, never as markup."""
from __future__ import annotations

from collections.abc import Sequence

from taoyan.tools.results import Data, DeviceData, NetworkData


def device_lines(results: Sequence[Data | None]) -> list[str]:
    """The devices of a scan and their open ports, and what may be missing."""
    network, devices = devices_of(results)
    if network is None:
        lines = [line for _, _, d in devices if d for line in _alone(d)]
    else:
        wide = [max((len(device[i]) for device in devices), default=0) for i in (0, 1)]
        lines = [f"{network.network}: {count(len(devices), 'device')}"]
        lines += ["  " + "  ".join([address.ljust(wide[0]), *([label.ljust(wide[1])] if wide[1] else []), ports(d)])
                  for address, label, d in devices]
    return lines + [line for note in missing(results) for line in ("", note)]


def devices_of(results: Sequence[Data | None]) -> tuple[NetworkData | None, list[tuple[str, str, DeviceData | None]]]:
    """The network, if one was scanned, and each device: its address, its name or what it is, and what was found."""
    looked = {d.address: d for d in results if isinstance(d, DeviceData)}
    network = next((d for d in results if isinstance(d, NetworkData)), None)
    if network is None:
        return None, [(d.address, d.label(), d) for d in looked.values()]
    return network, [(d.address, looked[d.address].label() if d.address in looked else d.role or "",
                      looked.get(d.address)) for d in network.devices]


def missing(results: Sequence[Data | None]) -> list[str]:
    """What a scan may not have seen, and why."""
    notes = [d.note() for d in results if isinstance(d, NetworkData)]
    # A router that says nothing is usual. One that cannot even be reached is a sign that macOS keeps devices away.
    notes += [f"{d.address}: {note}" for d in results if isinstance(d, DeviceData)
              and (d.role is None or d.role == "router" and not d.reachable) and (note := d.note())]
    return [note for note in notes if note]


def count(number: int, what: str) -> str:
    return f"{number:,} {what}{'' if number == 1 else 's'}"


def ports(d: DeviceData | None) -> str:
    """What was found on a device, in one line."""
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
