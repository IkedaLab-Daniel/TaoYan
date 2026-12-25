"""How the owner's messages are read: their sentences, the parts of these, and words that say what is not wanted. Such a
word makes a rule more careful, never bolder: what stands near it is left to the front model."""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

_GAP = re.compile(r"([\s,;()<>|\"'`“”‘’]+)")
_MARKS = ".:!?*_"
_SHORT = re.compile(r"(?<=[a-z])['’](?=(?:t|s|m|d|re|ve|ll)\b)", re.IGNORECASE)     # `don't`, `it's`
_DASHES = frozenset({"-", "–", "—", "--", "→"})
_ABBREVIATIONS = frozenset({"e.g", "i.e", "etc", "incl", "esp", "vs", "cf", "resp"})       # their dot ends no sentence
_WITH_SLASH = frozenset({"w/o", "and/or"})
FILE = re.compile(r"[\w-]+\.(?:php\d?|phtml|x?html?|aspx?|jspx?|cfm|cgi)", re.IGNORECASE)      # it can only be a page
# A new part begins before these, also without a comma.
_NEW_PART = re.compile(r"(?<!\s)\s+(?=(?:but|except|excluding|without|because|since|whose|where|and\s+(?:please\s+)?(?:do\s+not|"
                       r"dont|never|skip|avoid|leave|stay|keep|ignore|exclude|omit))\b)", re.IGNORECASE)

# How somebody can speak of an app before its address.
APP = frozenset("""test of on at in for the my our a an this please i attack check inspect map again php python django flask
    laravel wordpress node react vue web site website app apps application webapp server service shop store blog api page
    project backend frontend local running built made hosted deployed live dev new old own""".split())
# What can stand before the first word that matters.
LEAD = (r"(?:(?:and|but|so|then|also|please|pls|plz|now|just|only|ok|okay|well|hi|hey|hello|yes|btw|first|again|"
        r"(?:can|could) (?:you|u)) )*")
_QUESTION = re.compile(LEAD + r"(?:(?:is|are|do|does|did|was|were|has|have|can|could|will|would)(?! not\b)|"
                              r"(?:is|are|does|did|was|were|has)nt|whats?|which|whos?|wheres|(?:where|when) (?:is|are|do|does|did|"
                              r"can|was|were)|why|hows?)\b")

# About something that comes later, or only under a condition.
LATER = (r"\b(?:when|once(?! more)|after|before|until|later|tomorrow|tonight|soon|wait|hold|eventually|someday|"
         r"(?:another|some|some other|next) (?:day|time|week|month|year)|"
         r"(?<!see )(?<!check )(?<!me )(?<!know )(?<!out )(?<!test )if)\b")
POLITE = re.compile(r"(?:(?:and|again|now|right now|too|also|as well|please|pls|plz|thanks|thank you|thx|for (?:me|us)|ok|okay|"
                    r"quickly|asap|once more|hi|hey|hello|yes)(?: |$))+")

_NO = (r"\b(?:no|not|nto|never|none|nothing|neither|nor|cannot|nope|nah|"
       r"(?:do|does|did|is|are|was|were|ca|wo|should|would|could|must|need|have|has|had|may|might)nt)\b")
# These say nothing about what is wanted.
_HARMLESS = re.compile(
    r"\b(?:or|if|why) not\b|\bnot (?:so |quite |really )?sure\b|\bnot (?:only|just|the (?:rest|others?))\b|"
    r"\b(?:not|isnt|arent) linked\b|\b(?:is|are|be|looks?|seems?) not (?:(?:yet|really|well|properly|csrf|xss) )*(?:protected|secured?|"
    r"vulnerable|safe)\b|\bwhy (?:cant|couldnt) (?:i|we|(?:some|any)(?:one|body)) (?:open|see|reach|access|load|get to)\b|"
    r"\bno (?:idea|rush|hurry|problem|worries|matter|others?)\b|\bnothing (?:else|more|links?)\b|"
    r"\bi (?:do not|dont|did not|didnt|can ?not|cant|could not|couldnt) (?:see|find|get|understand|know|remember|think so|have|mind)\b|"
    r"\b(?:no need to|do not|dont) (?:worry|hurry|rush|overthink|take (?:too|so|very) long|(?:explain|write|say) (?:too |so |very )?much)\b|"
    r"\bno (?:jargon|fluff|markdown|emojis?|(?:long|big) (?:answers?|texts?|explanations?|stories))\b|"
    r"\bwhat (?:[\w/-]+ ){0,6}?sends?\b|\b(?:has|have|had|shows?|gets?|sends?|sets?) no \w+|"
    r"\bwithout (?:(?:a|an|any|the|my|being|valid|proper) )*(?:passwords?|log(?:ged |ging |-)?in|accounts?|auth\w*|credentials|"
    r"sessions?|tokens?|cookies?|permissions?|signing in)\b|"
    r"\bno (?:csrf|xss|tokens?|cookies?|headers?|errors?|passwords?|protection|forms?)(?: \w+)? (?:on|at|in|there|here)\b")
_LIMIT = re.compile(
    r"\bwithout\b|\bw/o\b|\bexcept|\bexcep\b|\bbesides\b|\bexclu|\bomit|\bskip|\bavoid|\bignor|\bleav(?:e|es|ing)\b|\balone\b|"
    r"\bapart\b|\baside\b|\bminus\b|\binstead\b|\b(?:other|rather) than\b|\bopposed to\b|\bsave (?:for|the)\b|\bforget\b|"
    r"\bnever ?mind\b|\bbefore\b|\buntil\b|\btill\b|\bunless\b|\brefrain|\babstain|\bpass(?:ing)? on\b|\bgo easy\b|"
    r"\b(?:keep|stay|hold|lay|steer|hands|back)(?:s|ing)?(?: \w+)? (?:off|away|out|clear|from|closed)\b|(?<!right )\baway\b|"
    r"\boff[ -]?limits?\b|\bcareful(?!ly)|\bdanger|\bbeware\b|\bwarning\b|\bforbid|\bprohibit|\bdisallow|\bden(?:y|ied)\b|"
    r"\bnot allowed\b|\brisky\b|\bwarn\b|\bsafely\b|\b(?:own|your|my) (?:risk|peril)\b|\bgentl[ey]\b|\bkidding\b|\bjoking\b|"
    r"\b(?:scratch|strike|cancel|undo) (?:that|this|it)\b|\bnvm\b|"
    r"\b(?:ok|okay|safe|fine|allowed|wise|smart|good|bad|problem|risk) (?:for (?:you|u|me|us) )?(?:to|if|when)\b|"
    r"\bhappens? (?:if|when)\b|\bwhat if\b|"
    r"\bafraid\b|\bscared\b|\bworried\b|\b(?:watch|look) out\b|\bstop|"
    r"\bbut (?:also )?(?:the |my )?(?:pages? )?/|"
    # what the page does
    r"\b(?:delet|wip|eras|remov|destroy|drop|reset|clear|truncat|kill|shut|charg|trigger|send|publish|purchas)"
    r"(?:e?s|p?p?ing|t?ing)\b|\bempt(?:ies|ying)\b|\bcharged\b|(?<!\bi )\b(?:wiped|erased|destroyed|deleted|dropped|emptied)\b|"
    r"\b(?:will|would|could|can|may|might|to) (?:delete|wipe|drop|destroy|erase|reset|remove|clear|empty|kill|break|crash|shut)\b|"
    r"\bnuk(?:e|es|ed|ing)\b|\btrash(?:es|ed|ing)\b|\bruin|/ broke\b|\bbroke (?:it|my|the|our|everything|all)\b|\birreversib|"
    r"\bkill[ -]?switch|\blost (?:(?:my|the|our|all|some|its) )*(?:data|tables?|db|databases?|everything|files?|records?|users?|rows?)\b|"
    r"\bcosts? (?:me|us|money|real|\W?\d)|"
    r"\b(?:does|do|did|can|could|would|will) (?:[\w/]+ ){1,4}?(?:delete|wipe|drop|destroy|erase|reset|remove|empty|kill|break|crash|"
    r"shut|charge|truncate|purge)\b(?! (?:the|its|my) (?:tokens?|forms?|sessions?|cookies?|fields?|passwords?)\b)")
# `no scan`, `is it ok to not open it`
_NO_STEP = re.compile(_NO + r" (?:[\w-]+ ){0,3}?(?:open|touch|visit|request|load|call|hit|go|check|look|scan|test|include|click|"
                            r"run|crawl|access|fetch|recon|use|try|enter|follow|attack|probe|want|do)(?:n?ed|s)?\b")
_ANY_NO = re.compile(_NO)
_NO_PAGE = re.compile(r"\b(?:no|not|nto|never|nor|neither|dont) (?:the |my )?(?:pages? )?/")
_STOP = re.compile(rf"^{LEAD}{_NO}|{_NO}$|(?<!\bi )(?<!\bwe )(?<!\bthey )(?<!\byou )\b(?:do not|dont)\b|"
                   r"\b(?:must|should|may|need)(?: not|nt)\b|\bnever\b")


# What is not to be done on a page that is opened, such as `don't break anything`. TaoYan does none of it.
_ON_WHAT = (r"(?: (?:anything|something|things?|stuff|it|them|in|out|to|on|into|with|of|the|my|any|an?|real|new|other|existing|test|app|"
            r"site|website|server|machine|computer|laptop|data|db|databases?|tables?|records?|rows?|users?|accounts?|forms?|fields?|"
            r"passwords?|credentials|e?mails?|messages?|requests?|files?|settings?|content|code|there|here|please|pls|ok|okay|thanks|"
            r"too|either|at all))*")
_CAUTION = re.compile(
    LEAD + r"(?:(?:(?:i|you) )?(?:do not|dont|never|must not|mustnt|should not|shouldnt|no need)"
           r"(?: (?:need|have|want|you|try|ever|even|actually|really|please|to))* "
           r"(?:break|damage|harm|hurt|change|modify|edit|alter|delete|remove|erase|destroy|overwrite|corrupt|mess up|attack|hack|exploit|"
           r"brute[ -]?force|flood|overload|hammer|spam|submit|send|post|fill|log ?in|sign ?in|guess|upload|create|write|save|store|"
           rf"(?:touch|use|press|run|trigger|execute|test|try|hit|probe) anything){_ON_WHAT}|"
           r"without (?:break|damag|harm|hurt|chang|modify|edit|alter|delet|remov|eras|destroy|overwrit|corrupt|mess|attack|hack|exploit|"
           rf"brute[ -]?forc|flood|overload|hammer|spamm|submitt|send|post|fill|guess|upload|creat|writ|sav|stor)ing(?: up)?{_ON_WHAT}|"
           rf"no (?:brute[ -]?forc(?:e|ing)|attacks?|hacking|exploits?|fuzzing|flooding|d?dos|spam|injections?|payloads?){_ON_WHAT})")

_LONGEST, _LINES = 1000, 10     # of what somebody types

# Who can be called by name: the agents that are awake in `cli/crew.py`.
NAMES = "taoyan|dandelion|daisy"
# What can only be said to somebody, so that a name before it needs no comma. `Daisy is my server` and `Daisy opened /x` are
# about Daisy.
_TO_THEM = (r"(?:(?:please|pls|plz|yes|no|not|never|don['’]?t|ok|okay|thanks|just|only|now|i|you|u|we|let['’]?s|"
            r"what|whats|which|who|where|when|why|how|(?:can|could|will|would|did|are|have) (?:you|u)|"
            r"(?:is|are|does|has) (?:it|there|this|that)|"
            r"scan|reconn?|start|run|do|go|look|open|visit|load|check|test|try|find|search|see|tell|show|list|give|make|use|be|"
            r"leave|keep|stay|stop|wait|skip|ignore|avoid|exclude|forget|attack|inspect|review|compare|explain|repeat)\b|"
            r"(?:is|are|does|has) /)")
_CALLED = re.compile(rf"\s*(?:(?:hi|hey|hello|ok|okay)[\s,!]+)?(?:{NAMES})(?:\s*[,;!?]|\s*[:.–—-](?=\s)|(?=\s+{_TO_THEM}))\s*",
                     re.IGNORECASE)
_CALLED_LAST = re.compile(r"(?:,|\b(yes|yep|no|nope|not|never|ok|okay|sure|please|pls|plz|thanks|now|again|too|it|them|this|that|there|"
                          rf"here|alone|else)(?=\s))\s*(?:{NAMES})(?=[\s.!?]*$)", re.IGNORECASE)
_LAST_WORDS = 60                # characters


def is_pasted(message: str) -> bool:
    """Such a text is mostly not by the owner, so no rule reads an order or a wish in it."""
    return len(message) > _LONGEST or message.strip().count("\n") >= _LINES


def unaddressed(message: str) -> str:
    """`Daisy, scan my network` without the name. It says who should do something, and nothing about what."""
    called = _CALLED.match(message)
    rest = message[called.end():] if called else message
    rest = rest[:-_LAST_WORDS] + _CALLED_LAST.sub(r"\1", rest[-_LAST_WORDS:])
    return rest if re.search(r"[\w/]", rest) else message


def joined(message: str) -> str:
    """`don't` as `dont`, however the apostrophe is written."""
    return _SHORT.sub("", message)


def bare(word: str) -> str:
    """A word without the marks around it."""
    return word.lstrip("*_").rstrip(_MARKS)


@dataclass(frozen=True)
class Part:
    """What stands between two commas or the like, without any marks."""
    words: tuple[str, ...]
    asks: bool = False          # a question mark follows
    colon: bool = False         # a colon follows

    @property
    def plain(self) -> tuple[str, ...]:
        """For lists of words: in lower case, and `/` for every path and URL. Those say nothing about the owner's wish."""
        return tuple("/" if ("/" in w and w.lower() not in _WITH_SLASH) or FILE.fullmatch(w) else w.lower() for w in self.words)

    @property
    def text(self) -> str:
        return " ".join(self.plain)


def sentences(message: str) -> list[list[Part]]:
    found: list[list[Part]] = []
    parts: list[Part] = []
    words: list[str] = []

    def end_part(asks: bool = False, colon: bool = False) -> None:
        if words:
            parts.append(Part(tuple(words), asks, colon))
            words.clear()

    def end_sentence(asks: bool = False) -> None:
        end_part(asks)
        if parts:
            found.append(parts.copy())
            parts.clear()

    pieces = _GAP.split(_NEW_PART.sub(" , ", joined(message)))
    for raw, gap in zip(pieces[::2], [*pieces[1::2], ""]):
        word, marks = bare(raw), raw[len(raw.rstrip(_MARKS)):]
        if word and word not in _DASHES:
            words.append(word)
        if "\n" in gap or (word.lower() not in _ABBREVIATIONS and any(m in marks for m in ".!?")):
            end_sentence("?" in marks)
        elif word in _DASHES or ":" in marks or any(c in gap for c in ",;()<>|"):
            end_part(colon=":" in marks)
    end_sentence()
    return found


def is_question(part: Part) -> bool:
    """Whether it begins as one. A question mark alone does not count, and is often left out."""
    return _QUESTION.match(part.text) is not None


def limits(part: Part) -> bool:
    """Whether the part says what is not wanted: a path in it, or if it has none, something around it. In a question,
    `no` and `not` are mostly about what is on the page."""
    text = _HARMLESS.sub(" ", part.text)
    if _LIMIT.search(text) or _NO_STEP.search(text) or _NO_PAGE.search(text):
        return True
    if is_question(part):
        return False
    return (_ANY_NO if "/" in part.plain else _STOP).search(text) is not None


def is_caution(part: Part) -> bool:
    """Whether it only limits what is done on a page, and not which pages are opened."""
    return _CAUTION.fullmatch(part.text) is not None


def wanted(message: str) -> str:
    """What is left of the message without the parts that say what is not wanted."""
    return ", ".join(" ".join(part.words) for parts in sentences(message) for part in parts if not limits(part))


def limited_as_a_whole(parts: Sequence[Part]) -> bool:
    """Whether one of the parts limits the others: it names no path of its own."""
    return any(limits(part) for part in parts if "/" not in part.plain)
