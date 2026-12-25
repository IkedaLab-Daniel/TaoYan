"""The front model of the chat. It says what to do with a message, and the program decides whether to do
it. This model cannot contact, register or remove anything."""
from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from taoyan.agents.facts import DATA_RULE, cut, facts
from taoyan.agents.taoyan.words import unaddressed
from taoyan.llm.provider import InvalidAnswer
from taoyan.tools.results import CheckResult, plain

LIMIT = 7500                # characters, system and user text together
OUTPUT = 1500               # tokens, with those for thinking
EFFORT = "medium"
_MESSAGES, _LAST, _EARLIER, _LONGEST_HINT = 6, 1500, 350, 300
_REMARKS, _LONGEST_REMARK = 3, 90
_ROOM, _SHORTER = 1000, (200, 100, 50)      # with a character: what is kept free for results, by shorter earlier messages

_SYSTEM = (
    "You are TaoYan, an assistant that maps websites, lab machines and networks for the person who owns them. You talk "
    "with the owner in a terminal: short, friendly, plain text without Markdown, and in English unless the owner writes in "
    "another language. First note what the owner wants, and what of that the results do not show. Then choose one action. "
    "If a recon or scan can show what is missing, choose a new one at once: do not offer it or ask whether you should. "
    "Choose open_run only if the owner asks or tells about an earlier one, such as what it found or that it failed: an old "
    "run does not show how things are now.\n"
    "recon: the owner wants a website or web app looked at, tested or attacked, or asks something about one. Give its "
    "address exactly as the owner typed it, now or before, such as localhost:8000. If they never typed one, reply and ask "
    "for it, unless they mean their network: that is a scan. Choose it again for a page of that site that the results do "
    "not show, and when the owner agrees to a recon. Pages that the owner wants left alone stay closed: the program sees to "
    "that, so choose recon as usual. Such a page is only opened if the owner writes so, for example: open /admin\n"
    "scan: the owner wants to know which devices are in their network, or which ports, services or versions a machine "
    "has, or wants one of these tested or attacked. For one machine give its address exactly as the owner typed it. For the "
    "whole network, or a device whose address they do not know, leave the target out, and do not ask for it.\n"
    "open_run: the owner asks or tells about one of the earlier runs in the list, and its results are not shown yet. This "
    "shows them to you, so never reply that you cannot see them. Give its number in that list: 1 is the newest. "
    "Runs made without AI (--no-ai) stay on the owner's computer and are never in the list; the owner can see them with the "
    "command: taoyan runs\n"
    "reply: everything else, such as greetings, questions about what you can do, and questions about the results shown "
    "here. A reply begins with the answer. State about a site only what the results show. If neither they nor a step can "
    "show it, say so. A form with a hidden field such as csrfmiddlewaretoken carries a CSRF token; whether the site checks it "
    "was not tested.\n"
    "A recon opens the home page and some pages it links to, like a visitor, and lets their scripts run if a browser "
    "is installed. It lists titles, headers, cookies, links and forms. A scan lists devices, their open ports and what "
    "each service says about itself. An attack on a whole site, machine or network starts with a recon or scan, which only "
    "looks. You cannot yet test forms or anything else for vulnerabilities, log in, click, or "
    "find pages that nothing links to. If only that is left to do, say so in a reply. "
    "Never say that you did or will do something yourself: the program starts it and shows it. " + DATA_RULE)
_CORRECTION = "Your last answer was incomplete or not in the right form. Answer again.\n"
_UNREADABLE = ("The owner cannot read your last answer, because it was not in the language of their messages. Answer again in "
               "English.\n")
# Letters that are not Latin. One alone can be part of a face, such as (^ω^).
_OTHER_LETTERS = re.compile(r"[^\W\d_A-Za-z\u00aa\u00b5\u00ba\u00c0-\u024f\u1e00-\u1eff]{2,}")
_OR_ONE_SIGN = re.compile(_OTHER_LETTERS.pattern + r"|[\u3400-\u9fff]")     # a Chinese one is a word by itself
_QUESTION = re.compile(r"[?？؟](?!\w)")                                      # and not a part of /search?q=
_NO_REMARK = re.compile(r" (?:none|null|empty|no remark)? ")                # by `_words`: only signs, or a word for nothing
_ONLY_REPLY = "Choose reply now. Answer the owner's last message from what is known, and say what is still open.\n"
AFTER_STEP = ("The results above come from a step for the owner's last message. If they answer it, choose reply and answer "
              "it. If not, choose the step that is still missing.\n")


def not_shown(pages: Sequence[str]) -> str:
    """For a reply that says nothing about pages that the owner asked for."""
    return (f"The results do not show {cut(' and '.join(pages), _LONGEST_HINT)}: this was not opened. If the owner wants to "
            "know something about it, choose recon. Otherwise reply again.\n")


def impossible(why: str) -> str:
    """For a step that cannot be done, after others for the same message."""
    return f"That is not possible: {cut(why, _LONGEST_HINT)}\n"


class Move(BaseModel):
    """What to do with the owner's last message."""
    wants: str = Field(default="", description="First, in a few words: what the owner wants to know or have done.")
    missing: str = Field(default="", description="What of that the results do not show yet. Empty if nothing is missing.")
    action: Literal["reply", "recon", "scan", "open_run"]
    text: str | None = Field(default=None, description="Only for reply: what to say to the owner, the answer first.")
    target: str | None = Field(default=None, description="Only for recon and scan: the address exactly as the owner "
                                                          "typed it, and nothing else.")
    run: int | None = Field(default=None, description="Only for open_run: the number of the run in the list.")


class InCharacter(Move):
    """What to do with the owner's last message."""
    model_config = ConfigDict(title="Move")
    remark: str | None = Field(default=None, description="Only for reply: one short remark of your character, shown below "
                                                         "the text.")


class Model(Protocol):
    def ask[T: BaseModel](self, system: str, user: str, schema: type[T], max_output: int, strict: bool = False) -> T: ...


@dataclass
class Chat:
    """What is kept while the chat is open. Nothing of it is saved."""
    messages: list[tuple[Literal["owner", "taoyan"], str]] = field(default_factory=list)
    about: str = ""                                                 # the target of the run whose results are shown
    results: list[CheckResult] = field(default_factory=list)
    remarks: dict[int, str] = field(default_factory=dict)           # by the place of the answer in `messages`

    def typed(self) -> list[str]:
        """The owner's messages, as the rules read them."""
        return [unaddressed(text) for who, text in self.messages if who == "owner"]

    def replies(self) -> list[str]:
        """What TaoYan said right before each message of the owner, without the remarks."""
        found, said = [], []
        for who, text in self.messages:
            if who == "owner":
                found.append("\n".join(said))
                said = []
            else:
                said.append(text)
        return found


def front_prompt(chat: Chat, runs: Sequence[str], correction: str = "", only_reply: bool = False,
                 hint: str = "", character: str = "") -> tuple[str, str]:
    system = f"{_SYSTEM} {character}" if character else _SYSTEM
    listed = "\n" + "\n".join(f"{i}. {cut(r, 120)}" for i, r in enumerate(runs, 1)) if runs else " none"
    before = f"Earlier runs:{listed}\n"
    if chat.results:
        before += f"Results of the run of {chat.about}:\n<data>\n"
    for longest in (_EARLIER, *(_SHORTER if character else ())):
        after = (("</data>\n" if chat.results else "") + "Conversation:\n" + "".join(_talk(chat, longest))
                 + hint + (_ONLY_REPLY if only_reply else "") + correction)
        left = LIMIT - len(system) - len(before) - len(after)
        if left >= (_ROOM if chat.results else 0):
            break
    return system, before + (facts(chat.results, left) if chat.results else "") + after


def _talk(chat: Chat, longest: int) -> Iterator[str]:
    """The last messages, each at most `longest` characters, but the owner's last one has room for more. What TaoYan noted
    about its steps can follow it."""
    first = max(len(chat.messages) - _MESSAGES, 0)
    talk = list(enumerate(chat.messages))[first:]
    newest = max((i for i, (who, _) in talk if who == "owner"), default=len(chat.messages) - 1)
    remarks = sorted(i for i in chat.remarks if i >= first)[-_REMARKS:]
    for i, (who, text) in talk:
        yield cut(f"{'Owner' if who == 'owner' else 'TaoYan'}: {_tidy(text)}", _LAST if i == newest else longest) + "\n"
        if i in remarks:
            yield f"TaoYan's remark: {cut(_tidy(chat.remarks[i]), _LONGEST_REMARK)}\n"


def _tidy(text: str) -> str:
    return plain(" ".join(text.split()), _LAST)


def remark_of(move: Move, chat: Chat) -> str:
    """The remark that is shown below a reply. It is empty if it could be taken for a finding, cannot be read, says nothing
    or something again, or would stand between a question and the owner's answer."""
    remark = (move.remark or "").strip() if isinstance(move, InCharacter) and move.action == "reply" else ""
    if len(remark.splitlines()) != 1 or _QUESTION.search(move.text or ""):
        return ""
    remark = plain(remark).strip()
    said = [*chat.remarks.values(), *(text for who, text in chat.messages if who == "taoyan")]
    if (_NO_REMARK.fullmatch(_words(remark)) or len(remark) > _LONGEST_REMARK or "/" in remark
            or any(c.isnumeric() for c in remark) or _is_unreadable(remark, chat, "", _OR_ONE_SIGN)
            or _words(remark) in map(_words, said) or _words(remark) in _words(move.text or "")):
        return ""
    return remark


def _words(text: str) -> str:
    return f" {' '.join(re.findall(r'\w+', text.casefold()))} "


def _is_unreadable(text: str, chat: Chat, shown: str, letters: re.Pattern[str] = _OTHER_LETTERS) -> bool:
    """Whether `text` has words in letters that the owner never typed, such as Chinese ones. Those that are in `shown`, what
    the model was given, can be a quote, such as the title of a page."""
    return (not any(letters.search(typed) for typed in chat.typed())
            and any(word not in shown for word in letters.findall(text)))


def decide(model: Model, chat: Chat, runs: Sequence[str], only_reply: bool = False, hint: str = "",
           character: str = "") -> Move | None:
    """The model's answer to the last message, or None if it twice gave none that can be used. `hint` is what it is told
    about the steps before. A reply that the owner cannot read is sent back once: better than none. With a `character` the
    answer can have a remark; nothing is asked again because of that."""
    form = InCharacter if character else Move
    kept, correction = None, ""
    for _ in range(2):
        system, user = front_prompt(chat, runs, correction, only_reply, hint, character)
        correction = _CORRECTION
        try:
            move = model.ask(system, user, form, OUTPUT, strict=True)       # or a reply can come without its text
        except InvalidAnswer:
            continue
        if move.action == "reply":
            usable = bool((move.text or "").strip())
        elif only_reply:
            usable = False
        else:
            usable = move.action != "open_run" or move.run in range(1, len(runs) + 1)
        if usable and move.action == "reply" and _is_unreadable(move.text, chat, user):
            kept, correction = move, _UNREADABLE
        elif usable:
            return move
    return kept
