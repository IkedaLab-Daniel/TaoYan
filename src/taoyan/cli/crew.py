"""Who works in the lab. Each agent has the name of a flower that reminds of its job. Their pixel art comes in a later phase,
and belongs here."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Member:
    """One agent. Every character of a face is one cell wide in every terminal, so nothing beside it moves."""
    flower: str
    name: str
    color: str = "default"
    calm: str = "(･ω･)"
    glad: str = "(^▽^)"
    trouble: str = "(>_<)"
    works: tuple[str, ...] = ()         # shown in turn while it works. An agent that is not built yet has none

    @property
    def awake(self) -> bool:
        return bool(self.works)


TAOYAN = Member("✿", "TaoYan", "color(169)", glad="(^ω^)", works=("(･_･)", "(･~･)"))        # the Black Rose
DANDELION = Member("❋", "Dandelion", "color(136)", trouble="(x_x)", works=("(o_O)?", "(O_o)?"))
DAISY = Member("❁", "Daisy", "color(35)", glad="(•ᴗ•)ﾉ", trouble="(;-_-)", works=("(⌐■_■)", "(⌐■o■)"))
CREW = (DANDELION, DAISY, Member("✾", "Violet"), Member("❃", "Snapdragon"), Member("✻", "Spider Lily"),
        Member("❀", "Forget-me-not"))
ASLEEP = "(-_-) zzz"
