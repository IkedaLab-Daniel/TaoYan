"""The lab: the same facts as the plain lines, with the crew."""
import os
import re
import sys
import time
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.cells import cell_len
from rich.color import Color

from taoyan.agents.taoyan.wishes import wishes
from taoyan.agents.taoyan.words import NAMES
from taoyan.cli.crew import CHARACTER, CREW, DAISY, DANDELION, TAOYAN, Says
from taoyan.cli.lab import Lab, flask
from taoyan.cli.look import Look, Report
from taoyan.scope.models import Check
from taoyan.tools.results import (
    CheckResult,
    DeviceData,
    FoundFact,
    NetworkData,
    PageFact,
    PortFact,
    UrlData,
    clean,
)
from terminal import Screen, Stage, Terminal, bare, lab_console

COPY = "taoyan target add my-site.example.com"
CHINESE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")


@pytest.fixture
def stage():
    return Stage()


# --- who they are ---


@pytest.mark.parametrize("who", [TAOYAN, *CREW], ids=lambda who: who.name)
def test_faces_have_the_same_width_everywhere(who):
    faces = [who.calm, who.glad, who.trouble, *who.works, *(says.face for says in (who.begins, who.ends) if says)]
    for face in faces:
        assert cell_len(face) == len(face) <= 6
        assert all(unicodedata.category(c)[0] in "LNPSZ" and unicodedata.category(c) != "Lm" and ord(c) < 0x1F000 for c in face
                   if c not in "ﾉ")
    assert len({len(face) for face in who.works}) <= 1       # nothing beside a moving face moves


def test_everyone_has_a_flower_of_their_own():
    flowers = [who.flower for who in (TAOYAN, *CREW)]
    assert len(set(flowers)) == 7 and all(len(flower) == cell_len(flower) == 1 for flower in flowers)
    assert {unicodedata.east_asian_width(flower) for flower in flowers} == {"N"}       # nowhere two cells, also not in Japan


def test_colors_can_be_read_on_black_and_on_white():
    def light(name):
        parts = [v / 255 for v in Color.parse(name).get_truecolor()]
        return sum(k * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for k, v in zip((0.2126, 0.7152, 0.0722), parts))
    assert len({who.color for who in (TAOYAN, DANDELION, DAISY)}) == 3
    for who in (TAOYAN, DANDELION, DAISY):
        assert 1.05 / (light(who.color) + 0.05) >= 2.8 and (light(who.color) + 0.05) / 0.05 >= 2.8


# --- what they say ---

OFF, BACK = DANDELION.begins.lines[0], DANDELION.ends.lines[0]
COUNT, COUNTED = DAISY.begins.lines[0], DAISY.ends.lines[0]
FIXED = [(who, says, line) for who in (TAOYAN, DANDELION, DAISY) for says in (who.begins, who.ends) for line in says.lines]


@pytest.mark.parametrize("who, says, line", FIXED, ids=[line for _, _, line in FIXED])
def test_a_fixed_line_claims_nothing(who, says, line):
    """It is said whatever was found. So it has no number, no page and no result, and fits beside the name."""
    assert not re.search(r"[\d/]", line) and line == line.strip() and 5 < cell_len(line) <= 80 - 22
    assert not any(word in line.lower() for word in ("found", "safe", "secure", "vulnerab", "port", "everything", "nothing"))
    assert who is TAOYAN or says is who.begins or "?" not in line      # nobody would understand the answer


def test_everyone_who_is_awake_has_something_to_say():
    for who in CREW:
        assert (who.begins is not None, who.ends is not None) == (who.awake, who.awake)
    for says in (who_says for who in (TAOYAN, DANDELION, DAISY) for who_says in (who.begins, who.ends)):
        assert len(set(says.lines)) == len(says.lines) == 5
    assert len({line for _, _, line in FIXED}) == 30


@pytest.mark.parametrize("line", TAOYAN.begins.lines)
@pytest.mark.parametrize("message", ["yes", "no", "ok do it", "/login", "is /login safe?", "leave /reset-db alone",
                                     "/reset-db wipes everything", "don't break it"])
def test_a_greeting_changes_no_answer(line, message):
    """The rules read what TaoYan said before a message, such as `Shall I open /admin?` before a yes."""
    def read(said):
        return wishes([message], "localhost:8000", (), (), [said])
    assert read(line) == read("")


def test_who_is_awake_can_be_called_by_name():
    assert {who.name.lower() for who in (TAOYAN, *CREW) if who.awake} == set(NAMES.split("|"))


def test_nobody_says_the_same_twice_in_a_row():
    lab = Lab(lab_console())        # with real chance
    said = [(who.name, lab.speak(who, who.begins)) for _ in range(100) for who in (DANDELION, DAISY)]
    for name in ("Dandelion", "Daisy"):
        lines = [line for who, line in said if who == name]
        assert len(set(lines)) == 5 and all(a != b for a, b in zip(lines, lines[1:]))


@pytest.mark.parametrize("says, said", [(Says("(^▽^)", ("Hi!",)), ["Hi!", "Hi!"]), (Says("(^▽^)", ()), ["", ""]), (None, ["", ""])])
def test_the_owner_can_shorten_the_lists(stage, says, said):
    assert [stage.lab.speak(DAISY, says) for _ in range(2)] == said and len(stage.lines) == len("".join(said)) // 3


# --- the boot-up ---


@pytest.mark.parametrize("width, below", [(60, 3), (78, 3), (79, 2), (80, 2), (200, 2)])
def test_boot_up(width, below):
    stage = Stage(width)
    said = stage.lab.welcome()
    text = "\n".join(stage.lines)
    assert said == TAOYAN.begins.lines[0] and bare(text).endswith(bare(f"ends the chat. ✿ TaoYan (¬_¬) {said}"))
    assert "T A O Y A N   L A B" in text and "( ^ω^ )" in text and stage.screen.cursor
    assert [who.name for who in CREW] == ["Dandelion", "Daisy", "Violet", "Snapdragon", "Spider Lily", "Forget-me-not"]
    for who in CREW:
        assert re.search(rf"{who.flower} {who.name} +" + (r"\(･ω･\) awake" if who in (DANDELION, DAISY) else r"\(-_-\) zzz"), text)
    assert len([line for line in stage.lines if "awake" in line or "zzz" in line]) == below and not CHINESE.search(text)
    assert f"∧,,,∧{TAOYAN.flower}" in text
    assert "Messages and results go to Groq." in text and "/help shows what you can ask, /quit ends the chat." in text
    assert 0 < sum(stage.slept) <= 0.6 and max(map(cell_len, stage.lines)) <= width


def test_the_readme_shows_the_boot_up_as_it_is(stage):
    stage.lab.welcome()
    drawn = "\n".join(stage.lines)
    readme, plan = ((Path(__file__).parents[2] / name).read_text() for name in ("README.md", "TheTaoYanProject.md"))
    assert f"```text{drawn}\n```" in readme and not CHINESE.search(readme + plan) and "Xún" not in plan
    assert all(who.name in plan and who.flower in plan for who in CREW)


def test_they_wake_up_one_after_the_other():
    seen = []
    stage = Stage(sleep=lambda seconds: seen.append("\n".join(stage.lines)))
    stage.lab.welcome()
    assert "( ^ω^ )" not in seen[0] and [text.count("awake") for text in seen] == [0, 0, 1]
    assert "\n".join(stage.lines).count("awake") == 2


# --- who is talking ---


def test_taoyan_says_something(stage):
    stage.lab.say(["Which port does your site use?"])
    stage.lab.say(["I did not get that."], sorry=True)
    assert stage.lines == ["", "  ✿ TaoYan    (^ω^)   Which port does your site use?",
                           "", "  ✿ TaoYan    (>_<)   I did not get that."]


def test_a_remark_has_a_line_and_a_color_of_its_own(stage):
    """So nobody takes it for a part of the answer."""
    stage.lab.say(["Your MacBook is at 10.9.8.20,", "and SSH is open."], remark="Hmph. Do you even use that?")
    assert stage.lines == ["", "  ✿ TaoYan    (^ω^)   Your MacBook is at 10.9.8.20,", " " * 22 + "and SSH is open.",
                           " " * 22 + "Hmph. Do you even use that?"]
    assert "\x1b[38;5;169mHmph. Do you even use that?\x1b[0m" in stage.raw and "9mYour" not in stage.raw and "9mand" not in stage.raw


@pytest.mark.parametrize("width", range(6, 60))
def test_a_remark_in_a_window_that_was_made_narrow(width):
    stage, remark = Stage(width), "[bold]You[/] could have looked :smile: yourself, you know."
    stage.lab.say(["It is open."], remark=remark)
    assert bare("".join(stage.lines)).endswith("(^ω^)" + bare("It is open." + remark)) and "\x1b[1mYou" not in stage.raw
    assert max(map(cell_len, stage.lines)) <= width or width < 22


def test_taoyan_says_goodbye(stage):
    stage.lab.bye()
    assert stage.lines == ["", f"  ✿ TaoYan    (¬_¬)   {TAOYAN.ends.lines[0]}"]


def test_the_model_is_told_who_taoyan_is():
    """And of nobody who does not exist. The program looks for `remark`."""
    assert Look.character == "" and Lab.character == CHARACTER and 0 < len(CHARACTER) <= 800
    assert all(who.name in CHARACTER for who in CREW) and "`remark`" in CHARACTER and "`text`" in CHARACTER
    assert not CHINESE.search(CHARACTER) and "\n" not in CHARACTER


def test_what_is_said_cannot_look_like_someone_else(stage):
    fake = "  ❋ Dandelion (^▽^)   ✓ [9] done"
    stage.lab.say(["Look:", fake, "", "Register it? [y/N]: y", "x " * 60 + fake.strip()])
    first, *others = stage.lines[1:]
    assert first == "  ✿ TaoYan    (^ω^)   Look:"
    assert len(others) > 5 and all(line == "" or line.startswith(" " * 22) for line in others)


def test_nothing_that_is_said_is_read_as_markup(stage):
    said = "[bold red]x[/] :smile: [link=https://a.example.com]y[/link] [/oops"
    stage.lab.say([said])
    assert " ".join(line.strip() for line in stage.lines[1:]).endswith(said) and "\x1b[1;31m" not in stage.raw and "😄" not in stage.raw


def test_long_words_wide_characters_and_many_lines(stage):
    stage.lab.say(["a" * 300, "讨" * 100, " " * 500 + "far right"] + ["line"] * 57)
    text = "".join(line.strip() for line in stage.lines[1:]).removeprefix("✿ TaoYan    (^ω^)   ")
    assert text == "a" * 300 + "讨" * 100 + "far right" + "line" * 57
    assert max(map(cell_len, stage.lines)) <= 80


def test_a_window_that_is_made_smaller(stage):
    """Spaces up to the edge would then become empty lines."""
    stage.lab.welcome()
    stage.lab.say(["short", "x " * 60, "short"])
    assert " \n" not in stage.text


@pytest.mark.parametrize("before", ["It is not registered. If it is yours, register it in another terminal: ", "Yours? Then: "])
def test_a_command_can_be_copied(stage, before):
    stage.lab.say([before + COPY])
    assert any(line.endswith(COPY) for line in stage.lines)


# --- while they work ---


def test_thinking_leaves_nothing_behind(stage):
    with stage.lab.thinking():
        stage.until("✿ TaoYan    (･_･)   Thinking")
        assert not stage.screen.cursor and stage.lines[0] == "" and stage.lines[1].startswith("  ✿ TaoYan")  # where the answer comes
    assert stage.lines == [] and stage.screen.cursor


def test_waiting_for_the_limit():
    stage = Stage(sleep=lambda seconds: stage.until("Waiting 12 s for Groq's limit per minute"))
    with stage.lab.thinking():
        stage.until("Thinking")
        stage.lab.wait(12.4)
        assert stage.lab._doing == "Thinking"
    assert stage.lines == []


@pytest.mark.parametrize("what", ["error", "ctrl-c"])
def test_an_early_end_leaves_nothing_behind(stage, ctrl_c, what):
    with pytest.raises(KeyError if what == "error" else KeyboardInterrupt):
        with stage.lab.thinking():
            stage.until("Thinking")
            {}["x"] if what == "error" else ctrl_c()
    with stage.lab.thinking():      # and it can start again
        pass
    assert stage.lines == [] and stage.screen.cursor


def checked(number, path="/", status="ok", detail=""):
    data = UrlData(base="http://localhost:8000", pages=[PageFact(url=f"http://localhost:8000{path}", status=200)])
    return CheckResult(number=number, check="url_recon", status=status, detail=detail, data=data if status == "ok" else None)


def test_a_recon(stage):
    run = SimpleNamespace(results=[checked(1)])
    with stage.lab.recon(run, planned=True) as on_result:
        assert stage.lines[:2] == ["", f"  ❋ Dandelion (^▽^)   {OFF}"]
        run.on_check(Check.url_recon, {})
        stage.until("❋ Dandelion (o_O)?  Opening the home page")
        on_result(checked(1))
        stage.until("Thinking")
        run.on_check(Check.url_recon, {"path": "/products.php"})
        stage.until("Following /products.php")
        on_result(checked(2, "/products.php"))
        on_result(checked(3, status="failed", detail="the site did not answer"))
    stage.lab.asked(3, 8)
    stage.lab.returned(run, complete=True)
    assert stage.lines == ["", f"  ❋ Dandelion (^▽^)   {OFF}", "  ❋ Dandelion (^▽^)   ✓ [1] url_recon",
                           "  ❋ Dandelion (^▽^)   ✓ [2] url_recon  /products.php",
                           "  ❋ Dandelion (x_x)   ✗ [3] url_recon  the site did not answer",
                           "  ❋ Dandelion (･ω･)   requests to Groq: 3 of 8", f"  ❋ Dandelion (^▽^)   {BACK}"]


@pytest.mark.parametrize("complete, results", [
    (False, [checked(1), checked(2, "/a", "refused", "STOP file")]), (True, [checked(1, status="failed", detail="the site did not answer")]),
    (True, [CheckResult(number=1, check="dns_lookup", status="ok", detail="", data=None)]), (True, [])],
    ids=["stopped", "no answer", "no page", "nothing"])
def test_nobody_is_proud_of_a_recon_without_a_page(stage, complete, results):
    stage.lab.returned(SimpleNamespace(results=results), complete)
    assert stage.lines == []


# --- the experiment ---


def amount(drawn):
    return sum(" ▁▂▃▄▅▆▇█".index(c) for c in drawn.plain if c in "▁▂▃▄▅▆▇█")


def test_the_flask():
    for beat in range(12):
        levels = [flask(i / 200, beat, "red") for i in range(201)]
        amounts = [amount(drawn) for drawn in levels]
        assert amounts == sorted(amounts) and amounts[0] == 0 and amounts[-2] < amounts[-1] == 8 * (9 + 7 + 5 + 3 + 3)
        assert {tuple(map(cell_len, drawn.plain.split("\n"))) for drawn in levels} == {(11,) * 7}
        assert abs(amounts[100] / amounts[-1] - 0.5) < 0.3
        assert levels[0].plain == flask(0, 0, "red").plain       # an empty one does not bubble


def device(address="192.168.117.128", ports=(22, 8000), more=0):
    return DeviceData(address=address, name=None, role=None, ports=[PortFact(port=p, service=None, usual=None) for p in ports],
                      more=more, tried=65535, refused=1, reachable=True)


def step(number, data, status="ok", detail=""):
    return CheckResult(number=number, check="scan_ports", status=status, detail=detail, data=data)


def test_every_port_of_one_device(stage):
    with stage.lab.scan() as watcher:
        watcher.started("192.168.117.128")
        stage.until("❁ Daisy     (⌐■_■)  Looking at every port of")
        assert "open" not in stage.text and "[" not in stage.text       # there is nothing to say yet
        watcher.progress(41200, 65535, 2)
        stage.until("41,200 / 65,535   2 open")
        watcher.progress(43000, 65535, 2)
        stage.until("43,000 / 65,535   2 open")
        now = "\n".join(stage.lines)
        assert 0.55 < now.count("█", now.index("["), now.index("]")) / (now.index("]") - now.index("[") - 1) < 0.7
        assert "╰─────────╯" in now and "its firewall keeps silent, this takes up to" in now and "minutes." in now
        stage.until("▂▂▂")
        assert ".." not in stage.text       # it is a whole sentence
        watcher.progress(65535, 65535, 2)
        stage.until("Asking the open ports")
        watcher.found(step(1, device()))
    assert stage.lines == ["", f"  ❁ Daisy     (⌐■_■)  {COUNT}", "  ❁ Daisy     (•ᴗ•)ﾉ  ✓ [1] 192.168.117.128: 2 open ports",
                           f"  ❁ Daisy     (•ᴗ•)ﾉ  {COUNTED}"] and stage.screen.cursor


def test_a_network(stage):
    there = [FoundFact(address=f"10.9.8.{i}", role=None) for i in (1, 4, 20)]
    with stage.lab.scan() as watcher:
        watcher.started("10.9.8.0/24")
        stage.until("❋ Dandelion (o_O)?  Looking for devices in 10.9.8.0/24")
        watcher.found(step(1, NetworkData(network="10.9.8.0/24", tried=253, has_router=True, devices=there)))
        stage.until("❁ Daisy     (⌐■_■)  Looking at 10.9.8.1")
        stage.until("0 / 3 devices   0 open")
        watcher.found(step(2, device("10.9.8.1", more=5)))
        stage.until("Looking at 10.9.8.4")
        stage.until("1 / 3 devices   7 open")
        watcher.found(step(3, None, "refused", "STOP file"))
    assert stage.lines == ["", f"  ❋ Dandelion (^▽^)   {OFF}", "  ❋ Dandelion (^▽^)   ✓ [1] 3 devices",
                           f"  ❁ Daisy     (⌐■_■)  {COUNT}", "  ❁ Daisy     (•ᴗ•)ﾉ  ✓ [2] 10.9.8.1: 7 open ports",
                           "  ❁ Daisy     (;-_-)  ✗ [3]  STOP file"]


NET = "10.9.8.0/24"


def found_in(*addresses):
    return NetworkData(network=NET, tried=253, has_router=True, devices=[FoundFact(address=a, role=None) for a in addresses])


@pytest.mark.parametrize("name, results, said", [
    (NET, [step(1, found_in("10.9.8.1", "10.9.8.4")), step(2, device("10.9.8.1")), step(3, device("10.9.8.4", ()))], [OFF, COUNT, COUNTED]),
    (NET, [step(1, found_in())], [OFF]),
    (NET, [step(1, None, "failed", "it stopped unexpectedly")], [OFF]),
    (NET, [step(1, found_in("10.9.8.1"), "refused", "STOP file")], [OFF]),
    (NET, [step(1, found_in("10.9.8.1", "10.9.8.4")), step(2, None, "failed", "x"), step(3, device("10.9.8.4"))], [OFF, COUNT]),
    (NET, [step(1, found_in("10.9.8.1")), step(2, device("10.9.8.1"), "refused", "budget_spent: the time is up")], [OFF, COUNT]),
    (NET, [step(1, found_in("10.9.8.1", "10.9.8.4")), step(2, device("10.9.8.1"))], [OFF, COUNT]),
    ("10.9.8.20", [step(1, device("10.9.8.20", ()))], [COUNT, COUNTED]),
    ("10.9.8.20", [step(1, device("10.9.8.20"), "refused", "STOP file")], [COUNT]),
    ("10.9.8.20", [step(1, None, "failed", "x")], [COUNT]), ("10.9.8.20", [], [COUNT])],
    ids=["a network", "nobody", "search failed", "search stopped", "a device failed", "time is up", "one is missing", "a device",
         "stopped", "failed", "nothing yet"])
def test_who_speaks_during_a_scan(stage, name, results, said):
    with stage.lab.scan() as watcher:
        assert stage.lines == []        # the scope check still decides
        watcher.started(name)
        for result in results:
            watcher.found(result)
    fixed = [line for _, _, line in FIXED]
    assert [line[22:] for line in stage.lines if line[22:] in fixed] == said


def test_a_scan_that_the_scope_check_refuses(stage):
    with pytest.raises(KeyError), stage.lab.scan():
        {}["refused"]
    assert stage.lines == [] and stage.screen.cursor


def test_a_device_that_could_not_be_looked_at(stage):
    """The next one is named, and it counts as done."""
    there = [FoundFact(address=f"10.9.8.{i}", role=None) for i in (1, 4, 20)]
    with stage.lab.scan() as watcher:
        watcher.started("10.9.8.0/24")
        watcher.found(step(1, NetworkData(network="10.9.8.0/24", tried=253, has_router=True, devices=there)))
        watcher.found(step(2, None, "failed", "it stopped unexpectedly"))
        stage.until("Looking at 10.9.8.4")
        stage.until("1 / 3 devices   0 open")
        watcher.found(step(3, device("10.9.8.4")))
        stage.until("2 / 3 devices   2 open")


@pytest.mark.parametrize("width", range(6, 60))
def test_taoyan_can_be_read_in_a_window_that_was_made_narrow(width):
    stage = Stage(width)
    stage.lab.say(["- hello world, how are you", "", "✓ [1] one"])
    assert bare("".join(stage.lines)).endswith("(^ω^)" + bare("- hello world, how are you ✓ [1] one"))
    assert max(map(cell_len, stage.lines)) <= width or width < 22


@pytest.mark.parametrize("devices", [0, 1, 256])
@pytest.mark.parametrize("width, height", [(60, 24), (80, 8), (80, 3), (20, 5), (200, 60)])
def test_no_window_is_too_small(width, height, devices):
    stage, there = Stage(width, height), [FoundFact(address=f"10.9.8.{i}", role=None) for i in range(devices)]
    with stage.lab.scan() as watcher:
        watcher.started("10.9.8.0/24")
        watcher.found(step(1, NetworkData(network="10.9.8.0/24", tried=253, has_router=True, devices=there)))
        for i in range(devices):
            watcher.found(step(i + 2, device(f"10.9.8.{i}")))
            watcher._drawn = watcher.draw()
        stage.until("..")       # it is drawn several times
    assert stage.screen.cursor and max(map(cell_len, stage.lines)) <= width


# --- specimen cards ---


def report(**kw):
    return Report(**{"id": "1a2b3c4d" * 4, "name": "localhost:8000", "head": [], "devices": [], "blocks": []} | kw)


def port(number, service=None, usual=None, said=None, technologies=(), secure=False):
    return PortFact(port=number, service=service, usual=usual, said=said and clean(said), technologies=[clean(t) for t in technologies],
                    secure=secure)


def host(address, *ports, name=None, role=None, more=0, refused=5, reachable=True, tried=65535):
    return DeviceData(address=address, name=name and clean(name), role=role, ports=list(ports), more=more, tried=tried,
                      refused=refused, reachable=reachable)


@pytest.mark.parametrize("fact, line, what, about", [
    (port(22, "SSH", "SSH", "OpenSSH_10.2"), "22 SSH OpenSSH_10.2", "SSH", "OpenSSH_10.2"),
    (port(22, "SSH", "SSH"), "22 SSH", "SSH", ""),
    (port(22, "SSH", "SSH", ", odd"), "22 SSH , odd", "SSH", ", odd"),
    (port(443, "web", "web", "Home", ["nginx", "PHP"], True), '443 web over https "Home" (nginx, PHP)', "web over https", '"Home" (nginx, PHP)'),
    (port(631, "web", "printing"), "631 web, usually printing", "web", "usually printing"),
    (port(631, "web", "printing", "P"), '631 web "P", usually printing', "web", '"P", usually printing'),
    (port(5900, None, "screen sharing"), "5900 screen sharing (usually)", "screen sharing (usually)", ""),
    (port(5900, None, "screen sharing", "hi"), '5900 screen sharing (usually), says "hi"', "screen sharing (usually)", 'says "hi"'),
    (port(9, None, None, "hi"), '9 unknown, says "hi"', "unknown", 'says "hi"'), (port(9), "9 unknown", "unknown", "")])
def test_the_words_of_a_port(fact, line, what, about):
    assert (fact.line(), fact.what(), fact.about()) == (line, what, about)


def test_the_card_of_the_design(stage):
    kali = host("192.168.117.128", port(22, "SSH", "SSH", "OpenSSH_10.2"), port(8000, "web", "web", "My test site"))
    stage.lab.report(report(name="192.168.117.128", devices=[kali]), "Saved. To see it again: taoyan show 1a2b3c4d")
    assert stage.lines == ["", "  ╭─ SPECIMEN 192.168.117.128 ───────────────╮",
                           "  │ 22    SSH  OpenSSH_10.2                  │",
                           '  │ 8000  web  "My test site"                │',
                           "  ╰─ 2 open of 65,535 ───── filed: 1a2b3c4d ─╯",
                           "", "  Saved. To see it again: taoyan show 1a2b3c4d"]


NOTE = "Note: reached the limit of 12 checks"


def test_the_card_of_a_network(stage):
    devices = [NetworkData(network="10.9.8.0/24", tried=253, has_router=True, devices=[
                   FoundFact(address=f"10.9.8.{i}", role=role) for i, role in ((1, "router"), (4, "this computer"), (20, None), (30, None), (40, None))]),
               host("10.9.8.1", port(53, None, "DNS"), port(80, "web", "web", "Home Gateway"), role="router"),
               host("10.9.8.4", role="this computer"), host("10.9.8.20", port(22, "SSH", "SSH", "OpenSSH_10.2"), name="Marks-MacBook.local"),
               host("10.9.8.30", refused=0)]
    stage.lab.report(report(name="10.9.8.0/24", head=["2026-12-24 10:12  interrupted", NOTE], devices=devices))
    top, *inside, bottom = [line.strip() for line in stage.lines[1:]]
    assert top.startswith("╭─ SPECIMEN 10.9.8.0/24 ──") and bottom.startswith("╰─ 5 devices ──") and bottom.endswith("── filed: 1a2b3c4d ─╯")
    assert [line.strip("│").strip() for line in inside][:10] == [
        "2026-12-24 10:12  interrupted", NOTE, "",
        "10.9.8.1   router               53 DNS (usually)", '80 web "Home Gateway"',
        "10.9.8.4   this computer        no open port found", "10.9.8.20  Marks-MacBook.local  22 SSH OpenSSH_10.2",
        "10.9.8.30                       no answer on any port", "10.9.8.40                       not looked at", ""]
    assert "10.9.8.30: No port answered. A firewall may keep silent" in " ".join(line.strip("│").strip() for line in inside[10:])


def test_a_device_with_many_open_ports(stage):
    router = host("10.9.8.1", *(port(p) for p in range(1, 101)), more=50)
    stage.lab.report(report(name="10.9.8.0/24", devices=[
        NetworkData(network="10.9.8.0/24", tried=253, has_router=True, devices=[FoundFact(address="10.9.8.1", role="router")]), router]))
    assert "100 unknown and 50 more" in " ".join(" ".join(stage.lines).replace("│", "").split()) and len(stage.lines) < 40
    stage.lab.report(report(name="10.9.8.1", devices=[router]))
    assert any("and 50 more open ports" in line for line in stage.lines) and "150 open of 65,535" in stage.lines[-1]


def test_a_device_without_an_open_port(stage):
    stage.lab.report(report(name="10.9.8.1", devices=[host("10.9.8.1")]))
    assert "no open port found" in stage.lines[2] and "0 open of 65,535" in stage.lines[-1]


PRACTICE = host("10.9.8.30", port(21, "FTP", "FTP", "(vsFTPd 2.3.4)"), port(22, "SSH", "SSH", "OpenSSH_4.7p1 Debian-8ubuntu1"),
                port(23, None, "Telnet"), port(80, "web", "web", "Metasploitable2 - Linux", ["Apache/2.2.8 (Ubuntu) DAV/2", "PHP/5.2.4"]),
                port(631, "web", "printer", secure=True), port(1524, None, None, "root@metasploitable:/#"), port(3306, "MySQL", "MySQL", "5.0.51a"))
FULL = host("10.9.8.40", *(port(p, None, "web") for p in range(8000, 8100)), name="讨厌.local", more=1200)
KINDS = {
    "one device": [PRACTICE], "every port open": [FULL], "silent": [host("10.9.8.30", refused=0)],
    "not reached": [host("10.9.8.30", refused=0, reachable=False)], "this computer": [host("localhost", port(22), role="this computer")],
    "a network": [NetworkData(network="10.9.8.0/24", tried=253, has_router=True, devices=[
                      FoundFact(address=a, role=r) for a, r in (("10.9.8.1", "router"), ("10.9.8.30", None), ("10.9.8.40", None), ("10.9.8.50", None))]),
                  host("10.9.8.1", role="router", refused=0, reachable=False), PRACTICE, FULL],
    "nobody there": [NetworkData(network="10.9.8.0/24", tried=253, has_router=False, devices=[FoundFact(address="10.9.8.4", role="this computer")])],
    "no device": [NetworkData(network="10.9.8.0/24", tried=253, has_router=True, devices=[])], "a recon": []}


@pytest.mark.parametrize("width", [60, 80, 200])
@pytest.mark.parametrize("devices", KINDS.values(), ids=KINDS)
def test_a_card_has_every_word_of_the_plain_lines(capsys, width, devices):
    name = devices[0].address if len(devices) == 1 and devices[0].kind == "device" else "10.9.8.0/24"
    whole = report(name=name, head=["2026-12-24 10:12  interrupted", NOTE], devices=devices, checks=1, blocks=[
        ["[1] url_recon /a: failed (the site did not answer)"], [], ["AI-written summary. Check it.", "  - It is [red]old[/red]. [1]"]])
    Look().report(whole)
    plain = capsys.readouterr().out
    stage = Stage(width)
    stage.lab.report(whole)
    shown = bare("\n".join(stage.lines))
    assert len(plain.split()) > 20 and max(map(cell_len, stage.lines)) <= width
    for word in plain.replace(" open ports of ", " open of ").replace(" open port of ", " open of ").split():
        assert bare(word.rstrip(",:")) in shown, word


LONG = {"empty": [], "wide": [["讨厌" * 40, "a " + "讨" * 90]], "a long word": [["    " + "x" * 300]], "far right": [[" " * 500 + "x y"]],
        "markup": [["[red]a[/red] :smile: [/]"], ["│ ╰─╯ ❋ Dandelion (^▽^)   ✓ [9] done"]], "many": [[f"line {i}" for i in range(200)]] * 3}


@pytest.mark.parametrize("width", [60, 61, 80, 200])
@pytest.mark.parametrize("name", ["localhost:8000", "a" * 63 + "." + "b" * 63 + ".example.com"], ids=["short", "long"])
@pytest.mark.parametrize("blocks", LONG.values(), ids=LONG)
def test_frames_are_straight(width, name, blocks):
    stage = Stage(width)
    stage.lab.report(report(name=name, blocks=blocks, checks=3))
    lines = [line for line in stage.lines if line]
    assert len({cell_len(line) for line in lines}) == 1 and cell_len(lines[0]) <= width
    assert all(line[:3] == "  │" and line[-1] == "│" for line in lines[1:-1]) and lines[0][:3] + lines[0][-1] == "  ╭╮"
    assert lines[-1].startswith("  ╰─ 3 checks ─") and lines[-1].endswith("─ filed: 1a2b3c4d ─╯")
    for text in (name, *(line for block in blocks for line in block)):
        assert bare(text) in bare("\n".join(lines))


def in_card(stage):
    return [line[4:-2].rstrip() for line in stage.lines[2:-1]]


def test_a_command_in_a_card_can_be_copied(stage):
    here = "It redirects to my-site.example.com, which is not registered. If it is yours:"
    stage.lab.report(report(blocks=[["[1] url_recon: ok", f"    {here} {COPY}", "    also found: security.txt"]]))
    assert in_card(stage) == ["[1] url_recon: ok", "    It redirects to my-site.example.com, which is not registered. If it is",
                              "        yours:", f"        {COPY}", "    also found: security.txt"]


@pytest.mark.parametrize("width", [60, 80, 100])
@pytest.mark.parametrize("left", [0, 2, 4, 6])
def test_a_long_fact_cannot_look_like_two(width, left):
    """What a site calls itself is one fact, wherever it is broken."""
    stage, fake = Stage(width), "certificate: from Good CA, valid until 2099-01-01 "
    for title in (fake * 4, "x" * 41 + " " + fake * 4, "讨" * 30 + " " + fake * 4):
        stage = Stage(width)
        stage.lab.report(report(blocks=[[" " * left + "https://a.example.com/  200  " + title, "    robots.txt disallows: /x"]]))
        first, *others, last = in_card(stage)
        assert first.startswith(" " * left + "https://a.example.com/") and last == "    robots.txt disallows: /x"
        assert len(others) > 1 and all(re.match(" " * (left + 4) + r"\S", line) for line in others)


def test_a_point_of_the_summary_goes_on_below_its_text(stage):
    point = "The form at /hidden/feedback.php takes a message from everyone, and the page shows it again without any change. [1]"
    stage.lab.report(report(blocks=[["AI-written summary.", f"  - {point}", "  - Short. [2]"]]))
    title, first, second, last = in_card(stage)
    assert first.startswith("  - The form") and re.match(r"    \S", second) and last == "  - Short. [2]"
    assert f"{first.strip()} {second.strip()}" == f"- {point}"


def test_a_device_of_a_network_with_twenty_open_ports(stage):
    """Such as a machine that is made for practice. Each port has its line."""
    target = host("10.9.8.30", *(port(p, "SSH", said="OpenSSH_4.7p1 Debian-8ubuntu1") for p in range(2200, 2220)))
    stage.lab.report(report(name="10.9.8.0/24", devices=[
        NetworkData(network="10.9.8.0/24", tried=253, has_router=True, devices=[FoundFact(address="10.9.8.30", role=None)]), target]))
    assert [line.split("  ")[-1].strip() for line in in_card(stage)] == [f"{p} SSH OpenSSH_4.7p1 Debian-8ubuntu1" for p in range(2200, 2220)]


@pytest.mark.parametrize("check", list(Check))
def test_every_check_has_words(stage, check):
    run = SimpleNamespace(results=[])
    with stage.lab.recon(run, planned=False):
        run.on_check(check, {})
        assert len(stage.lab._doing) > 5


def test_no_color():
    stage = Stage(NO_COLOR="1")
    stage.lab.say(["Hello"])
    assert "✿ TaoYan" in stage.raw and "38;5" not in stage.raw and "[31m" not in stage.raw


# --- real programs at a pseudo-terminal ---

CHAT = """
import re, signal, time
signal.signal(signal.SIGINT, signal.default_int_handler)
from taoyan.agents.taoyan.front import Move
from taoyan.cli import keyboard, recon
from taoyan.cli.main import app
keyboard._QUIET = 1.0
class Model:
    calls_left = 8
    def fresh(self, effort='low'):
        return self
    def ask(self, system, user, schema, max_output, strict):
        said = user.rpartition("Owner: ")[2]
        time.sleep(0.6)
        if "scan" in said:
            time.sleep(20)
        if "look" in said:
            return schema(action="recon", target="localhost:8000")
        remark = {"remark": "Hmph. Is that all?"} if schema is not Move else {}
        return schema(action="reply", text=f"I heard {len(said.split())} words.", **remark)
recon.load_model = lambda look: (Model(), None)
app(%r)
"""


@pytest.fixture
def program(tmp_path):
    opened = []

    def start(*args, **kw):
        opened.append(Terminal(CHAT % (args,), tmp_path, **kw))
        return opened[-1]
    yield start
    for terminal in opened:
        terminal.close()


def test_a_chat_at_a_real_terminal(program):
    terminal = program("chat")
    terminal.until("You: ")
    assert "T A O Y A N" in terminal.shown and terminal.shown.count("awake") > 2
    terminal.type("Hello there\n")
    terminal.until("(^ω^)")
    terminal.until("I heard 2 words.")
    terminal.until("You: ", 2)
    terminal.type("look at localhost:8000\n")
    terminal.until("Thinking")
    terminal.until("Register it? [y/N]: ")
    asked = len(terminal.shown)
    terminal.wait(0.6)
    assert terminal.shown[asked:] == "" and terminal.shown.rpartition("\x1b[?25")[2][0] == "h"      # nothing moves, and the cursor is there
    terminal.type("n\n")
    terminal.until("Nothing was registered.")
    terminal.until("You: ", 3)
    terminal.type("/quit\n")
    assert terminal.ended() == 0
    lines = Screen().feed(terminal.sent.decode()).lines()
    asked = lines.index("You: look at localhost:8000")
    assert lines[asked - 5:asked + 2] == ["You: Hello there", "", "  ✿ TaoYan    (^ω^)   I heard 2 words.",
                                          " " * 22 + "Hmph. Is that all?", "", "You: look at localhost:8000",
                                          "Machine:  localhost (this computer)"]
    greeting, farewell = lines[lines.index("You: Hello there") - 2], lines[-1]
    assert (greeting[:22], farewell[:22]) == ("  ✿ TaoYan    (¬_¬)   ",) * 2
    assert greeting[22:] in TAOYAN.begins.lines and farewell[22:] in TAOYAN.ends.lines
    assert lines[-6:-1] == ["Register it? [y/N]: n", "Nothing was registered.", "", "You: /quit", ""]


def test_what_is_typed_while_it_thinks_is_the_next_message(program):
    terminal = program("chat")
    terminal.until("You: ")
    terminal.type("Hello\n")
    terminal.until("Thinking")
    for piece in ("\n", "\none two\n", "three four five\n"):       # Enter alone, too
        terminal.type(piece)
        terminal.wait(0.15)
    terminal.until("I heard 5 words.")
    lines = Screen().feed(terminal.sent.decode()).lines()
    said = lines.index("You: Hello")
    assert lines[said:said + 6] == ["You: Hello", "", "  ✿ TaoYan    (^ω^)   I heard 1 words.", " " * 22 + "Hmph. Is that all?", "", "You:"]
    assert "Thinking" not in "\n".join(lines) and "three four five" in "\n".join(lines[said + 6:])


def test_ctrl_c_while_it_thinks(program):
    terminal = program("chat")
    terminal.until("You: ")
    terminal.type("scan\n")
    terminal.until("Thinking")
    terminal.ctrl_c()
    terminal.until("Stopped.")
    terminal.until("You: ", 2)
    assert terminal.shown.rpartition("\x1b[?25")[2][0] == "h" and "Traceback" not in terminal.shown
    terminal.type("/quit\n")
    assert terminal.ended() == 0 and terminal.echoes()       # what the owner types next in the shell can be seen


def test_a_job_in_the_background_of_a_shell(tmp_path):
    """Moving lines would tear apart what the owner does in front, and the system stops a job that changes the terminal."""
    code = ("from taoyan.cli.look import choose; from taoyan.cli.keyboard import unseen; look = choose(False)\n"
            "with unseen(): print('look:', type(look).__name__)")
    (tmp_path / "job.py").write_text(code)
    shell = Terminal("import os, pty; pty.spawn(['/bin/sh', '-i'])", tmp_path, PYTHONPATH=os.pathsep.join(sys.path))
    try:
        shell.until("$ ")
        for where, name in (("", "Lab"), (" &", "Look")):
            shell.type(f"{sys.executable} {tmp_path / 'job.py'}{where}\n")
            shell.until(f"look: {name}\n")
        shell.type("sleep 0.5; jobs; echo 'the' end\n")
        shell.until("the end\n")
        assert "topped" not in shell.shown
    finally:
        shell.close()


def test_ctrl_z_and_the_background(tmp_path):
    """While it is stopped or in the background, the terminal belongs to the shell."""
    code = ("import pathlib, time; from taoyan.cli.look import choose\n"
            "with choose(False).scan() as watcher:\n"
            "    watcher.started('10.9.8.20')\n"
            "    while not pathlib.Path('done').exists(): time.sleep(0.05); watcher.progress(1, 2, 0)\n"
            "print('the', 'end')")
    (tmp_path / "job.py").write_text(code)
    shell = Terminal(f"import os, pty; os.chdir({str(tmp_path)!r}); pty.spawn(['/bin/sh', '-i'])", tmp_path,
                     PYTHONPATH=os.pathsep.join(sys.path))

    def cursor():
        return shell.shown.rpartition("\x1b[?25")[2][0] == "h"

    def works(word):
        """What is typed can be seen, and nothing tears it apart."""
        before = len(shell.shown)
        shell.type(f"echo {word}'!'\n")
        shell.until(f"{word}!\n")
        shell.wait(0.5)
        assert f"echo {word}'!'\n" in shell.shown[before:] and "\x1b[1A" not in shell.shown[before:] and cursor()
    try:
        shell.until("$ ")
        shell.type(f"{sys.executable} job.py\n")
        shell.until("Looking at every port", 2)
        assert not cursor()
        shell.type("\x1a")
        shell.until("Stopped")
        works("stopped")
        shell.type("bg\n")
        works("behind")
        before = shell.shown.count("Looking at every port")
        shell.type("fg\n")
        shell.until("Looking at every port", before + 2)
        assert not cursor()
        shell.type("\x1a")                  # and once more
        shell.until("Stopped", 2)
        shell.type("bg\n")
        works("again")
        (tmp_path / "done").touch()         # it ends in the background
        shell.until("the end\n")
        works("over")
    finally:
        shell.close()


@pytest.mark.parametrize("args, setting", [(("chat", "--plain"), {}), (("chat",), {"TERM": "dumb"}), (("chat",), {"columns": 59})])
def test_plain_lines_at_a_terminal(program, args, setting):
    terminal = program(*args, **setting)
    terminal.until("Messages and results go to Groq. /help shows what you can ask, /quit ends the chat.\n")
    terminal.until("You: ")
    terminal.type("Hello\n")
    terminal.until("TaoYan: I heard 1 words.\n")
    terminal.until("You: ", 2)
    terminal.type("/quit\n")
    assert terminal.ended() == 0 and terminal.shown.endswith("TaoYan: I heard 1 words.\n\nYou: /quit\n")
    assert "\x1b[?25" not in terminal.shown and "\x1b[38" not in terminal.shown and "Dandelion" not in terminal.shown
