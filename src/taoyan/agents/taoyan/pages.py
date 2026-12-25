"""What a message says about pages: whether it asks for them, wants them left alone, or only names them. As for orders, these
rules only accept what they know, so words that nobody thought of never open a page."""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import IntEnum
from urllib.parse import quote, urlsplit

from taoyan.agents.taoyan.asking import (
    asks_about_it,
    asks_again,
    asks_for,
    is_about_a_site,
    is_order,
    is_understood,
    may_go_on,
    only_mentions,
    only_pages,
    opens_it,
    orders_it,
    reopens,
    says_it_changed,
)
from taoyan.agents.taoyan.exclusions import (
    DO,
    KINDS,
    OPEN,
    Excluded,
    Exclusions,
    cut,
    gives_a_reason,
    goes_on,
    is_request,
    leaves_an_area,
    leaves_it,
    says_no_more,
)
from taoyan.agents.taoyan.targets import is_network, named_last, typed_host, typed_target
from taoyan.agents.taoyan.words import FILE, LATER, LEAD, Part, is_caution, is_pasted, joined, limits, sentences
from taoyan.scope.hostname import HostnameError
from taoyan.scope.left_alone import ANY, page_key
from taoyan.scope.site import parse_site

_MAX_PATH = 200

# --- what limits something ---

# `no scan please` says nothing about pages.
_SCANS = frozenset("scan scans scanning".split())
_ABOUT_SCANS = _SCANS | frozenset("""no not dont do never need want to run start for a any the my this that port ports network device
    machine host wifi lan please just only now yet without and but so ok okay""".split())
# What refuses the pages that were talked about: `no`, `better not`, `just kidding`.
_REFUSAL = frozenset("""no nope nah not never dont do nto don it that this them these those yet now wait stop hold on please better
    rather lets let us never mind forget leave alone cancel open touch sorry hm hmm oh ok okay well but and just kidding joking
    scratch strike nvm undo thanks thank thx you need needed necessary thats its negative none nothing absolutely definitely way
    chance god hell""".split())
_NOES = frozenset("no nope nah not never dont nto negative none nothing".split())
_AGREED = frozenset("""yes yeah yep yup sure ok okay right alright exactly correct good fine great absolutely definitely of course please
    do that it so thanks thank thx you and""".split())
_IT = re.compile(r"\b(?:it|that|this|them|these|those|both|ones?)\b")
# In front of an order after `don't open /a, ...`, these show that it is another one. `visit /b or load /c` can belong to that.
_ANEW = frozenset(("but", "just", "only", "please", "then"))
_OTHER_STEP = re.compile(LEAD + r"(?:check|look|test|recon|inspect|analy[sz]e|review|examine|tell|show|see|compare|focus)\b")
_NAME, _HINT, _ORDER = range(3)         # with what a page is asked for: only its name, a hint, or an order or question
# A page with such a name may do just what a caution is about: `check /delete-user, but don't delete anything`.
_ACTS = re.compile(
    r"delet|remov|reset|wip(?:e|ing)|drop|clear|clean|purg|truncat|destroy|eras|kill|shut|stop|restart|reboot|(?:log|sign)[-_]?o(?:ut|ff)|"
    r"send|mail|notif|invit|publish|pay|charg|buy|purchas|checkout|cancel|subscri|disabl|enabl|activat|block|exec|cron|deploy|migrat|"
    r"seed|install|restor|backup|import|export|sync|flush|empty|trash|approv|confirm|trigger|generat|creat|updat|chang|modif|submit|"
    r"save|hook|(?<![a-z])(?:run|add|edit|set|do|call)(?![a-z])", re.IGNORECASE)

# --- before a message is read ---

class Only(IntEnum):
    """Whether no other pages are wanted than those that were asked for."""
    no = 0
    maybe = 1           # `nothing else`. Without a page that is asked for it means: no other step
    others = 2          # `no other pages`, than those of this message or of the one before
    none = 3            # `only the home page`, and what this message asks for


# How somebody says that, and what is left of it in the message.
_NO_OTHERS = (
    (Only.others, re.compile(
        rf"\bno (?:other|more|further) (?:{KINDS}|ones)\b|"
        rf"\b(?:leave|skip|ignore|avoid) (?:(?:all|the|any|every) )*(?:others?|rest of the) {KINDS}(?: alone| out)?\b|"
        rf"\b(?:do not|dont|never) {DO} (?:(?:any|the|all) )*(?:anything else|others?(?: {KINDS})?|rest)\b", re.IGNORECASE), " , "),
    (Only.maybe, re.compile(
        r"\bnothing (?:else|more)(?=\s*(?:$|[.,;!)]))|"
        r"\b(?:leave|skip|ignore|avoid) (?:(?:all|everything|the|any) )*(?:else|others?|rest)(?: alone| out)?\b", re.IGNORECASE), " , "),
    (Only.none, re.compile(
        rf"\b(?:do not|dont|never) (?:(?:{OPEN}|check|scan|crawl|access|look (?:at|into)|enter|follow|read|include) anything|"
        rf"{DO} (?:(?:any|the|all) )?(?:links?|pages?))(?=\s*(?:$|[.,;!)]))|"
        rf"\b(?:only|just) (?:{DO} )?(?:the |my )?(?:home|front|start|first|main) ?page\b|"
        r"\b(?:home|front|start|main) ?page only\b", re.IGNORECASE), " , "),
    (Only.others, re.compile(rf"\bonly (?=(?:{DO} )?(?:the |my )?(?:page |form on )?\S*/\w)", re.IGNORECASE), ""),
    (Only.others, re.compile(r"(?<!\S)((?=\S*/\w)\S++) only(?=\s*(?:$|[.,;!)]))", re.IGNORECASE), r"\1"))
_NOT_ONLY = re.compile(r"(?:\bnot|nt|\bnever) (?:[\w/]+ ){0,2}only\b", re.IGNORECASE)
_LOOK_ONLY = re.compile(r"\b(?:(?:just|only) )?look(?:ing)?,? (?:but )?(?:do not|dont|no) touch(?:ing)?\b(?=\s*(?:$|[.,;!)]))", re.IGNORECASE)
# These only stress what follows, and `don't forget /a` asks for it.
_STRESS = re.compile(r"\b(?:(?:make|be) sure (?:that )?(?:(?:you|to) )?|(?:do not|dont) forget to |remember to )", re.IGNORECASE)
_INCLUDE = re.compile(r"\b(?:do not|dont|never) (?:forget|skip|miss|omit|ignore|exclude|overlook|leave out)(?: about)? "
                      r"(?=(?:the |my |page |form |on )*(?:\S*/\w|[\w-]+\.(?:php|html?)\b))", re.IGNORECASE)
_NEW_ORDER = re.compile(rf"(?<!\s)\s+(?=and (?:please )?(?:{DO}|verify|confirm|summari[sz]e|review|audit|explain|describe)\b)", re.IGNORECASE)

# --- paths ---

# Not a page but many, such as `/users/{id}`, `/static/*` or `/reset*`.
_VARIABLE = re.compile(r"\{[^\s{}/]*\}?|<[\w:]+>|(?<=/):[a-z]\w*|\*+", re.IGNORECASE)
# On this computer, unless it is part of a URL.
_ON_DISK = re.compile(r"/(?:Users|Volumes|Applications|Library|System|etc|var|usr|opt|tmp|private/(?:etc|var|tmp)|root|srv|mnt|proc|"
                      r"s?bin|home/[^/]+)/")
_RELATIVE = re.compile(r"(?=.*[a-z]{2})[\w-]+(?:/[\w.-]+)+/?", re.IGNORECASE)          # `admin/reset`, but also `he/she`


class Said(IntEnum):
    """What a message says about a page. If it says several things, the last of these counts."""
    named = 0           # no more than that it exists
    asked = 1           # a question about it, or a hint
    ordered = 2         # to open it
    limited = 3         # something is not wanted, and it may be this page
    left = 4            # clearly to be left alone


@dataclass(frozen=True)
class Offer:
    """What TaoYan said about pages right before a message: `There is /a. Shall I open it?`"""
    pages: tuple[str, ...] = ()
    asks: bool = False          # whether to open them,
    leaves: bool = False        # or to leave them alone


@dataclass
class Read:
    """What one message says about pages."""
    pages: dict[str, tuple[Said, str]] = field(default_factory=dict)        # by `page_key`, with the path as it is written
    named: bool = False                                 # whether it names any page, also of another site
    limits: list[str] = field(default_factory=list)     # sentences that limit something else
    only: Only = Only.no
    refuses: bool = False                               # what was said before
    it: list[str] = field(default_factory=list)         # what `open it` can mean, apart from the site, or a `yes`
    rest: str | None = None                             # the message without the wishes above, if it says any of them

    def note(self, path: str, said: Said) -> None:
        before = self.pages.get(page_key(path), (said, path))
        self.pages[page_key(path)] = max(before[0], said), before[1]


def offer(reply: str, site: str | None) -> Offer:
    """What TaoYan said last about pages of `site`."""
    reader, last = _Reader(reply, site), Offer()
    for parts in sentences(reader.message):
        pages = tuple(reader.pages(parts))
        if any(part.asks for part in parts) and (pages or any(_IT.search(part.text) for part in parts)):
            leaves = any(map(limits, parts))
            last = Offer(pages or last.pages, not leaves, leaves)
        elif pages:
            last = Offer(pages)
    return last


def read(message: str, site: str | None, before: Sequence[str] = (), offered: Offer = Offer()) -> Read:
    """What a message says about the pages of `site`. If it names none, `it` can mean those that TaoYan offered, or else
    those that the owner named `before`."""
    reader = _Reader(message, site, before, offered)
    found = [cut(parts) for parts in sentences(reader.message)]
    for parts, following in zip(found, [*found[1:], None]):
        reader.sentence(parts, following is not None and only_pages(following[0]))
    return reader.finish()


@dataclass(frozen=True)
class _Path:
    at: int             # which word of the part it is
    path: str
    here: bool          # one of the site
    can_be: bool        # one of the site if it is not to be opened: then a doubt closes it
    sure: bool          # `/admin/reset`. Not `admin/reset`, which could be meant like `he/she`


class _Reader:
    """Goes over a message once, and keeps what one part means for those after it."""

    def __init__(self, message: str, site: str | None, before: Sequence[str] = (), offered: Offer = Offer()) -> None:
        self._read, self._pasted, self._site, self._offered = Read(), is_pasted(message), site, offered
        self.message = self._in_plain_words(message)
        self._exclusions = Exclusions()
        self._last: list[str | None] = list(offered.pages or before)    # what `it` and `them` can mean. None is a page of another site
        self._mentioned: list[str] = []                 # what `is it safe?` can ask for
        self._nearest: list[str] = []                   # what `check it` means
        self._words: set[str] = set()
        self._hesitates = False
        self._changed: list[str] = []                   # what `recon again` is about,
        self._again = False                             # if the message says that too
        self._understood = True
        self._limited = False       # something is not wanted, until something new begins
        self._complete = False      # the last sentence left pages alone, and nothing else
        # Something was left alone or offered right before, so `it wipes all` can be the reason.
        self._explains = offered.asks or offered.leaves
        self._whole = False         # a sentence without a page limits all pages of the message
        self._caution = _NAME                           # with one, a page has to be asked for with more than this
        self._how: dict[str, int] = {}                  # how each page is asked for
        self._rest: list[str] = []
        self._shorter = False

    def _in_plain_words(self, message: str) -> str:
        text = re.sub(r"\S*/\S*", lambda m: _with_any(m[0]), _LOOK_ONLY.sub(" , dont change anything , ", joined(message)))
        for only, pattern, instead in _NO_OTHERS if not _NOT_ONLY.search(text) else ():
            text, times = pattern.subn(instead, text)
            self._read.only = max(self._read.only, only if times else Only.no)
        return _NEW_ORDER.sub(" , ", _INCLUDE.sub("check ", _STRESS.sub("", text)))

    def sentence(self, parts: Sequence[Part], list_follows: bool) -> None:
        mark = "?" if any(part.asks for part in parts) else "."
        self._words.update(word for part in parts for word in part.plain)
        self._hesitates = self._hesitates or any(limits(part) or re.search(LATER, part.text) for part in parts)
        if is_request(parts[0]):
            parts = [replace(part, asks=False) for part in parts]
        paths = [self._paths(part) for part in parts]
        lists = [only_pages(part) for part in parts]
        excluded = self._exclusions.find(parts, lists, list_follows)
        cautions = [is_caution(part) for part in parts]
        understood = [is_understood(part) or caution for part, caution in zip(parts, cautions)]
        stopped, explained = self._limits_all(parts, paths, excluded, cautions)
        kept = [part for part, found, here, is_list in zip(parts, paths, excluded, lists) if not (
            here.pages and (is_list or says_no_more(part)) or not found and (
                here.heading or (explained and gives_a_reason(part)) or (leaves_an_area(part) and says_no_more(part))))]
        self._shorter = self._shorter or len(kept) < len(parts)
        self._rest += [_text(kept) + mark] if kept else []
        # What stands after each part: whether that is understood, whether it is about later, and whether an `or` goes on.
        clear, later, either = [True], [False], [False]
        for k in reversed(range(len(parts))):
            clear.append(clear[-1] if lists[k] else understood[k])
            later.append(later[-1] or ("/" not in parts[k].plain and re.search(LATER, parts[k].text) is not None))
            either.append(either[-1] or not {"or", "nor"}.isdisjoint(parts[k].plain))
        clear, later, either = clear[::-1], later[::-1], either[::-1]

        how = _NAME         # `/b` in `check /a, /b` is asked for like `/a`
        self._limited = lists[0] and self._limited and (not self._complete or goes_on(parts[0]))
        for k, (part, here) in enumerate(zip(parts, excluded)):
            still = self._limited and not _starts_anew(part, either[k])
            limited = still or limits(part) or here.maybe or stopped or (k > 0 and bool(excluded[k - 1].pages) and may_go_on(part))
            self._limited = still or (limits(part) and not cautions[k] and (here.goes_on or not here.pages))
            if not lists[k]:
                self._understood = understood[k] or here.complete
            asked = not (limited or self._pasted or later[k + 1]) and self._understood and (clear[k + 1] or not lists[k])
            for found in paths[k]:
                if found.at in here.pages:
                    said = Said.left
                elif limited:
                    said = Said.limited
                elif asked and (lists[k] or asks_for(part, found.at)):
                    said = Said.ordered if reopens(part) else Said.asked
                    how = how if lists[k] else _ORDER if is_order(part) or is_about_a_site(part) else _HINT
                    self._asked_with(how, found.path)
                else:
                    said = Said.named
                if found.here or (found.can_be and (said is Said.left or (said is Said.limited and found.sure))):
                    self._read.note(found.path, said)
            if asked:
                self._changed += [found.path for found in paths[k] if found.here and says_it_changed(part, found.at)]
                self._again = self._again or asks_again(part)
            if paths[k] and not self._pasted:
                self._mentioned = [found.path for found in paths[k] if found.here and not limited and only_mentions(part, found.at)]
                self._nearest = [found.path for found in paths[k] if found.here][-1:]
            elif asked and (orders_it(part) or asks_about_it(part)):
                for path in self._nearest if orders_it(part) else self._mentioned:
                    self._read.note(path, Said.ordered if orders_it(part) else Said.asked)
                    self._read.named = True
                    self._asked_with(_ORDER, path)
                if not self._read.named and opens_it(part):
                    self._read.it = list(filter(None, self._last))
        self._limited = self._limited or bool(excluded[-1].pages)       # for a list in the next sentence
        self._complete = excluded[-1].complete
        self._explains = bool(excluded[-1].pages) or self._complete or leaves_an_area(parts[-1])

    def finish(self) -> Read:
        found = self._read
        if self._shorter or found.only:
            found.rest = " ".join(self._rest)
        for path in self._changed if self._again else ():
            found.note(path, Said.asked)
            self._asked_with(_ORDER, path)
        for key, (said, path) in list(found.pages.items()):
            if self._whole or (self._caution > _NAME and Said.named < said < Said.limited and (
                    self._how.get(key, _NAME) < self._caution or _ACTS.search(path))):
                found.note(path, Said.limited)
        if (answer := self._answer()) is not None:
            for path in self._offered.pages:
                found.pages.setdefault(page_key(path), (answer, path))
        elif self._offered.asks and self._words <= _AGREED:
            found.it = list(self._offered.pages)
        if self._pasted:        # it is mostly not by the owner, so it only closes pages
            found.pages = {key: page for key, page in found.pages.items() if page[0] >= Said.limited}
            found.limits, found.only = [], Only.no
        return found

    def _asked_with(self, how: int, path: str) -> None:
        self._how[page_key(path)] = max(how, self._how.get(page_key(path), _NAME))

    def _answer(self) -> Said | None:
        """What the message says about the pages that TaoYan offered. It can only close them."""
        if self._offered.leaves:
            return Said.left if self._words <= _AGREED else Said.limited
        if self._offered.asks and self._words <= _REFUSAL and not self._words.isdisjoint(_NOES):
            return Said.left
        return Said.limited if self._offered.asks and self._hesitates else None         # `no, look at /login`

    def _limits_all(self, parts: Sequence[Part], paths: Sequence[Sequence[_Path]], excluded: Sequence[Excluded],
                    cautions: Sequence[bool]) -> tuple[bool, bool]:
        """Whether a part without a page limits the whole sentence, and whether something is left alone that a reason can be
        about. Notes what is left alone as `it`, and other limits."""
        stopped = noted = named = reason = False
        explained = any(here.pages for here in excluded) or (self._explains and any(map(gives_a_reason, parts)))
        refused: list[str | None] = []
        for part, found, here, caution in zip(parts, paths, excluded, cautions):
            if caution:         # `don't attack it` can also mean to leave the page out
                self._caution = max(self._caution, _ORDER if _IT.search(part.text) else _HINT)
                noted = True
                continue
            sure = [f.path if f.here or f.can_be else None for f in found if f.sure]
            if sure:
                self._last = (self._last if named else []) + sure
                named = True
            if self._last and not here.heading and (start := leaves_it(part)) is not None:
                explained = here.complete = True
                if self._offered.pages and not (named or self._read.named):
                    start = 0           # TaoYan may have named another page after the one that it asked about
                for path in filter(None, self._last[-start:]):
                    self._read.note(path, Said.left)
            elif not (sure or here.pages or here.heading) and limits(part):
                if set(part.plain) <= _REFUSAL:
                    if self._read.named or named:
                        refused = self._last
                    else:
                        self._read.refuses = True       # `no, look at /login`
                elif leaves_an_area(part):
                    noted = True
                elif gives_a_reason(part):
                    reason = True
                elif not set(part.plain) <= _ABOUT_SCANS or _SCANS.isdisjoint(part.plain):
                    stopped = noted = True
        if not explained:       # not in `no, leave /a alone, it wipes everything`
            stopped, noted = stopped or reason, noted or reason
            for path in filter(None, refused):
                self._read.note(path, Said.limited)
        self._read.named = self._read.named or named
        self._whole = self._whole or (stopped and not named)            # `Don't open these.`
        if noted:
            self._read.limits.append(_text(parts))
        return stopped, explained

    def pages(self, parts: Sequence[Part]) -> list[str]:
        """Those of the site that a sentence names."""
        return [found.path for part in parts for found in self._paths(part) if found.here]

    def _paths(self, part: Part) -> list[_Path]:
        found = []
        for i, word in enumerate(part.words):
            is_url = not word.startswith("/") and bool(named_last([word])) and not is_network(word, usable=False)
            sure = is_url or word.startswith("/") or FILE.fullmatch(word) is not None
            if (path := _path(word, is_url)) is not None and (sure or _RELATIVE.fullmatch(word)):
                here = self._site is None or not is_url or str(typed_target(word, [self.message])) == self._site
                found.append(_Path(i, path, here and sure, here or _can_be(typed_host(word), self._site), sure))
        return found


def _text(parts: Sequence[Part]) -> str:
    return ", ".join(" ".join(part.words) for part in parts)


def _path(word: str, is_url: bool) -> str | None:
    """The path in a word, as a browser asks for it."""
    if "/" not in word and not FILE.fullmatch(word):
        return None
    if is_url:
        word = word if "://" in word else f"http://{word}"
    elif not word.startswith("/"):
        word = "/" + word
    if word.startswith("//") or (not is_url and _ON_DISK.match(word)):
        return None
    try:
        path = quote(urlsplit(word).path, safe="/%:@!$&'()*+,;=")
    except ValueError:
        return None
    return None if path in ("", "/") or len(path) > _MAX_PATH else path


def _with_any(word: str) -> str:
    """`/users/{id}` and `/users/*` as `/users/%2A`, because marks around a word are taken away. So not `**/login**`."""
    at = word.find("/")
    if len(word) > 2 * _MAX_PATH or word[:at].endswith("*"):
        return word
    return word[:at] + _VARIABLE.sub(ANY, word[at:])


def _can_be(host: str, site: str) -> bool:
    """Whether a page in the URL of another site can be one of this run: the owner may leave the port out, and a public site
    can lead to another one."""
    try:
        there, here = parse_site(host), parse_site(site)
    except HostnameError:
        return False
    return (there.name == here.name and None in (there.port, here.port)) or not (there.local or here.local)


def _starts_anew(part: Part, either: bool) -> bool:
    """After `don't open /a`. An order has to say that it is another one: `visit /b or load /c` can still belong to that.
    `either`: an `or` stands in the rest of the sentence."""
    if is_order(part):
        return part.plain[0] in _ANEW or (not either and _OTHER_STEP.match(part.text) is not None)
    return is_about_a_site(part) and (part.asks or part.plain[0] not in ("which", "who"))      # `, which mails everyone,`
