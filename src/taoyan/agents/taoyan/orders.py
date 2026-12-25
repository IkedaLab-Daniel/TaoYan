"""What a message asks for so clearly that no model is needed: a recon or scan of one target, and certain pages. What
these rules do not understand is left to the front model. Whatever they find still goes through every check."""
from __future__ import annotations

import re
from collections.abc import Sequence
from urllib.parse import quote, urlsplit

from taoyan.agents.taoyan.front import Move
from taoyan.agents.taoyan.targets import asks_for_scan, named_last, split_words, typed_target
from taoyan.scope.hostname import HostnameError
from taoyan.scope.site import as_network

_LONGEST = 500              # characters of an order. More is a pasted text
_PAGES, _MESSAGES, _MAX_PATH = 3, 3, 200
# What can stand before an order.
_BEFORE = (r"(?:(?:hi|hey|hello|ok|okay|yes|now|then|please|pls|taoyan|can you|could you|let'?s|do|run|start|make|"
           r"a|an|another|new|quick|full)\b[\s,.!:]*)*")
_RECON = re.compile(_BEFORE + r"reconn?\b", re.IGNORECASE)
_SCAN = re.compile(_BEFORE + r"scan\b", re.IGNORECASE)
_NETWORK = re.compile(_BEFORE + r"scan\s+(?:(?:my|our|the|this|whole|entire|home|local|own)\s+)+(?:networks?|wi-?fi|w?lan)\b",
                      re.IGNORECASE)
# About something that was done before, or something that is not wanted.
_DOUBT = re.compile(r"\b(?:last|earlier|previous|yesterday|did|was|were|found|showed|shown|results?|failed|finished|"
                    r"happens|(?<!see )(?<!check )if|should|yet)\b", re.IGNORECASE)
_NOT = re.compile(r"\b(?:no|not|never|nothing|without|except|besides|skip|avoid|ignore|cannot|"
                  r"(?:do|does|did|is|are|was|ca|wo|should|would|could)n['’]?t)\b", re.IGNORECASE)
_APOSTROPHE = re.compile(r"(?<=n)['’](?=t\b)")       # it would split `don't` into two words


def order(message: str) -> Move | None:
    """The recon or scan that `message` clearly orders."""
    text = message.strip()
    if len(text) > _LONGEST or _DOUBT.search(text) or _NOT.search(text):
        return None
    named = named_last([text])
    if _NETWORK.match(text) and not named:
        return Move(action="scan")
    if len(named) != 1:
        return None
    if _is_network(named[0]):
        return Move(action="scan", target=named[0]) if _SCAN.match(text) else None
    site = typed_target(named[0], [text])
    if site is None:
        return None
    if _SCAN.match(text) and site.local and site.port is None and "://" not in named[0]:
        return Move(action="scan", target=named[0])
    # A machine without a port can be meant for a scan.
    if _RECON.match(text) and not asks_for_scan(_RECON.sub("", text)) and (site.port or not site.local):
        return Move(action="recon", target=named[0] if ":" in named[0] or not site.local else str(site))
    return None


def asked_pages(messages: Sequence[str], site: str | None = None) -> list[str]:
    """The paths in the last of the owner's messages. If it names neither a path nor a target, as in `yes, do that`,
    those of the one before it. With `site`, such as `localhost:8000`, not those in the URL of another one."""
    for message in reversed(messages[-_MESSAGES:]):
        wanted, named = _paths(message, site)
        if named or named_last([message]):
            return wanted[:_PAGES] if len(message) <= _LONGEST else []
    return []


def _paths(message: str, site: str | None) -> tuple[list[str], bool]:
    """The paths that are asked for, and whether there are any others. After `not` or `except`, those in the rest of
    the sentence are not asked for."""
    wanted, named, unwanted = {}, False, False
    for raw, word in split_words(_APOSTROPHE.sub("", message)):
        found = _path(word, message)
        if found is not None:
            path, of = found
            named = True
            if not unwanted and (None in (site, of) or site == of):
                wanted[path] = None
        elif _NOT.search(word):
            unwanted = True
        if raw.endswith((".", "?", "!")):
            unwanted = False
    return list(wanted), named


def _path(word: str, message: str) -> tuple[str, str | None] | None:
    """The path in a word as a browser asks for it, and its site if the word is a URL."""
    of = None
    if not word.startswith("/"):
        if not named_last([word]) or _is_network(word):
            return None
        of = str(typed_target(word, [message]) or "")
        word = word if "://" in word else f"http://{word}"
    try:
        path = quote(urlsplit(word).path, safe="/%:@!$&'()*+,;=")
    except ValueError:
        return None
    return None if word.startswith("//") or path in ("", "/") or len(path) > _MAX_PATH else (path, of)


def _is_network(word: str) -> bool:
    try:
        return as_network(word) is not None
    except HostnameError:
        return False
