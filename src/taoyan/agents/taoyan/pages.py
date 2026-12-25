"""Which pages the owner's words ask for. As for orders, these rules only accept what they know."""
from __future__ import annotations

import re
from collections.abc import Sequence
from urllib.parse import quote, urlsplit

from taoyan.agents.taoyan.targets import is_network, named_last, typed_target
from taoyan.agents.taoyan.words import (
    APP,
    LATER,
    LEAD,
    POLITE,
    Part,
    is_pasted,
    is_question,
    limited_as_a_whole,
    limits,
    sentences,
)

_PAGES, _MESSAGES, _MAX_PATH = 10, 3, 200
# A path is asked about if the word before it is one of these,
_ASKING = frozenset("""is are was were does do did has have can could isnt arent doesnt didnt hasnt wasnt what whats which who why
    how where wheres if whether wrong know tell check open visit see look test try inspect analyse analyze review examine read
    show describe find list load fetch attack recon reconn scan include compare investigate explore crawl go focus on at in under
    behind into inside through via including especially particularly specifically mainly mostly page pages form forms route
    endpoint url path""".split())
# apart from these,
_SKIPPED = frozenset("""the my our a an this that these those its it me us both new and or then also plus now please pls just only
    again there too as well thanks to of from for with about more all everything something anything""".split())
# and if every other word before it is known too, up to the one that begins a question.
_KNOWN = _ASKING | _SKIPPED | frozenset("""hi hey hello yes btw first ok okay so but i you u ve want need like would take give get
    run start make perform hid put added built made wrote fixed changed updated installed created moved deployed already dont not
    cant couldnt understand csrf xss token tokens cookie cookies header headers error errors field fields input inputs button
    buttons title content text script scripts code login signup register admin panel contact search upload shop store blog api home
    app site website hidden vulnerable secret broken weird strange missing closely carefully any some""".split())
_ASKS = frozenset("if whether what whats which who why how where wheres is are does did has isnt arent doesnt didnt".split())
_STEPS = frozenset("""tell check open visit see look test try inspect analyse analyze review examine read show describe find list
    load fetch attack recon reconn scan include compare investigate explore crawl go focus give report""".split())
_FILL = _SKIPPED | frozenset("""page pages form forms route endpoint url path on at including especially particularly
    specifically mainly mostly""".split())
# What can follow a path in an order, apart from another step and from `for ...`.
_AFTER = (_FILL | APP | frozenset("""in first next closely carefully thoroughly properly quickly once browser here ok okay
    yes""".split())) - _STEPS
_ORDER = re.compile(
    LEAD + r"(?:reconn?|scan|check|open|visit|look|see|test|try|inspect|analy[sz]e|review|examine|read|show|describe|find|list|"
           r"tell|give|attack|compare|investigate|explore|crawl|focus|go|get|start|run|do|perform|take a look|have a look)\b")
_HINT = re.compile(
    LEAD + r"(?:i (?:just |have |ve |already )?(?:hid|put|added|built|made|wrote|fixed|changed|updated|installed|created|moved|"
           r"deployed|want|need|would like|d like|see|get|(?:do not|dont|can ?not|cant|could not|couldnt) (?:see|find|get|"
           r"understand|know))\b|(?:my|the|our) (?:(?:app|site|website|shop|store|blog|api|project|login|admin|form|page) )+"
           r"(?:is|runs) (?:now |running |here )?(?:at|on|under) /$)")
# These are about what is done with a page, not about what is on it: `will you open /x?`, `tell me how to open /x`. The `+`
# takes a polite `can you` away from the start for good.
_ABOUT_US = re.compile(
    LEAD + r"+(?:(?:what|which|why|how|when|where) )?(?:is|are|am|do|does|did|will|would|can|could|may|should|have|has|had|was|were) "
           r"(?:i|you|u|we|someone|somebody|anyone|anybody|taoyan)\b")
_ACTING = re.compile(
    LEAD + r"+.*?(?:\bhow to\b|\b(?:i|you|u|we|ill|well|youll) (?:(?:can|could|should|may|must|would|will|have to|need to) )?"
           r"(?:open|visit|load|fetch|hit|call|go|use|touch|run|look)\b|"
           r"\b(?:opened|visited|requested|triggered|touched|called|crawled|scanned|looked)\b)")
# Not a page but a pattern, such as `/users/{id}` or `/static/*`.
_PATTERN = re.compile(r"/\S*(?:\{\S*|<[\w:]+>\S*|/:[a-z]\S*|/\*\S*|\*[\w/]\S*)|/\*\S*", re.IGNORECASE)
# On this computer, unless it is part of a URL.
_ON_DISK = re.compile(r"/(?:Users|Volumes|Applications|Library|System|etc|var|usr|opt|tmp|private/(?:etc|var|tmp)|root|srv|mnt|proc|"
                      r"s?bin|home/[^/]+)/")


def asked_pages(messages: Sequence[str], site: str | None = None) -> list[str]:
    """The paths that the last of the owner's messages clearly asks for. If it names none, as in `yes, do that`, those of
    the one before it. With `site`, such as `localhost:8000`, not those in the URL of another one."""
    for i in reversed(range(max(0, len(messages) - _MESSAGES), len(messages))):
        message = messages[i]
        if is_pasted(message):
            return []
        wanted, named = _pages(message, site)
        if named:
            return wanted[:_PAGES]
        if any(limits(part) for parts in sentences(message) for part in parts):
            return []
        if named_last([message]) and named_last(messages[:i]):      # it is about another target than those before
            return []
    return []


def _pages(message: str, site: str | None) -> tuple[list[str], bool]:
    """The paths that are clearly asked for, and whether there are any others."""
    wanted: dict[str, None] = {}
    unwanted: set[str] = set()
    named = whole = False
    limited, understood = False, True       # what stands before this part
    for parts in sentences(_PATTERN.sub(" ", message)):
        found = [[(i, *path) for i, w in enumerate(part.words) if (path := _path(w, message))] for part in parts]
        named = named or any(found)
        stopped = limited_as_a_whole(parts)
        whole = whole or (stopped and not any(found))       # `Don't open these.`
        limited = limited and only_pages(parts[0])
        for k, (part, paths) in enumerate(zip(parts, found)):
            # What is not wanted goes on until something new begins.
            limited = limits(part) or (limited and not _starts_anew(part))
            a_list = only_pages(part)
            if a_list:              # a list of pages means what stands around it
                following = next((p for p in parts[k + 1:] if not only_pages(p)), None)
                asked = understood and (following is None or _is_understood(following))
            else:
                asked = understood = _is_understood(part)
            postponed = any(re.search(LATER, p.text) for p in parts[k + 1:] if "/" not in p.plain)
            for i, path, of in paths:
                if stopped or limited:
                    unwanted.add(path)
                elif asked and not postponed and (a_list or _is_asked(part, i)) and (site is None or of in (None, site)):
                    wanted[path] = None
    return ([] if whole else [path for path in wanted if path not in unwanted]), named


def is_about_a_site(part: Part) -> bool:
    return is_question(part) and not _ABOUT_US.match(part.text)


def _is_understood(part: Part) -> bool:
    """Whether it is an order, a question, a hint, only names or only polite."""
    return any(p.match(part.text) for p in (_ORDER, _HINT)) or is_about_a_site(part) or _only_names(part) or (
        POLITE.fullmatch(part.text) is not None)


def _starts_anew(part: Part) -> bool:
    """After `don't open /a`. An order has to say that it is another one: `visit /b or load /c` can still belong to that."""
    if _ORDER.match(part.text):
        return part.plain[0] in ("but", "just", "only", "please", "then")
    return is_about_a_site(part) and (part.asks or part.plain[0] not in ("which", "who"))      # `, which mails everyone,`


def _is_asked(part: Part, i: int) -> bool:
    """Whether the words around the path at `i` ask about it."""
    before = [word for word, written in zip(part.plain[:i], part.words[:i]) if word != "/" and not named_last([written])]
    question = 0 if is_question(part) and not _ORDER.match(part.text) else next(
        (k for k, word in enumerate(before) if word in _ASKS), len(before))
    nearest = next((k for k in reversed(range(len(before))) if before[k] not in _SKIPPED), None)
    if (nearest is None or before[nearest] not in _ASKING or _ACTING.match(part.text)
            or not all(word in _KNOWN for word in before[:question])):
        return False
    # `tell me what you see and open /x`: the question ends before the last step
    is_step = before[nearest] in _STEPS and (nearest == 0 or before[nearest - 1] in ("and", "then", "or", "also"))
    return (question < len(before) and not is_step) or _goes_on(part, i)


def _goes_on(part: Part, i: int) -> bool:
    """Whether an order for the path at `i` is not taken back by what follows: `later`, `and you are fired`."""
    after = [word for word, written in zip(part.plain[i + 1:], part.words[i + 1:]) if word != "/" and not named_last([written])]
    new = next((k for k, word in enumerate(after) if word not in _AFTER), None)
    return re.search(LATER, " ".join(after)) is None and (
        new is None or after[new] in _STEPS or (new > 0 and after[new - 1] == "for"))


def _only_names(part: Part) -> bool:
    return all(word == "/" or word in _FILL or named_last([written]) for word, written in zip(part.plain, part.words))


def only_pages(part: Part) -> bool:
    """Whether it names pages, and says nothing else about them."""
    return "/" in part.plain and _only_names(part)


def _path(word: str, message: str) -> tuple[str, str | None] | None:
    """The path in a word as a browser asks for it, and its site if the word is a URL."""
    of = None
    if "/" not in word:
        return None
    if not word.startswith("/"):
        if not named_last([word]) or is_network(word, usable=False):
            return None
        of = str(typed_target(word, [message]) or "")
        word = word if "://" in word else f"http://{word}"
    elif _ON_DISK.match(word):
        return None
    try:
        path = quote(urlsplit(word).path, safe="/%:@!$&'()*+,;=")
    except ValueError:
        return None
    return None if word.startswith("//") or path in ("", "/") or len(path) > _MAX_PATH else (path, of)


