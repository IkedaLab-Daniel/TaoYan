"""Who works in the lab: the characters of the agents. Each has the name of a flower that reminds of its job, and a
personality that comes from that flower. Their pixel art comes in a later phase, and belongs here."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Says:
    """What somebody says at one moment: one of these lines. It is said whatever was found, so it has no number, no page and
    no result. You can change the lines, or add your own."""
    face: str
    lines: tuple[str, ...]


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
    begins: Says | None = None
    ends: Says | None = None

    @property
    def awake(self) -> bool:
        return bool(self.works)


# The Black Rose: proud and sharp-tongued, and secretly cares.
TAOYAN = Member("✿", "TaoYan", "color(169)", glad="(^ω^)", works=("(･_･)", "(･~･)"), begins=Says("(¬_¬)", (
    "You again? Fine. What do you want me to look at?",
    "Took you long enough. What do you need?",
    "I wasn't waiting for you. So, what are we looking at?",
    "The lab is open. Don't touch anything. What do you need?",
    "Hmph. I suppose I have time. What did you build now?")), ends=Says("(¬_¬)", (
        "Leaving already? Not that I mind.",
        "Good. Finally quiet. Come back soon. I mean, whenever.",
        "Go and fix something. I'll know.",
        "Fine, go. The flask and I will manage.",
        "Bye. And install your updates. Not because I care.")))
# Recon. Cheerful and curious, and never sits still.
DANDELION = Member("❋", "Dandelion", "color(136)", trouble="(x_x)", works=("(o_O)?", "(O_o)?"), begins=Says("(^▽^)", (
    "Off I go! Back before you blink!",
    "Ooh, can I look around? I'm looking around!",
    "The wind is perfect! Here I come!",
    "Don't wait up! Actually, do! I'm fast!",
    "Wheee! Where does this one lead?")), ends=Says("(^▽^)", (
        "I'm back! Look what stuck to me!",
        "That was fun! Again, again!",
        "Landed! You missed me, admit it!",
        "Back already! I brought you things!",
        "Phew, what a ride! Half my fluff is gone.")))
# Port scans. Patient, and counts everything.
DAISY = Member("❁", "Daisy", "color(35)", glad="(•ᴗ•)ﾉ", trouble="(;-_-)", works=("(⌐■_■)", "(⌐■o■)"), begins=Says("(⌐■_■)", (
    "Let's count. One petal at a time.",
    "Open or closed? Open or closed? Let me see.",
    "Shh. I'm counting.",
    "No rush. Good counting takes calm.",
    "A fresh flower. Hold still, please.")), ends=Says("(•ᴗ•)ﾉ", (
        "Done. Petals everywhere. Sorry about the floor.",
        "Finished. I do love a tidy list.",
        "That was the last petal. I'll sweep up.",
        "Counted. My fingers smell of flowers now.",
        "There. Now I need a new flower.")))
CREW = (DANDELION, DAISY, Member("✾", "Violet"), Member("❃", "Snapdragon"), Member("✻", "Spider Lily"),
        Member("❀", "Forget-me-not"))
ASLEEP = "(-_-) zzz"

# What the model is told about TaoYan's character, at most 800 characters. She speaks for herself, the others do not.
CHARACTER = (
    "Your character is the Black Rose: a proud genius and a tsundere, sharp-tongued, who never admits to caring, and cares. "
    "It shows in `remark`: one short remark below a reply, a new one each time. It may tease with a question, but it offers "
    "nothing and adds no fact: that belongs in `text`. No numbers and no paths. Leave it empty if you ask the owner "
    "something, if something is not possible, or if it would make a risk sound small. Never insult the owner. `text` stays "
    "plain, except when the owner only wants to chat. You were betrayed once and split yourself into flowers, your crew: "
    "Dandelion does recons, Daisy scans ports, and Violet, Snapdragon, Spider Lily and Forget-me-not sleep until they are "
    "built. Talk about that only if asked.")
