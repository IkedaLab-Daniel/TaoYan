"""What the owner wants from all they wrote in a chat: which pages to open first, which to leave alone, and which only they can
decide about."""
from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

from taoyan.agents.taoyan.pages import ANY, Only, Read, Said, read
from taoyan.agents.taoyan.targets import named_last
from taoyan.agents.taoyan.words import is_pasted
from taoyan.scope.left_alone import LeftAlone, page_key

_PAGES, _MESSAGES = 10, 3
_MANY = 200


@dataclass(frozen=True)
class Wishes:
    """What the owner's words say about the pages of one site."""
    asked: list[str]            # to be opened first
    left_alone: LeftAlone       # never to be opened
    unclear: list[str]          # named, but not whether to open them
    limits: list[str]           # sentences that limit something without naming a page
    only: bool                  # no other pages than those asked for


def wishes(messages: Sequence[str], site: str, opened: Collection[str] = (),
           answers: Iterable[tuple[int, str, bool]] = ()) -> Wishes:
    """What all messages of the owner say, the newest last. `opened` are pages that TaoYan opened in this chat already. An
    answer is what the owner said when asked about a page: after how many messages, the page, and whether to open it."""
    left: dict[str, str] = {}           # by `page_key`, as the next two
    wanted: dict[str, str] = {}
    unclear: dict[str, str] = {}
    known, found, last = set(map(page_key, opened)), [], []

    def put(where: dict[str, str], path: str) -> None:
        for pages in (left, wanted, unclear):
            pages.pop(page_key(path), None)
        if where is left:               # with all that was asked for in there until now
            for key in [key for key, other in wanted.items() if LeftAlone((path,)).covers(other)]:
                del wanted[key]
        where[page_key(path)] = path

    for i, message in enumerate(messages, 1):
        here = read(message, site, last)
        found.append(here)
        if here.refuses:
            for path in [path for key, path in wanted.items() if path in last and key not in known]:
                put(unclear, path)
        before = LeftAlone(tuple(left.values()))
        for said, path in here.pages.values():
            if said is Said.left:
                put(left, path)
        now = LeftAlone(tuple(left.values()))
        for key, (said, path) in here.pages.items():
            if said is Said.ordered:
                put(wanted, path)
            elif said is Said.limited:
                if not _covers(before, path):
                    put(unclear, path)
            elif said is not Said.left:
                if _covers(now, path):          # a question alone does not open it again
                    put(unclear, path)
                elif said is Said.asked:
                    put(wanted, path)
                elif key not in wanted:
                    put(unclear, path)
        for number, path, yes in answers:
            if number == i:
                put(wanted if yes else left, path)
        last = [path for _, path in here.pages.values()] or last
    asked, only = _newest(messages, found)
    return Wishes([path for path in asked if page_key(path) in wanted][:_PAGES],
                  LeftAlone(tuple(left.values()), tuple(wanted.values())), list(unclear.values()),
                  [sentence for here in found for sentence in here.limits], only)


def asked_pages(messages: Sequence[str], site: str | None = None) -> list[str]:
    """The paths that the last of the owner's messages clearly asks for. If it names none, as in `yes, do that`, those of
    the one before it. With `site`, such as `localhost:8000`, not those in the URL of another one."""
    return _newest(messages, [read(message, site) for message in messages])[0][:_PAGES]


def _newest(messages: Sequence[str], found: Sequence[Read]) -> tuple[list[str], bool]:
    """The pages that the newest message asks for that says something about pages, and whether no others are wanted."""
    only = Only.no
    for i in reversed(range(max(0, len(messages) - _MESSAGES), len(messages))):
        here = found[i]
        if is_pasted(messages[i]):
            break
        only = max(only, here.only)
        if here.named or here.only is Only.none:
            asked = [path for said, path in here.pages.values() if said in (Said.asked, Said.ordered) and ANY not in path]
            return asked, only > (Only.no if asked else Only.maybe)
        if here.limits or here.refuses:
            break
        if named_last([messages[i]]) and named_last(messages[:i]):      # it is about another target than those before
            break
    return [], only > Only.maybe


def _covers(left: LeftAlone, path: str) -> bool:
    """In a list that nobody wrote by hand, to look for each page would take too long. Then it counts as left alone."""
    return len(left.paths) > _MANY or left.covers(path)
