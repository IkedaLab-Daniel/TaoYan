"""Who works in the lab. For now they are general anime characters. Their personalities and their pixel art come in
later phases, and belong here."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Member:
    """One agent. Every character of a face is one cell wide in every terminal, so nothing beside it moves."""
    sign: str
    name: str
    color: str = "default"
    calm: str = "(･ω･)"
    glad: str = "(^▽^)"
    trouble: str = "(>_<)"
    works: tuple[str, ...] = ()         # shown in turn while it works. An agent that is not built yet has none

    @property
    def awake(self) -> bool:
        return bool(self.works)


TAOYAN = Member("讨厌", "TaoYan", "color(169)", glad="(^ω^)", works=("(･_･)", "(･~･)"))
XUN = Member("寻", "Xún", "color(32)", trouble="(x_x)", works=("(o_O)?", "(O_o)?"))
CE = Member("测", "Cè", "color(29)", glad="(•ᴗ•)ﾉ", trouble="(;-_-)", works=("(⌐■_■)", "(⌐■o■)"))
CREW = (XUN, CE, Member("隙", "Xì"), Member("破", "Pò"), Member("潜", "Qián"), Member("述", "Shù"))
ASLEEP = "(-_-) zzz"
