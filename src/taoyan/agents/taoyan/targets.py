"""Which targets the owner typed in the chat, and whether they asked for a scan. The front model can only choose among
these, so neither a website nor a mistake of the model decides where TaoYan goes."""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from functools import lru_cache

from taoyan.agents.taoyan.words import bare, is_pasted, limits, sentences
from taoyan.scope.hostname import HostnameError
from taoyan.scope.site import Site, as_network, parse_site, site_of

_BETWEEN_WORDS = re.compile(r"[\s,;()<>|\"'`“”‘’]+")
_SCAN = re.compile(r"\b(scan\w*|nmap|networks?|wi-?fi|wlan|lan|devices?|ports)\b", re.IGNORECASE)
# What can only be meant as a target, also if it cannot be used: a URL, a name with a port, an IP or a network.
_TARGET = re.compile(r"://.|^(?:localhost|[\w-]+(?:\.[\w-]+)+):[0-9]|^[0-9]{1,3}(?:\.[0-9]{1,3}){3}(?:/|$)", re.IGNORECASE)
# The network that this computer is in, such as `all devices in our home network`.
NETWORK = (r"(?:(?:my|our|the|this|whole|entire|full|complete|home|local|own|all|every|for|of|in|on|devices?|machines?|"
           r"computers?|hosts?)\s+)*(?:networks?|(?:wi-?fi|w?lan)(?:\s+network)?)\b")
_PORT = re.compile(r"\bport\s*[:#]?\s*([0-9]{1,5})\b", re.IGNORECASE)
# These endings belong to countries too, but in a talk about an app they are files.
_FILE = re.compile(r"[\w.-]+\.(?:py|sh|md|rs|pl)", re.IGNORECASE)


def _parse(word: str) -> Site:
    """The site in one word: a name, a name with a port, or a URL. HostnameError says why it is none."""
    word = bare(word)
    if _FILE.fullmatch(word):
        raise HostnameError("that looks like the name of a file; for a website type https:// in front of it")
    if as_network(word) is not None:
        raise HostnameError("that is a network, not a site or machine")
    if "/" in word and "://" not in word:
        word = "http://" + word
    if "://" not in word:
        return parse_site(word)
    there = site_of(word)
    if there.local:
        return there
    if not Site(there.name).covers(word):
        raise HostnameError("a public site is only visited on its standard ports, 80 and 443")
    return Site(there.name)


def _site(word: str) -> Site | None:
    try:
        return _parse(word)
    except HostnameError:
        return None


def typed_host(word: str) -> str:
    """The name and port in a word, as they are written."""
    return bare(word).lower().rpartition("://")[2].partition("/")[0]


@lru_cache(maxsize=8)        # a message is read again for each of its URLs
def typed_sites(message: str) -> tuple[Site, ...]:
    """Every site in `message`, in order. `localhost port 8000` counts as `localhost:8000` too."""
    ports = [int(p) for p in _PORT.findall(message) if 1 <= int(p) <= 65535]
    found: dict[Site, None] = {}
    for word in _BETWEEN_WORDS.split(message):
        site = _site(word)
        if site is None:
            continue
        if site.local and site.port is None:
            found.update(dict.fromkeys(replace(site, port=port) for port in ports))
        found[site] = None
    return tuple(found)


def typed_target(proposed: str | None, messages: Sequence[str]) -> Site | None:
    """The site that the model means, as the owner typed it. None if the owner typed no such site, or
    typed it with another port."""
    wanted = _site(proposed or "")
    if wanted is None:
        return None
    if not re.search(r":[0-9]", proposed):
        wanted = replace(wanted, port=None)
    for message in reversed(messages):
        same = [s for s in typed_sites(message) if s.name == wanted.name]
        if wanted.port is None:
            same.sort(key=lambda s: s.port is None)     # the model left the port out, not the owner
            if same:
                return same[0]
        for site in same:
            if site.port == wanted.port:
                return site
    return None


def named_last(messages: Sequence[str]) -> list[str]:
    """The targets in the newest message that names any, as they are written there. Some may be unusable."""
    for message in reversed(messages):
        found: dict[str, str] = {}
        for word in map(bare, _BETWEEN_WORDS.split(message)):
            site = _site(word)
            if site is not None or _TARGET.search(word):
                found.setdefault(str(site or typed_host(word)), word)
        if found:       # `localhost, I mean localhost:8000` names one
            return [word for name, word in found.items() if not any(other.startswith(f"{name}:") for other in found)]
    return []


def asks_for_scan(message: str) -> bool:
    """Whether the message has a word that only a wish for a scan explains, such as the address of a network, and that it
    does not say is unwanted."""
    return not is_pasted(message) and any(
        (_SCAN.search(part.text) or any(map(is_network, part.words))) and not limits(part)
        for parts in sentences(message) for part in parts)


def scan_target(proposed: str | None, messages: Sequence[str]) -> str | None:
    """What the model wants to scan: a device or network that the owner typed, or "" for the network that this computer
    is in. None if it names a device that the owner did not type."""
    network = _network(proposed or "")
    if network is not None:
        return network if _typed_network(proposed, messages) else ""
    if _site(proposed or "") is None:       # such as "my network", or the name that a device gave itself
        return ""
    site = typed_target(proposed, messages)
    return None if site is None else site.name


def is_described(proposed: str | None) -> bool:
    """Whether the model gave no address, but only words such as `network`, `MacBook` or `my site`, or nothing."""
    return _site(proposed or "") is None and re.search(r"[.:/]", bare(proposed or "")) is None


def why_no_scan(proposed: str | None, messages: Sequence[str]) -> str | None:
    """Why the address that the model wants to scan cannot be scanned although the owner typed it. None for mere words: they
    are something to look for in the network."""
    if is_described(proposed) or _typed_network(proposed, messages) or _site(proposed):
        return None
    return why_not(proposed, messages)


def _typed_network(proposed: str, messages: Sequence[str]) -> bool:
    network = _network(proposed)
    return network is not None and any(_network(w) == network for m in messages for w in _BETWEEN_WORDS.split(m))


def _network(word: str) -> str | None:
    try:
        return as_network(bare(word))
    except HostnameError:
        return None


def why_not(proposed: str | None, messages: Sequence[str]) -> str | None:
    """Why the target that the model means cannot be used although the owner typed it. None if they did not."""
    wanted = typed_host(proposed or "")
    for word in (w for message in reversed(messages) for w in _BETWEEN_WORDS.split(message)):
        if wanted and wanted in (typed_host(word), typed_host(word).rpartition(":")[0]):
            try:
                _parse(word)
            except HostnameError as e:
                return str(e)
    return None


def means_network(proposed: str) -> bool:
    """Whether the model means a network, by its address or in words. A recon of one can only be a scan."""
    word = bare(proposed)
    return re.fullmatch(NETWORK, word, re.IGNORECASE) is not None or is_network(word, usable=False)


def is_network(word: str, usable: bool = True) -> bool:
    """With `usable=False` also one that cannot be scanned, such as `10.0.0.0/8`."""
    try:
        return as_network(word) is not None
    except HostnameError:
        return not usable
