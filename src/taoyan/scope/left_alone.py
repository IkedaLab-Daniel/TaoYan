"""Pages that the owner wants left alone in a run, however an address for them is written."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from urllib.parse import unquote, urlsplit

ANY = "%2A"         # `*` in a path that somebody named
_ROUNDS = 3         # of decoding: a server does it once, and one behind another sometimes twice


@dataclass(frozen=True)
class LeftAlone:
    """`paths` are the pages as the owner names them. Each stands for all that is below it too, and for the same path in a
    folder, because the owner may not say in which one it is. A `*` is anything but a slash. `but` are pages in there that
    the owner asked for."""
    paths: tuple[str, ...] = ()
    but: tuple[str, ...] = ()

    def covers(self, url: str) -> bool:
        here = _names(urlsplit(url).path)
        return any(_page(path).search(here) for path in self.paths) and here not in map(_names, self.but)


def as_named(path: str) -> str:
    """`/users/*/delete`, for people"""
    return path.replace(ANY, "*")


def page_key(path: str) -> str:
    """The same for all spellings of one page."""
    return _names(re.split(r"[?#]", path, maxsplit=1)[0])


def _names(path: str) -> str:
    """The names in a path as a server can read them: decoded, in lower case, without parameters, dots and empty ones."""
    for _ in range(_ROUNDS):
        path = unquote(path)
    names: list[str] = []
    for name in path.casefold().replace("\\", "/").split("/"):
        name = name.partition(";")[0]
        if name == "..":
            names[-1:] = []
        elif name not in ("", "."):
            names.append(name)
    return "/".join(names)


@cache
def _page(path: str) -> re.Pattern[str]:
    names = page_key(path).split("/")
    while names and not names[-1].strip("*"):       # `/admin/*` is all of `/admin`
        names.pop()
    # After it comes nothing, a slash, or what does not make it another word: `/reset.php`, but not `/reset-help`.
    return re.compile(r"(?:^|/)" + "/".join(map(_name, names)) + r"(?![\w-])" if names else r"(?!)")


def _name(name: str) -> str:
    first, *rest = map(re.escape, name.split("*"))
    # The first place where a piece fits is as good as any later one, so nothing is tried twice.
    return first + "".join(f"(?>[^/]*?{piece})" for piece in rest[:-1]) + "".join(f"[^/]*{piece}" for piece in rest[-1:])
