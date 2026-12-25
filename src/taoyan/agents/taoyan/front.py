"""The front model of the chat. It says what to do with a message, and the program decides whether to do
it. This model cannot contact, register or remove anything."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from taoyan.agents.facts import DATA_RULE, cut, facts
from taoyan.agents.taoyan.targets import named_last
from taoyan.llm.provider import InvalidAnswer
from taoyan.tools.results import CheckResult, plain

LIMIT = 7500                # characters, system and user text together
OUTPUT = 800
_MESSAGES, _LAST, _EARLIER = 6, 1500, 350

_SYSTEM = (
    "You are TaoYan, an assistant that maps websites, lab machines and networks for the person who owns them. You talk "
    "with the owner in a terminal: short, friendly, plain text without Markdown, in the owner's language. Choose one "
    "action.\n"
    "recon: the owner wants a website or web app looked at, tested or attacked, and named it. Give the target "
    "exactly as the owner typed it, such as localhost:8000. Choose it again for a page of that site that the results do "
    "not show, and when the owner agrees to a recon. If they never named a target, reply and ask for it.\n"
    "scan: the owner wants to know which devices are in their network, or which ports, services or versions a machine "
    "has. For one machine give its address exactly as the owner typed it. For the whole network, or a device whose "
    "address they do not know, leave the target out.\n"
    "open_run: the question is about one of the earlier runs in the list, and its results are not shown yet. Give its "
    "number. Runs made without AI (--no-ai) stay on the owner's computer and are never in the list; the owner can see "
    "them with the command: taoyan runs\n"
    "reply: everything else, such as greetings, questions about what you can do, and questions about the results shown "
    "here. State about a site only what the results show, and say so when they do not show it. A form with a hidden field "
    "such as csrfmiddlewaretoken carries a CSRF token; whether the site checks it was not tested.\n"
    "A recon opens the home page and some pages it links to, like a visitor, and lets their scripts run if a browser "
    "is installed. It lists titles, headers, cookies, links and forms. A scan lists devices, their open ports and what "
    "each service says about itself. You cannot yet test forms or anything else for vulnerabilities, log in, click, or "
    "find pages that nothing links to. When asked for that, say so, and offer a recon or scan if it helps. "
    "Never say that you did or will do something yourself: the program starts it and shows it. " + DATA_RULE)
_CORRECTION = "Your last answer was incomplete or not in the right form. Answer again.\n"
_ONLY_REPLY = "The results of the run are shown now. Choose reply and answer the owner's last message.\n"


class Move(BaseModel):
    """What to do with the owner's last message."""
    action: Literal["reply", "recon", "scan", "open_run"]
    text: str | None = Field(default=None, description="Only for reply: what to say to the owner.")
    target: str | None = Field(default=None, description="Only for recon and scan: the target exactly as "
                                                          "the owner typed it.")
    run: int | None = Field(default=None, description="Only for open_run: the number of the run in the list.")


class Model(Protocol):
    def ask[T: BaseModel](self, system: str, user: str, schema: type[T], max_output: int) -> T: ...


@dataclass
class Chat:
    """What is kept while the chat is open. Nothing of it is saved."""
    messages: list[tuple[Literal["owner", "taoyan"], str]] = field(default_factory=list)
    about: str = ""                                                 # the target of the run whose results are shown
    results: list[CheckResult] = field(default_factory=list)

    def typed(self) -> list[str]:
        return [text for who, text in self.messages if who == "owner"]


def front_prompt(chat: Chat, runs: Sequence[str], corrected: bool = False, only_reply: bool = False) -> tuple[str, str]:
    listed = "\n" + "\n".join(f"{i}. {cut(r, 120)}" for i, r in enumerate(runs, 1)) if runs else " none"
    before = f"Earlier runs:{listed}\n"
    *earlier, last = [f"{'Owner' if who == 'owner' else 'TaoYan'}: {_tidy(text)}"
                      for who, text in chat.messages[-_MESSAGES:]]
    after = ("Conversation:\n" + "".join(cut(m, _EARLIER) + "\n" for m in earlier) + cut(last, _LAST) + "\n"
             + (_ONLY_REPLY if only_reply else "") + (_CORRECTION if corrected else ""))
    if chat.results:
        before += f"Results of the run of {chat.about}:\n<data>\n"
        after = "</data>\n" + after
        before += facts(chat.results, LIMIT - len(_SYSTEM) - len(before) - len(after))
    return _SYSTEM, before + after


def _tidy(text: str) -> str:
    return plain(" ".join(text.split()), _LAST)


def decide(model: Model, chat: Chat, runs: Sequence[str], only_reply: bool = False) -> Move | None:
    """The model's answer to the last message, or None if it twice gave none that can be used."""
    for corrected in (False, True):
        try:
            move = model.ask(*front_prompt(chat, runs, corrected, only_reply), Move, OUTPUT)
        except InvalidAnswer:
            continue
        if move.action == "reply":
            usable = bool((move.text or "").strip())
        elif only_reply:
            usable = False
        else:
            usable = {"scan": True, "recon": bool(move.target or chat.about or named_last(chat.typed())),
                      "open_run": move.run in range(1, len(runs) + 1)}[move.action]
        if usable:
            return move
    return None
