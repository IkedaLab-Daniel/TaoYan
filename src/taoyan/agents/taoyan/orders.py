"""Which message orders a recon or scan of one target so clearly that no model is needed. These rules only accept what they
know. All else is left to the front model, which costs one request, while a wrong guess would contact something that nobody
asked for. What they find still goes through every check."""
from __future__ import annotations

import re

from taoyan.agents.taoyan.asking import is_about_a_site, only_pages
from taoyan.agents.taoyan.front import Move
from taoyan.agents.taoyan.pages import read
from taoyan.agents.taoyan.targets import NETWORK, asks_for_scan, is_network, named_last, scan_target, typed_target
from taoyan.agents.taoyan.words import (
    APP,
    LATER,
    LEAD,
    NAMES,
    POLITE,
    is_pasted,
    is_question,
    limited_as_a_whole,
    limits,
    sentences,
)

_APOSTROPHE = re.compile(r"(?<=[a-z])['’](?=[a-z])", re.IGNORECASE)
_AND = re.compile(r"\s(?:and|then)\s", re.IGNORECASE)

# An attack starts with a recon, or with a scan of a network. `attack on my network!` reports one.
_HEAD = re.compile(rf"(?:(?:hi|hey|hello|ok|okay|yes|now|then|so|and|also|please|pls|{NAMES}|just|quickly|go|lets|let us|"
                   r"(?P<asks>(?:can|could) (?:you|u))|i(?:d| would)? (?:want|need|like)(?: you)?(?: to)?|do|run|start|make|"
                   r"perform|first|an?|another|new|quick|full|port|(?P<network>network(?! attack)))\b[\s,.!:]*)*"
                   r"(?P<verb>reconn?|scan|attack(?!\s+(?:on|of|in|at|from|by|for)\b))\b", re.IGNORECASE)
# What can stand between `scan` and its target. Between `recon` and its target it is `APP`.
_DEVICE = frozenset("""of on at in for the my our a an this please and all every open port ports services vm virtual machine
    device host computer laptop pc mac macbook server box kali linux ubuntu debian windows raspberry pi phone printer router tv
    nas other second new old own ip address local running""".split())
_NETWORK = re.compile(r"(?:\s+test\b[,.:]?(?:\s+attack\b)?)?\s+" + NETWORK, re.IGNORECASE)
_PORT = re.compile(r"\W{0,3}(?:(?:on|at)\s+)?port\s*[:#]?\s*[0-9]+\b", re.IGNORECASE)
# What can follow the target: each part of it has to be one of these, or a question about a page.
_REQUEST = re.compile(r"(?:please|pls|plz|ok|okay|thanks)")
_TELL = re.compile(LEAD + r"(?:tell|show) (?:me|us)\b")
_MORE = re.compile(
    LEAD + r"(?:to )?(?:tell|show|find|list|check|see|look|give|report|describe|search|identify|summari[sz]e|note|test|inspect|"
           r"compare|focus|open|visit)\b|"
    r"for (?:me|us|my|our|the|an?|any|new|open|all|other|forms?|devices?|ports?|cookies|headers|hidden|services?|machines?)\b|"
    r"i (?:just |have |ve |already )?(?:hid|put|added|built|made|wrote|fixed|changed|updated|installed|created|moved|deployed|"
    r"forgot|(?:want|need|would like|d like) (?:to (?:know|see|find|check|look|test)|you to|all|the|a list))\b|"
    r"it (?:runs|uses|has an?|is my|is an?|is built|is written|is made)\b|its (?:my|an?|built|written|made)\b")
# About something that comes later, was done before, or is only thought about.
_DOUBT = re.compile(
    LATER + r"|\b(?:last|earlier|previous(?:ly)?|yesterday|ago|did|was|were|found|showed|shown|results?|fail(?:s|ed)|finished|"
    r"done|happen(?:s|ed)?|should|yet|cancel|said|says?|mean(?:s|t)?|typed|theory|would(?! like))\b", re.IGNORECASE)


def order(message: str) -> Move | None:
    """The recon or scan that `message` clearly orders."""
    text = _APOSTROPHE.sub("", message.strip())
    if is_pasted(text) or _DOUBT.search(text):
        return None
    rest = read(text, None).rest        # a run is told what to leave alone, so that needs no decision
    text = text if rest is None else rest
    if any(limits(part) for parts in sentences(text) for part in parts):
        return None
    head = _HEAD.match(text)
    named = named_last([text])
    if head is None or len(named) > 1:
        return None
    scan, asks = head["verb"].lower() == "scan", head["asks"] is not None
    # A recon of a network can only be a scan.
    if not named:
        network = _NETWORK.match(text, head.end())
        end = network.end() if network else head.end() if head["network"] else None
        return Move(action="scan") if end and _is_clear(text[end:], asks) else None
    at = text.find(named[0])
    between, rest = text[head.end():at], text[at + len(named[0]):]
    a_network = is_network(named[0])
    known = APP | _DEVICE | {"network", "wifi"} if a_network else _DEVICE if scan else APP
    if at < head.end() or not all(w in known for w in re.findall(r"[^\s,.:;!>`'\"*(-]+", between.lower())):
        return None
    if a_network:
        return Move(action="scan", target=named[0]) if _is_clear(rest, asks) else None
    site = typed_target(named[0], [text])
    if site is None:
        return None
    own_port = re.search(r":[0-9]", named[0]) is not None
    if scan:
        plain = site.local and not own_port and "/" not in named[0]
        return Move(action="scan", target=named[0]) if plain and _is_clear(rest, asks) else None
    if not own_port and (port := _PORT.match(rest)):
        rest = rest[port.end():]
    # A machine without a port can be meant for a scan, and `port 9000` for another target.
    if (site.local and site.port is None) or asks_for_scan(rest) or re.search(r"\bport\s*[0-9]", rest, re.IGNORECASE):
        return None
    if not _is_clear(rest, asks, pages=True):
        return None
    return Move(action="recon", target=named[0] if ":" in named[0] or not site.local else str(site))


def orders_scan(message: str, name: str) -> bool:
    """Whether the message itself orders a scan of this device, or with "" of the network. After something that a site or a
    device said could have led the model to it, only this counts."""
    read = sentences(message)
    if is_pasted(message) or _DOUBT.search(message) or any(limited_as_a_whole(parts) for parts in read):
        return False
    for part in (part for parts in read for part in parts):
        words = " ".join(part.words)
        for piece in (words, *_AND.split(words)):
            move = order(piece + "?" * part.asks)
            if move is not None and move.action == "scan" and scan_target(move.target, [piece]) == name:
                return True
        if name and is_question(part) and re.search(rf"\bports?\b.* {re.escape(name)}(?![\w:/.])", part.text):
            return True
    return False


def _is_clear(rest: str, asks: bool, pages: bool = False) -> bool:
    """Whether nothing after the target speaks against an order. `asks`: it began with `can you`."""
    if re.match(r"[`'\"*)\s]*\?", rest) and not asks:
        return False
    attached = re.match(r"[`'\"*)]*\s*\w", rest) is not None
    for part in (part for parts in sentences(rest) for part in parts):
        if pages and "/" in part.plain and is_about_a_site(part) and (part.asks or not attached):
            fits = True                 # `is /login safe?`
        elif pages and only_pages(part) and (asks or not part.asks) and part.plain[0] != "or":
            fits = True
        elif part.asks and not asks:
            fits = _REQUEST.fullmatch(part.text) or _TELL.match(part.text)
        else:
            fits = POLITE.fullmatch(part.text) or _MORE.match(part.text)
        if not fits:
            return False
        attached = False
    return True
