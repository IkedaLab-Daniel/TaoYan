"""Which pages robots.txt asks TaoYan not to open."""
from __future__ import annotations

from urllib.robotparser import RobotFileParser

NAME = "taoyan"


def rules_for_us(text: str) -> tuple[list[str], list[str]]:
    """The Disallow and Allow values that apply to TaoYan: those of a group that names it, or else
    those for every visitor. Rules for other bots do not count."""
    groups: dict[str, tuple[list[str], list[str]]] = {}
    names: list[str] = []
    in_rules = False
    for line in text.removeprefix("\ufeff").splitlines():
        key, _, value = (part.strip() for part in line.partition("#")[0].partition(":"))
        key = key.lower()
        if key == "user-agent":
            if in_rules:
                names, in_rules = [], False
            names.append(value.lower())
            groups.setdefault(names[-1], ([], []))
        elif key in ("disallow", "allow"):
            in_rules = True
            for name in names:
                if value:
                    groups[name][key == "allow"].append(value)
    return groups.get(NAME) or groups.get("*") or ([], [])


class Rules:
    """Python's own parser does the matching: wildcards, and the longest rule wins."""

    def __init__(self, disallowed: list[str] = (), allowed: list[str] = ()) -> None:
        self._parser = RobotFileParser()
        self._parser.parse(["User-agent: *", *(f"Disallow: {d}" for d in disallowed),
                            *(f"Allow: {a}" for a in allowed)])

    def allow(self, url: str) -> bool:
        return self._parser.can_fetch(NAME, url)
