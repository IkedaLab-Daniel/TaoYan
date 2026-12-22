"""Which targets the owner typed in the chat. The front model can only choose among these, so neither a
website nor a mistake of the model decides where TaoYan goes."""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace

from taoyan.scope.hostname import HostnameError
from taoyan.scope.site import Site, parse_site, site_of

_BETWEEN_WORDS = re.compile(r"[\s,;()<>|\"'`“”‘’]+")
_PORT = re.compile(r"\bport\s*[:#]?\s*([0-9]{1,5})\b", re.IGNORECASE)


def _site(word: str) -> Site | None:
    """The site in one word: a name, a name with a port, or a URL. None if it is something else."""
    word = word.lstrip("*_").rstrip(".:!?*_")
    if "/" in word and "://" not in word:
        word = "http://" + word
    try:
        if "://" not in word:
            return parse_site(word)
        there = site_of(word)
    except HostnameError:
        return None
    if there.local:
        return there
    return Site(there.name) if Site(there.name).covers(word) else None


def typed_sites(message: str) -> list[Site]:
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
    return list(found)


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
