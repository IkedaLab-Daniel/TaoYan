"""Decides which files a page gets while it is open in the browser."""
from __future__ import annotations

from collections.abc import Callable

from taoyan.scope.hostname import HostnameError
from taoyan.scope.site import Site, site_of
from taoyan.tools.browser import Asked, Given
from taoyan.tools.results import BrowserFact
from taoyan.tools.site_client import Fetched

_NEEDED = frozenset({"script", "fetch", "xhr"})     # what builds a page; pictures and the like do not
_MAX_ELSEWHERE = 10


class PageFiles:
    """Answers what the page asks for: plain GETs of its own site, each through `get`, and nothing else."""

    def __init__(self, page: Fetched, site: Site, get: Callable[[str], Fetched | None]) -> None:
        self._page: Fetched | None = page
        self._site, self._get = site, get
        self._files = self._missing = self._sends = 0
        self._elsewhere: dict[str, None] = {}
        self.moves: list[str] = []          # where the page tried to go

    def __call__(self, asked: Asked) -> Given | None:
        if self._page is not None and asked.moves:          # the first question: the page itself
            page, self._page = self._page, None
            return _given(page)
        if asked.method != "GET":
            self._sends += 1
        elif asked.moves:
            self.moves.append(asked.url)
        elif asked.kind == "stylesheet":
            return Given(200, "text/css", b"")              # some apps do not start if one fails
        elif asked.kind in _NEEDED:
            return self._file(asked.url)
        return None

    def _file(self, url: str) -> Given | None:
        if not self._site.covers(url):
            self._note_elsewhere(url)
            return None
        file = self._get(url)
        if file is None:
            self._missing += 1
            return None
        self._files += 1
        return _given(file)

    def _note_elsewhere(self, url: str) -> None:
        try:
            there = site_of(url)
        except HostnameError:
            return
        if len(self._elsewhere) < _MAX_ELSEWHERE:
            self._elsewhere[str(there if there.local and there.port != 80 else Site(there.name))] = None

    def fact(self, problem: str | None = None) -> BrowserFact:
        return BrowserFact(files=self._files, missing=self._missing, sends=self._sends,
                           elsewhere=list(self._elsewhere), problem=problem)


def _given(file: Fetched) -> Given:
    return Given(file.status, file.header("content-type") or "", file.body, file.header("content-security-policy"))
