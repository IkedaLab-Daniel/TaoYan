"""What a message asks for so clearly that no model is needed: a recon or scan of one target, and certain pages. These
rules only accept what they know. All else is left to the front model, which costs one request, while a wrong guess would
contact something that nobody asked for. What they find still goes through every check."""
from __future__ import annotations

import re
from collections.abc import Sequence
from urllib.parse import quote, urlsplit

from taoyan.agents.taoyan.front import Move
from taoyan.agents.taoyan.targets import asks_for_scan, named_last, scan_target, typed_target
from taoyan.agents.taoyan.words import LEAD, Part, is_pasted, is_question, limited_as_a_whole, limits, sentences
from taoyan.scope.hostname import HostnameError
from taoyan.scope.site import as_network

_PAGES, _MESSAGES, _MAX_PATH = 10, 3, 200
_APOSTROPHE = re.compile(r"(?<=[a-z])['’](?=[a-z])", re.IGNORECASE)
_AND = re.compile(r"\s(?:and|then)\s", re.IGNORECASE)

# --- orders ---

_HEAD = re.compile(r"(?:(?:hi|hey|hello|ok|okay|yes|now|then|so|and|also|please|pls|taoyan|just|quickly|go|lets|let us|"
                   r"(?P<asks>(?:can|could) (?:you|u))|i(?:d| would)? (?:want|need|like)(?: you)?(?: to)?|do|run|start|make|"
                   r"perform|first|an?|another|new|quick|full|port|(?P<network>network))\b[\s,.!:]*)*(?P<verb>reconn?|scan)\b",
                   re.IGNORECASE)
# What can stand between `recon` and its target, and between `scan` and its target.
_APP = frozenset("""test of on at in for the my our a an this please i attack check inspect map again php python django flask
    laravel wordpress node react vue web site website app apps application webapp server service shop store blog api page
    project backend frontend local running built made hosted deployed live dev new old own""".split())
_DEVICE = frozenset("""of on at in for the my our a an this please and all every open port ports services vm virtual machine
    device host computer laptop pc mac macbook server box kali linux ubuntu debian windows raspberry pi phone printer router tv
    nas other second new old own ip address local running""".split())
_NETWORK = re.compile(r"\s+(?:(?:my|our|the|this|whole|entire|full|complete|home|local|own|all|every|for|of|in|on|devices?|"
                      r"machines?|computers?|hosts?)\s+)*(?:networks?|wi-?fi|w?lan)\b", re.IGNORECASE)
_PORT = re.compile(r"\W{0,3}(?:(?:on|at)\s+)?port\s*[:#]?\s*[0-9]+\b", re.IGNORECASE)
# What can follow the target: each part of it has to be one of these, or a question about a page.
_POLITE = re.compile(r"(?:(?:and|again|now|right now|too|also|as well|please|pls|plz|thanks|thank you|thx|for (?:me|us)|ok|okay|"
                     r"quickly|asap|once more|hi|hey|hello|yes)(?: |$))+")
_REQUEST = re.compile(r"(?:please|pls|plz|ok|okay|thanks)")
_TELL = re.compile(LEAD + r"(?:tell|show) (?:me|us)\b")
_MORE = re.compile(
    LEAD + r"(?:to )?(?:tell|show|find|list|check|see|look|give|report|describe|search|identify|summari[sz]e|note|test|inspect|"
           r"compare|focus|open|visit)\b|"
    r"for (?:me|us|my|our|the|an?|any|new|open|all|other|forms?|devices?|ports?|cookies|headers|hidden|services?|machines?)\b|"
    r"i (?:just |have |ve |already )?(?:hid|put|added|built|made|wrote|fixed|changed|updated|installed|created|moved|deployed|"
    r"forgot|(?:want|need|would like|d like) (?:to (?:know|see|find|check|look|test)|you to|all|the|a list))\b|"
    r"it (?:runs|uses|has an?|is my|is an?|is built|is written|is made)\b|its (?:my|an?|built|written|made)\b")
# About something that comes later or only under a condition,
_LATER = (r"\b(?:when|once(?! more)|after|before|until|later|tomorrow|tonight|soon|wait|hold|eventually|someday|"
          r"(?:another|some|some other|next) (?:day|time|week|month|year)|"
          r"(?<!see )(?<!check )(?<!me )(?<!know )(?<!out )(?<!test )if)\b")
# or was done before, or is only thought about.
_DOUBT = re.compile(
    _LATER + r"|\b(?:last|earlier|previous(?:ly)?|yesterday|ago|did|was|were|found|showed|shown|results?|fail(?:s|ed)|finished|"
    r"done|happen(?:s|ed)?|should|yet|cancel|said|says?|mean(?:s|t)?|typed|theory|would(?! like))\b", re.IGNORECASE)


def order(message: str) -> Move | None:
    """The recon or scan that `message` clearly orders."""
    text = _APOSTROPHE.sub("", message.strip())
    if is_pasted(text) or _DOUBT.search(text) or any(limits(part) for parts in sentences(text) for part in parts):
        return None
    head = _HEAD.match(text)
    named = named_last([text])
    if head is None or len(named) > 1:
        return None
    scan, asks = head["verb"].lower() == "scan", head["asks"] is not None
    if not named:
        network = _NETWORK.match(text, head.end())
        end = network.end() if network else head.end() if head["network"] else None
        return Move(action="scan") if scan and end and _is_clear(text[end:], asks) else None
    at = text.find(named[0])
    between, rest = text[head.end():at], text[at + len(named[0]):]
    is_network = _is_network(named[0])
    known = _APP if not scan else _DEVICE | {"network", "wifi"} if is_network else _DEVICE
    if at < head.end() or not all(w in known for w in re.findall(r"[^\s,.:;!>`'\"*(-]+", between.lower())):
        return None
    if is_network:
        return Move(action="scan", target=named[0]) if scan and _is_clear(rest, asks) else None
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
        if pages and "/" in part.plain and _is_about_a_site(part) and (part.asks or not attached):
            fits = True                 # `is /login safe?`
        elif pages and _only_pages(part) and (asks or not part.asks) and part.plain[0] != "or":
            fits = True
        elif part.asks and not asks:
            fits = _REQUEST.fullmatch(part.text) or _TELL.match(part.text)
        else:
            fits = _POLITE.fullmatch(part.text) or _MORE.match(part.text)
        if not fits:
            return False
        attached = False
    return True


# --- pages ---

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
_AFTER = (_FILL | _APP | frozenset("""in first next closely carefully thoroughly properly quickly once browser here ok okay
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
        limited = limited and _only_pages(parts[0])
        for k, (part, paths) in enumerate(zip(parts, found)):
            # What is not wanted goes on until something new begins.
            limited = limits(part) or (limited and not _starts_anew(part))
            only_pages = _only_pages(part)
            if only_pages:          # a list of pages means what stands around it
                following = next((p for p in parts[k + 1:] if not _only_pages(p)), None)
                asked = understood and (following is None or _is_understood(following))
            else:
                asked = understood = _is_understood(part)
            postponed = any(re.search(_LATER, p.text) for p in parts[k + 1:] if "/" not in p.plain)
            for i, path, of in paths:
                if stopped or limited:
                    unwanted.add(path)
                elif asked and not postponed and (only_pages or _is_asked(part, i)) and (site is None or of in (None, site)):
                    wanted[path] = None
    return ([] if whole else [path for path in wanted if path not in unwanted]), named


def _is_about_a_site(part: Part) -> bool:
    return is_question(part) and not _ABOUT_US.match(part.text)


def _is_understood(part: Part) -> bool:
    """Whether it is an order, a question, a hint, only names or only polite."""
    return any(p.match(part.text) for p in (_ORDER, _HINT)) or _is_about_a_site(part) or _only_names(part) or (
        _POLITE.fullmatch(part.text) is not None)


def _starts_anew(part: Part) -> bool:
    """After `don't open /a`. An order has to say that it is another one: `visit /b or load /c` can still belong to that."""
    if _ORDER.match(part.text):
        return part.plain[0] in ("but", "just", "only", "please", "then")
    return _is_about_a_site(part) and (part.asks or part.plain[0] not in ("which", "who"))      # `, which mails everyone,`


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
    return re.search(_LATER, " ".join(after)) is None and (
        new is None or after[new] in _STEPS or (new > 0 and after[new - 1] == "for"))


def _only_names(part: Part) -> bool:
    return all(word == "/" or word in _FILL or named_last([written]) for word, written in zip(part.plain, part.words))


def _only_pages(part: Part) -> bool:
    """Whether it names pages, and says nothing else about them."""
    return "/" in part.plain and _only_names(part)


def _path(word: str, message: str) -> tuple[str, str | None] | None:
    """The path in a word as a browser asks for it, and its site if the word is a URL."""
    of = None
    if "/" not in word:
        return None
    if not word.startswith("/"):
        if not named_last([word]) or _is_network(word, usable=False):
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


def _is_network(word: str, usable: bool = True) -> bool:
    """With `usable=False` also one that cannot be scanned, such as `10.0.0.0/8`."""
    try:
        return as_network(word) is not None
    except HostnameError:
        return not usable
