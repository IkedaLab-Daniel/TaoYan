"""Which pages a message clearly wants left alone. These rules only accept what they know. Other words near a page that sound
like a limit are no clear wish, so then the owner is asked."""
from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from taoyan.agents.taoyan.targets import named_last
from taoyan.agents.taoyan.words import LEAD, Part

KINDS = r"(?:pages?|paths?|routes?|endpoints?|urls?|links?|forms?|buttons?|scripts?)"
_THE = r"(?:the|my|our|this|that|these|those|any|all|every)"
_NAMES = (rf"(?:(?:{_THE} (?:(?!{KINDS}\b)[\w-]+ ){{1,2}}{KINDS}|{_THE}|{KINDS}|a|an|of|is|are|things?|everything|anything|whatever|"
          r"what|under|below|in|inside|behind|at|on|to|called|like|eg|e\.g|i\.e|either|both|following|whole|entire) )*+")
SOME = (rf"{_NAMES}/(?: (?:(?:and|or|nor|plus|also) )*+{_NAMES}/)*+"                       # `the page /a and /b`
        rf"(?: (?:{KINDS}|folder|directory|section|area|part))*+")
_IT = rf"(?:(?:any|all|either|one) of )?(?:it|that|this|them|these|those|both)(?: (?:ones?|two|{KINDS}))?+(?! \w+ing\b)"
_AREA = (rf"(?:(?:the|my|our|any|all) )*+(?!{KINDS}\b|other|rest)[\w-]+(?: [\w-]+)? "
         rf"(?:area|section|part|panel|side|stuff|{KINDS})")

_MODAL = r"(?:must|should|shall|may|would|need|can|could)"
_NOT = (rf"(?:(?:do|did|{_MODAL}) ?(?:not|nto|nt)|cant|cannot|never|not|no need|(?:not allowed|forbidden) to|"
        r"under no circumstances|by no means|on no account) "
        r"(?:(?:to|ever|even|you|dare|please|want|need|have|like|try|bother to|allowed|under any circumstances) )*+")
OPEN = (r"(?:open|visit|request|load|call|fetch|click(?: on)?|go (?:to|on|into|near|anywhere near)|"
        r"(?:send|make) (?:(?:a|an|any) )?requests? (?:to|for))")
_DOING = (r"(?:open|touch|visit|request|load|call|hitt|check|scann|test|crawl|access|fetch|us|enter|follow|attack|prob|runn|"
          r"trigger|execut|includ|click|look|go)ing(?: (?:on|at|to|into|near))?")
DO = (rf"(?:{OPEN}|touch|hit|check|scan|test|crawl|access|trigger|execute|(?:look|dig) (?:at|into)|(?:mess|play|bother) with|"
      rf"(?:bother|think (?:of|about)) {_DOING}|"
      r"use|try|enter|follow|attack|probe|run|include|recon|read|press|do anything (?:with|on|at|to|in))")
_DONE = (r"(?:opened|touched|visited|requested|loaded|called|hit|checked|scanned|tested|crawled|accessed|fetched|used|followed|"
         r"attacked|probed|run|triggered|executed|included|clicked|looked at)")
_AWAY = r"(?:(?:keep|stay|steer)(?:ing)? (?:away|clear|off|out)(?: (?:from|of))?|(?:keep your )?hands off(?: of)?)"
_BUT = (r"(?:skip(?:ping)?|avoid(?:ing)?|refrain(?:ing)? from|exclud(?:e|ing)|omit(?:ting)?|ignor(?:e|ing)|without|w/o|minus|except(?: for)?|"
        rf"(?:apart|aside) from|other than|save for|with the exception of|forget(?: about)?|never ?mind|{_AWAY})")
_ALONE = r"(?:alone|out|aside|be|in peace|closed|shut|untouched|unopened|as (?:it )?is|that way|like that|for (?:now|later))"
_MUST = r"(?:must|should|has to|have to|needs? to)"
_PART_OF_IT = r"(?:in scope|part of (?:this|the|my|our) (?:test|recon|scan|check|scope))"
_NO_GO = rf"(?:off[ -]limits|taboo|out of (?:bounds|scope)|not {_PART_OF_IT}|a no[ -]?go|excluded|left (?:alone|out)|not to be {_DONE})"
_OUT = r"(?:excluded|skipped|avoided|omitted|ignored|left (?:alone|out|closed))"
_END = r"(?= (?:please|pls|plz|now|ok|okay|at all|ever|today|tonight|for now|this time|either|too|thanks|thx|by you|though)\b|$)"
_EVERY = rf"(?:everything|anything|all|whatever|(?:every|any|each|all)(?: the)? {KINDS})"


def _leaving(pages: str, do: str, but: str) -> re.Pattern[str]:
    """Clear words that leave `pages` alone."""
    return re.compile("|".join((
        rf"\b(?P<do>{_NOT}{do} {pages})",                                       # don't open /a
        rf"\b(?:leav(?:e|ing)|let|keep(?:ing)?) {pages} {_ALONE}\b",
        rf"\bleav(?:e|ing) (?:(?:alone|out|aside) {pages}|{pages}$)",
        rf"\b{but} (?:{_DOING} )?{pages}",                                      # skip /a
        rf"\b{_EVERY} (?:besides|bar) {pages}",
        rf"\b(?:not|no|nor) {pages}{_END}",
        rf"\b(?:do not|dont|never) (?:want|need) {pages} (?:to (?:be|get) )?{_DONE}\b",
        rf"^{LEAD}{pages}(?: (?:is|are|{_MUST} (?:be|stay|remain)|stays?|remains?))? {_NO_GO}{_END}",
        rf"^{LEAD}{pages} (?:{_MUST} (?:be|stay|remain)|stays?|remains?) (?:closed|shut|untouched|unopened){_END}",
        rf"^{LEAD}{pages} (?:isnt|arent) {_PART_OF_IT}{_END}",
        rf"^{LEAD}(?:with {pages}|{pages} (?:is to|{_MUST}|can|may) be) {_OUT}{_END}",
        rf"^{LEAD}{pages} (?:(?:is|are|do|does|{_MODAL}) ?(?:not|nt)|(?:is |are |{_MODAL} )?never) (?:(?:to|ever|be|get|need|have) )*{_DONE}{_END}")))


_LEAVE = _leaving(SOME, DO, _BUT)
_LEAVE_IT = _leaving(rf"(?:its(?= {_NO_GO})|{_IT})", DO, rf"(?:skip|avoid|exclude|omit|ignore|{_AWAY})")
_LEAVE_AREA = _leaving(_AREA, DO, _BUT)
_ALL_OF_THEM = re.compile(r"\b(?:them|these|those|both)\b")
# `leave /a, /b and /c alone` is cut at its commas: this is its first part, and its last one.
_BEGINS = re.compile(rf"\b(?:leave|let|keep) (?:{SOME}|{_AREA})$")
_ENDS = re.compile(rf"(?:(?:(?:and|or) )?{SOME} )?{_ALONE}\b")
# Before a list of pages, as in `Off limits: /a, /b`, or after one, as in `/a (skip)`.
_HEADING = re.compile(
    rf"{LEAD}(?:{_NOT}{DO}(?: (?:up|any|of|these|those|this|the|following|list|{KINDS}))*|leave (?:these )?(?:alone|out)|"
    rf"{_BUT}(?: (?:these|those|the|following|list|{KINDS}))*|(?:is |are )?(?:excluded|closed|forbidden|blocked|taboo|"
    r"off[ -]limits|(?:a )?no[ -]?go)|exclusions?|exceptions?|black ?list(?:ed)?|(?:out of|not in) scope)")
_BARE = re.compile(rf"{LEAD}(?:{_NOT}{DO}(?: up)?|leave (?:alone|out)|{_BUT}|(?:is |are )?(?:excluded|forbidden|taboo|off[ -]limits))")
_REASON = re.compile(LEAD + r"(?:it|its|that|this|they|these|which|because|since|as|otherwise)\b")       # it wipes everything
_ALL = re.compile(rf"\b{_EVERY}$")         # but /a
_ALSO = re.compile(r"^(?:also|and|or|nor|neither|plus)\b|\b(?:too|as well|either)$")
_THESE = re.compile(rf"\b(?:these|those|following|list|{KINDS})$")
_BARE_URL = re.compile(r"\w+://[^/]*/?")
_SUBJECT = re.compile(LEAD + SOME)
_AND_ALSO = re.compile(rf"(?: (?:and|or|nor|also|plus) {SOME}(?: (?:too|as well|either))?)+")        # leave /a alone and /b too

# What can stand before such words: `I want you to never open /a`, but not `users must not open /a`.
_BEFORE = frozenset("""and but so then also please pls plz now just only ok okay well hi hey hello yes no btw first again can could you u
    id lets this time remember
    i we want need like would d should must shall said say mean meant told prefer rather to that the recon reconn scan check look at
    open visit go all every any of on my our app site website page pages link links everything anything whatever try really course
    always taoyan while by do""".split())
# `I never open /a` is no wish, apart from `I don't want you to open /a`.
_ABOUT_ME = re.compile(r"\b(?:i|we) (?!(?:(?:just|also|really|d|would|do not|dont|never) )*(?:want|need|like|prefer|said|say|mean|"
                       r"meant|told|rather)\b)")
_IT_IS = re.compile(r"\b(?:it is|its|there is|theres|you are|youre) $")      # not allowed to open /a
_ASKS = re.compile(LEAD + r"+(?:is|are|do|does|did|will|would|can|could|should|has|have|was|were|what|which|why|how|when|where|who|if)"
                          r"\b(?! n(?:ot|to)\b)")
# What can stand around them if a part says nothing else.
_POLITELY = frozenset("""and but so then also please pls plz just only ok okay well hi hey hello no btw first can could would you u i id
    we want need like to that the too either thanks thank thx now at all for this time today""".split())
_REQUEST = re.compile(r"(?:\w+ ){0,3}?(?:can|could|would|will) (?:you|u)\b")
_AGREED = re.compile(r".* (?:ok|okay|alright|right|yes|please)$")                       # skip /a, ok?
_CLAUSE = re.compile(r"\b(?:so|and|but|then|please|therefore)\b")


@dataclass
class Excluded:
    """What a part of a sentence says about pages that are to be left alone."""
    pages: set[int] = field(default_factory=set)        # where in the part they stand
    goes_on: bool = False       # the next part can belong to it too: `don't open /a, visit /b`
    heading: bool = False       # it says that about a list of pages before or after it
    complete: bool = False      # it says that about pages before it, so not about the next sentence
    maybe: bool = False         # its pages can belong to such a list


class Exclusions:
    """Reads a message sentence by sentence, because a list of pages can go on in the next one."""

    def __init__(self) -> None:
        self._listed = self._headed = False     # whether such a list goes on, and whether a heading began it

    def find(self, parts: Sequence[Part], lists: Sequence[bool], list_follows: bool) -> list[Excluded]:
        """`lists` says which parts only name pages, `list_follows` whether the next sentence begins with such a part."""
        found = [Excluded() for _ in parts]
        listed = self._listed and (self._headed or goes_on(parts[0]))
        unsure = False
        begin: int | None = None        # of `leave /a, /b and /c alone`
        for k, (part, here) in enumerate(zip(parts, found)):
            if lists[k] and listed and not part.asks:
                here.pages = pages_in(part)
            else:
                here.pages, here.goes_on = _left_in(part, k > 0 and _ALL.search(parts[k - 1].text) is not None)
            unsure = unsure and lists[k]
            here.maybe = here.maybe or unsure
            before, after = _is_about(parts, lists, k, list_follows)
            if (start := _BEGINS.search(part.text)) and _is_said_to_us(part, start):
                begin = k
            elif begin is not None and _ENDS.match(part.text):
                for i in range(begin, k + 1):
                    found[i].pages = pages_in(parts[i])
                    found[i].heading = not found[i].pages
                begin = None
            elif before and after:      # `/a, hands off, /b`
                here.heading = unsure = True
                next(found[i] for i in reversed(range(k)) if _names_a_page(parts[i])).maybe = True
            elif before and lists[k - 1]:
                here.heading = here.complete = True
                _mark_before(found, parts, lists, k)
            elif after:
                here.heading = True
            elif not lists[k]:
                begin = None
            if here.pages and not lists[k] and _SUBJECT.match(part.text):       # `/a, /b and /c are off limits`
                _mark_before(found, parts, lists, k)
            begins = here.heading and after and not before
            self._headed = begins or (self._headed and lists[k])
            listed = begins or bool(here.pages)
        self._listed = listed
        return found


def _is_about(parts: Sequence[Part], lists: Sequence[bool], k: int, list_follows: bool) -> tuple[bool, bool]:
    """If part `k` is one like `don't open`, without a page: whether it means those before it, and the list after it."""
    part, last = parts[k], k == len(parts) - 1
    after = list_follows if last else lists[k + 1]
    if "/" in part.plain:
        return False, False
    if after and leaves_an_area(part):          # `skip the reset page (/reset-db)`
        return False, True
    if not _HEADING.fullmatch(part.text):
        return False, False
    if after and (part.colon or _THESE.search(part.text)):
        return False, True
    before = any(map(_names_a_page, parts[:k]))
    return before, after and not (before and last)


def _mark_before(found: Sequence[Excluded], parts: Sequence[Part], lists: Sequence[bool], k: int) -> None:
    """The list of pages right before part `k` belongs to it, if nothing else can be meant."""
    first = k
    while first > 0 and lists[first - 1]:
        first -= 1
    for i in range(first, k):
        if first == 0 or i == k - 1 and "/" not in parts[k].plain:
            found[i].pages = pages_in(parts[i])
        else:
            found[i].maybe = True


def _names_a_page(part: Part) -> bool:
    return any(plain == "/" and not _BARE_URL.fullmatch(word) for plain, word in zip(part.plain, part.words))


def goes_on(part: Part) -> bool:
    """Whether it adds to the sentence before: `also /b`"""
    return _ALSO.search(part.text) is not None


def pages_in(part: Part) -> set[int]:
    return {i for i, word in enumerate(part.plain) if word == "/"}


def cut(parts: Iterable[Part]) -> list[Part]:
    """`check /a skip /b` as two parts, although no comma stands there."""
    found: list[Part] = []
    for part in parts:
        match = _LEAVE.search(part.text)
        if match and "/" in part.text[:match.start()] and _is_said_to_us(part, match):
            at = part.text.count(" ", 0, match.start())
            if any("/" == word and not named_last([written]) for word, written in zip(part.plain[:at], part.words)):
                found.append(Part(part.words[:at]))
                part = Part(part.words[at:], part.asks, part.colon)
        found.append(part)
    return found


def is_request(part: Part) -> bool:
    """`can you ...`, so a question mark after it means nothing."""
    return _REQUEST.match(part.text) is not None


def leaves_it(part: Part) -> int | None:
    """If the part leaves alone what was named before it: 1 for `it`, 0 for `them`, which is all of it."""
    if _BARE.fullmatch(part.text):          # `stay away`
        return 1
    match = _LEAVE_IT.search(part.text)
    return None if match is None or not _is_said_to_us(part, match) else 0 if _ALL_OF_THEM.search(match[0]) else 1


def gives_a_reason(part: Part) -> bool:
    """Whether it can only say why a page is left alone: `it wipes everything`."""
    return _REASON.match(part.text) is not None


def leaves_an_area(part: Part) -> bool:
    """Whether it is about another part of the site, and so not about a page that is named: `leave the admin area alone`."""
    return _LEAVE_AREA.search(part.text) is not None


def says_no_more(part: Part) -> bool:
    """Whether it leaves pages or an area alone, and that is all it says."""
    rest = _LEAVE_AREA.sub(" ", _LEAVE.sub(" ", part.text))
    return _ENDS.fullmatch(part.text) is not None or (rest != part.text and _POLITELY.issuperset(rest.split()))


def _left_in(part: Part, after_all: bool) -> tuple[set[int], bool]:
    """Where in the part the pages stand that are clearly left alone, and whether that can go on in the next part.
    `after_all`: the part before ends with a word such as `everything`."""
    if after_all and re.fullmatch(rf"but {SOME}{_END}.*", part.text):
        return pages_in(part), False
    found, open_end, seen = set(), False, 0
    for match in _LEAVE.finditer(part.text):
        if _is_said_to_us(part, match, seen):
            seen = match.end()
            end = len(part.text) if _AND_ALSO.fullmatch(part.text, match.end()) else match.end()
            first, end = (part.text.count(" ", 0, at) for at in (match.start(), end))
            found |= {i for i in pages_in(part) if first <= i <= end}
            open_end = match["do"] is not None
    return found, open_end


def _is_said_to_us(part: Part, match: re.Match[str], start: int = 0) -> bool:
    """Whether it is an order to TaoYan, and not a question or about somebody else. `start`: where the last one ended."""
    if _ASKS.match(part.text) or (part.asks and not _AGREED.match(part.text)):
        return False
    before = part.text[start:match.start()]
    if not re.match(_MODAL, match[0]):      # `users can log in and must not open /a`: that is still about them
        before = _IT_IS.sub("", _CLAUSE.split(before)[-1])
    return not _ABOUT_ME.search(before + match[0]) and all(
        word in _BEFORE or word == "/" or named_last([word]) for word in before.split())
