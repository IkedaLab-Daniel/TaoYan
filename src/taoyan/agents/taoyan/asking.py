"""Whether a message clearly asks for a page: with an order, a question about it or a hint. These rules only accept what they
know, so words that nobody thought of never open a page."""
from __future__ import annotations

import re

from taoyan.agents.taoyan.exclusions import OPEN, SOME
from taoyan.agents.taoyan.targets import named_last
from taoyan.agents.taoyan.words import APP, LATER, LEAD, NAMES, POLITE, Part, is_question

# A path is asked about if the word before it is one of these,
_ASKING = frozenset("""is are was were does do did has have can could isnt arent doesnt didnt hasnt wasnt what whats which who why
    how where wheres if whether wrong know tell check recheck retest open visit view browse see look test try inspect analyse
    analyze audit review examine explain summarize summarise read show describe find list load fetch request reach access attack
    recon reconn scan include compare investigate explore crawl dig go start begin starting beginning verify confirm focus details
    info information on at in under behind into inside through via including incl especially esp particularly specifically mainly
    mostly page pages form forms route endpoint url path""".split())
# apart from these,
_SKIPPED = frozenset("""the my our a an this that these those its it me us both new and or then also plus now please pls plz just
    only again there too as well thanks to of from for with about more all everything something anything""".split())
# and if every other word before it is known too, up to the one that begins a question.
_KNOWN = _ASKING | _SKIPPED | frozenset("""hi hey hello yes btw first ok okay so but i ive id im you u ve want need like would take
    give get run make perform hid put added built made wrote fixed changed updated installed created moved deployed already
    recently double summary security forgot dont not cant couldnt understand wonder wondering sure unsure curious interested interesting csrf xss token tokens
    cookie cookies header headers error errors bug bugs issue issues problem problems field fields input inputs button buttons title
    content text script scripts code login signup register registration profile admin panel contact search upload comment newsletter
    shop store blog api home app site website hidden vulnerable secret broken weird strange missing closely carefully any some
    somewhere out figure closer quick deeper better another second most really think say""".split())
_ASKS = frozenset("if whether what whats which who why how where wheres is are does did has isnt arent doesnt didnt".split())
_STEPS = frozenset("""tell check open visit see look test try inspect analyse analyze audit review examine explain summarize summarise
    read show describe find list load fetch attack recon reconn scan include compare investigate explore crawl dig go start begin
    verify confirm focus give report""".split())
_FILL = _SKIPPED | frozenset("""page pages form forms route endpoint url path on at first next starting beginning including incl
    especially esp particularly specifically mainly mostly""".split())
_PARTS = frozenset("""cookie cookies header headers field fields form forms input inputs button buttons title content text errors
    summary security""".split())
# What can follow a path in an order, apart from another step and from `for ...`.
_AFTER = (_FILL | APP | frozenset("""in closely carefully thoroughly properly quickly once browser here ok okay yes""".split())) - _STEPS
_ORDER = re.compile(
    LEAD + r"(?:reconn?|scan|(?:double )?check|recheck|retest|open|visit|view|browse|look|see|test|try|inspect|analy[sz]e|audit|"
           r"review|examine|explain|summari[sz]e|read|show|describe|find|figure out|list|tell|give|load|fetch|request|reach|access|attack|include|compare|"
           r"investigate|explore|crawl|dig|focus|verify|confirm|go|get|start|begin|run|do|perform|"
           r"(?:take|have) (?:a|another) (?:(?:closer|good|quick|deeper|better|second) )?look)\b")
_HINT = re.compile(
    LEAD + r"(?:(?:i|ive) (?:(?:just|have|ve|already|also|recently) )*(?:hid|put|added|built|made|wrote|fixed|changed|updated|"
           r"installed|created|moved|deployed|forgot|see|get|got|(?:do not|dont|can ?not|cant|could not|couldnt) (?:see|find|get|"
           r"understand|know))\b|(?:i|id) (?:(?:also|really|just|d|would) )*(?:want|need|like)\b|"
           r"(?:(?:i|im) (?:(?:also|really|just|mostly|mainly|especially|very|not|so|quite) )*|not )(?:wonder|wondering|curious|"
           r"unsure|sure|interested)\b|"
           r"(?:my|the|our) (?:(?:new|app|site|website|shop|store|blog|api|project|login|signup|registration|contact|search|upload|"
           r"comment|newsletter|profile|admin|form|page|most|interesting) )+(?:is|runs) (?:now |running |here )?"
           r"(?:(?:at|on|under) )?/$)")

# What is worth a look on a page, so a sentence about it asks for one: `there is a form on /a`, `/a has a hidden field`.
_THING = (r"(?:(?:a|an|the|my|no|any|some|one|two|three|another) )?(?:(?:new|old|second|small|hidden|vulnerable|weird|strange|broken|"
          r"missing|csrf|xss|sql|contact|login|signup|search|upload|comment|newsletter|password) )*(?:forms?|fields?|inputs?|"
          r"buttons?|tokens?|cookies?|headers?|errors?|bugs?|issues?|problems?|vulnerabilit(?:y|ies)|injections?|[45]\d\d)")
_PAGE = r"(?:the |my )?(?:page )?/"
_FORM = r"(?:(?:the|my|our) (?:\w+ )?(?:form|fields?|inputs?|button|token) (?:on|at|in|of) )"
_ODD = r"(?:wrong|weird|strange|odd|off|broken|vulnerable|unsafe|insecure|unprotected)"
_STATE = (r"(?:(?:csrf|xss|still|really|well|properly|now) )*(?:protected|safe|secured?|ok|okay|fine|valid|vulnerable|public|"
          r"reachable|working)")
_HAS = r"(?:has|have|sets?|uses?|sends?|needs?)"
_TO = (r"(?: to(?: (?:an?|csrf|xss|sqli?|html|code|command|brute|force|path|directory|traversal|open|redirects?|injections?|idor|ssrf|"
       r"rce|lfi|attacks?))+)?")
_TELLS = re.compile(
    LEAD + r"(?:i (?:think|guess|believe|suspect)(?: that)? )?(?:"
    rf"there(?: is|s| are| may be| might be| must be| should be) {_THING} (?:on|at|in) {_PAGE}|{_THING} (?:is|are) (?:on|at|in) {_PAGE}|"
    rf"something(?: is|s)? {_ODD} (?:with|on|at|in) {_FORM}?{_PAGE}|{_FORM}{_PAGE} (?:is|looks|seems) {_ODD}|"
    rf"{_PAGE} (?:(?:is|looks|seems|might be|may be|could be) (?:vulnerable{_TO}|insecure|unprotected|not (?:csrf |xss )?"
    r"(?:protected|secured?))|(?:looks|seems) (?:weird|strange|odd))|"
    rf"{_FORM}?{_PAGE} (?:(?:now )?{_HAS}|(?:may|might|could|must|should) have|shows|g[ai]ves?|returns|throws|is missing)(?: me| us)? {_THING})"
    r"(?: now)?$")
# These do not begin like a question, so they are one only with a question mark.
_ANY = re.compile(
    LEAD + rf"(?:(?:(?:(?:do|can) (?:you|u) )?(?:see|notice|find|spot) )?(?:any|some)thing (?:else )?(?:{_ODD}|interesting|unusual|"
           rf"suspicious|exposed|missing)|{_THING}|(?:any |your )?(?:thoughts|opinions?)) (?:with|on|at|in|about) {_FORM}?{_PAGE}$")
_SAFE = re.compile(rf"{LEAD}{_FORM}?{_PAGE} (?!(?:ok|okay|fine)$){_STATE}$")
# `I fixed /x, recon again` wants to know how /x is now.
_CHANGES = "fixed changed updated added deployed renamed patched repaired improved secured put made built wrote created moved installed".split()
_CHANGED = re.compile(LEAD + rf"(?:(?:i|ive) (?:(?:just|have|ve|already|also|recently|now) )*(?:{'|'.join(_CHANGES)})|{'|'.join(_CHANGES[:10])})\b")
_IS_CHANGED = re.compile(LEAD + rf"{_FORM}?{_PAGE} (?:(?:is|should be) fixed(?: now)?|(?:has )?changed|"
                                rf"(?:(?:is|should be) {_STATE}|works|should work) now)$")
_AGAIN = re.compile(LEAD + r"(?:(?:recon|reconn|check|test|look|try|run|do|start|repeat|verify)(?: (?:it|this|that|at it|everything|"
                           r"(?:the|a|your|my) (?:recon|check|test|look|site|app|page)))? (?:again|once more)|"
                           r"(?:recheck|retest|retry|rerun)(?: (?:it|this|that|everything))?)(?: (?:now|please|pls|plz|thanks))*$")
_VERIFIES = re.compile(LEAD + rf"(?:check|verify|confirm|test)(?: that)? {_FORM}?{_PAGE} (?:(?:is|are) {_STATE}|{_HAS} {_THING})$")
# Where the owner cannot get, or can although nobody should.
_WHY = re.compile(LEAD + rf"why (?:can|cant|could|couldnt) (?:i|we|(?:some|any)(?:one|body)) (?:not )?(?:open|see|reach|access|load|"
                         rf"get to) {_PAGE}$")
_IS_IT = re.compile(LEAD + rf"(?:(?:is|are) (?:it|they|(?:this|that)(?: one| page)?) {_STATE}|(?:does|do) (?:it|they) (?:have|need|set|"
                           rf"use) {_THING})(?: (?:now|again|enough|yet))*$")
_CHECK_IT = re.compile(LEAD + r"(?:check|test|try|open|visit|inspect|review|examine|audit|analy[sz]e|(?:take |have )?(?:a )?look at) "
                              r"(?:it|them|these|those|both|(?:this|that)(?: one| page)?)(?: (?:out|now|too|again|please|pls|first))*$")
_OPEN_IT = re.compile(LEAD + r"(?:open|visit|load|go to) (?:it|them|these|those|both|(?:this|that)(?: one| page)?)\b")
# These are about what is done with a page, not about what is on it: `will you open /x?`, `tell me how to open /x`. The `+`
# takes a polite `can you` away from the start for good.
_ABOUT_US = re.compile(
    LEAD + r"+(?:(?:what|which|why|how|when|where) )?(?:is|are|am|do|does|did|will|would|can|could|may|should|have|has|had|was|were) "
           rf"(?:i|you|u|we|{NAMES}|(?<!can )(?<!could )(?:some|any)(?:one|body))\b")
_WHAT_WE_SEE = re.compile(LEAD + r"(?:what|why|which \w+) (?:do|can) (?:i|you|u|we) (?:get|see|find|think|know|say)\b")
_ACTING = re.compile(
    LEAD + r"+.*?(?:\bhow to\b|\b(?:i|you|u|we|ill|well|youll) (?:(?:can|could|should|may|must|would|will|have to|need to) )?"
           r"(?:open|visit|load|fetch|hit|call|go|use|touch|run|look)\b|"
           r"\b(?:opened|visited|requested|triggered|touched|called|crawled|scanned|looked|linked|(?:shows?|comes?) up|"
           r"crawlers?|bots?|robots?|spiders?|scanners?|prefetch\w*)\b)")
_SAYS_SO = re.compile(LEAD + r"i (?:(?:just|also|already|always|often|can|do) )*(?:see|open|check|visit|view|browse|read|find|load|"
                             r"fetch|test|try|show)\b")
# An order that opens a page again which was left alone. A question about it does not.
_REOPENS = re.compile(rf"(?:^{LEAD}|\b(?:and|then) )(?:{OPEN}|check(?: out)?|recheck|test|retest|recon|crawl|inspect|try|attack|examine|"
                      rf"review|audit|analy[sz]e|include|look at|(?:take|have) a (?:closer |good )?look at) {SOME}")


def is_about_a_site(part: Part) -> bool:
    """Whether it is a question about a site, and about nothing that stands before it."""
    if part.asks and _ANY.match(part.text):
        return True
    return is_question(part) and (not _ABOUT_US.match(part.text) or _WHAT_WE_SEE.match(part.text) is not None)


def may_go_on(part: Part) -> bool:
    """Whether its page can belong to those before it, as in `skip /w, /x safe?`"""
    return _SAFE.match(part.text) is not None


def only_pages(part: Part) -> bool:
    """Whether it names pages, and says nothing else about them."""
    return "/" in part.plain and _only_names(part)


def is_understood(part: Part) -> bool:
    """Whether it is an order, a question, a hint, only names or only polite."""
    return any(p.match(part.text) for p in (_ORDER, _HINT, _TELLS, _WHY, _CHANGED, _IS_CHANGED, _AGAIN)) or is_about_a_site(part) or (
        _asks_in_short(part) or _only_names(part) or POLITE.fullmatch(part.text) is not None)


def is_order(part: Part) -> bool:
    return _ORDER.match(part.text) is not None


def reopens(part: Part) -> bool:
    return _REOPENS.search(part.text) is not None


def asks_for(part: Part, i: int) -> bool:
    """Whether the words around the path at `i` ask about it."""
    if any(p.match(part.text) for p in (_TELLS, _VERIFIES, _WHY)) or _asks_in_short(part):
        return True
    before = _words(part, 0, i)
    question = 0 if is_question(part) and not is_order(part) else next(
        (k for k, word in enumerate(before) if word in _ASKS and not (k and before[k - 1] in _CHANGES)), len(before))    # `I fixed what /x did`
    nearest = next((k for k in reversed(range(len(before))) if before[k] not in _SKIPPED), None)
    if nearest is None or _ACTING.match(part.text) or not _are_known(before[:question]) or before[nearest] in _ASKS and nearest < question or (
            _SAYS_SO.match(part.text) and nearest and before[nearest] in _STEPS) or not (
            before[nearest] in _ASKING or _WHAT_WE_SEE.match(part.text) or (
                before[nearest] in _PARTS and (before[-1] == "of" or question < nearest))):
        return False
    # `tell me what you see and open /x`: the question ends before the last step
    is_step = before[nearest] in _STEPS and (nearest == 0 or before[nearest - 1] in ("and", "then", "or", "also"))
    return (question < len(before) and not is_step) or _goes_on(part, i)


def only_mentions(part: Part, i: int) -> bool:
    """Whether it says nothing special about the path at `i`, as in `I just fixed /x`."""
    return is_understood(part) and _are_known(_words(part, 0, i)) and _goes_on(part, i)


def says_it_changed(part: Part, i: int) -> bool:
    """`I fixed /x` or `/x is fixed`"""
    return _IS_CHANGED.match(part.text) is not None or (_CHANGED.match(part.text) is not None and _are_known(_words(part, 0, i)) and
                                                        all(word in _AFTER for word in _words(part, i + 1)))


def asks_again(part: Part) -> bool:
    """`recon again`, of all that was changed"""
    return "/" not in part.plain and _AGAIN.match(" ".join(_words(part, 0))) is not None


def asks_about_it(part: Part) -> bool:
    """`is it safe now?`, about a page that was only mentioned before."""
    return _IS_IT.match(part.text) is not None


def orders_it(part: Part) -> bool:
    """`check it`"""
    return _CHECK_IT.match(part.text) is not None


def opens_it(part: Part) -> bool:
    """`open it`. Without a page before it in the message, `check it` is mostly about the site."""
    return _OPEN_IT.match(part.text) is not None


def _asks_in_short(part: Part) -> bool:
    return part.asks and (_ANY.match(part.text) or _SAFE.match(part.text)) is not None


def _words(part: Part, start: int, end: int | None = None) -> list[str]:
    """Without paths and targets."""
    return [word for word, written in zip(part.plain[start:end], part.words[start:end]) if word != "/" and not named_last([written])]


def _are_known(words: list[str]) -> bool:
    return all(word in _KNOWN or word.isdecimal() for word in words)


def _goes_on(part: Part, i: int) -> bool:
    """Whether an order for the path at `i` is not taken back by what follows: `later`, `and you are fired`."""
    after = _words(part, i + 1)
    new = next((k for k, word in enumerate(after) if word not in _AFTER), None)
    return re.search(LATER, " ".join(after)) is None and (
        new is None or after[new] in _STEPS or (new > 0 and after[new - 1] == "for"))


def _only_names(part: Part) -> bool:
    return all(word == "/" or word in _FILL or named_last([written]) for word, written in zip(part.plain, part.words))
