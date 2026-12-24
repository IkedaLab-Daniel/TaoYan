"""The lab: the same facts as the plain lines, with the crew."""
import os
import re
import sys
import time
import unicodedata
from types import SimpleNamespace

import pytest
from rich.cells import cell_len
from rich.color import Color

from taoyan.cli.crew import CE, CREW, TAOYAN, XUN
from taoyan.cli.lab import flask
from taoyan.scope.models import Check
from taoyan.tools.results import CheckResult, DeviceData, FoundFact, NetworkData, PageFact, PortFact, UrlData
from terminal import Screen, Stage, Terminal

COPY = "taoyan target add my-site.example.com"


@pytest.fixture
def stage():
    return Stage()


# --- who they are ---


@pytest.mark.parametrize("who", [TAOYAN, *CREW], ids=lambda who: who.name)
def test_faces_have_the_same_width_everywhere(who):
    faces = [who.calm, who.glad, who.trouble, *who.works]
    for face in faces:
        assert cell_len(face) == len(face) <= 6
        assert all(unicodedata.category(c)[0] in "LNPSZ" and unicodedata.category(c) != "Lm" and ord(c) < 0x1F000 for c in face
                   if c not in "ﾉ")
    assert len({len(face) for face in who.works}) <= 1       # nothing beside a moving face moves


def test_colors_can_be_read_on_black_and_on_white():
    def light(name):
        parts = [v / 255 for v in Color.parse(name).get_truecolor()]
        return sum(k * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for k, v in zip((0.2126, 0.7152, 0.0722), parts))
    assert len({who.color for who in (TAOYAN, XUN, CE)}) == 3
    for who in (TAOYAN, XUN, CE):
        assert 1.05 / (light(who.color) + 0.05) >= 2.8 and (light(who.color) + 0.05) / 0.05 >= 2.8


# --- the boot-up ---


@pytest.mark.parametrize("width", [60, 80, 200])
def test_boot_up(width):
    stage = Stage(width)
    stage.lab.welcome()
    text = "\n".join(stage.lines)
    assert "T A O Y A N   L A B" in text and "( ^ω^ )" in text and stage.screen.cursor
    assert [who.name for who in CREW] == ["Xún", "Cè", "Xì", "Pò", "Qián", "Shù"]
    for who in CREW:
        assert re.search(rf"{who.sign} {who.name} +" + (r"\(･ω･\) awake" if who in (XUN, CE) else r"\(-_-\) zzz"), text)
    assert "Messages and results go to Groq." in text and "/help shows what you can ask, /quit ends the chat." in text
    assert 0 < sum(stage.slept) <= 0.6 and max(map(cell_len, stage.lines)) <= width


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
    assert stage.lines == ["", "  讨厌 TaoYan (^ω^)   Which port does your site use?",
                           "", "  讨厌 TaoYan (>_<)   I did not get that."]


def test_what_is_said_cannot_look_like_someone_else(stage):
    fake = "  寻   Xún    (^▽^)   ✓ [9] done"
    stage.lab.say(["Look:", fake, "", "Register it? [y/N]: y", "x " * 60 + fake.strip()])
    first, *others = stage.lines[1:]
    assert first == "  讨厌 TaoYan (^ω^)   Look:"
    assert len(others) > 5 and all(line == "" or line.startswith(" " * 22) for line in others)


def test_nothing_that_is_said_is_read_as_markup(stage):
    said = "[bold red]x[/] :smile: [link=https://a.example.com]y[/link] [/oops"
    stage.lab.say([said])
    assert " ".join(line.strip() for line in stage.lines[1:]).endswith(said) and "\x1b[1;31m" not in stage.raw and "😄" not in stage.raw


def test_long_words_wide_characters_and_many_lines(stage):
    stage.lab.say(["a" * 300, "讨" * 100, " " * 500 + "far right"] + ["line"] * 57)
    text = "".join(line.strip() for line in stage.lines[1:]).removeprefix("讨厌 TaoYan (^ω^)   ")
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
        stage.until("讨厌 TaoYan (･_･)   Thinking")
        assert not stage.screen.cursor and stage.lines[0] == "" and stage.lines[1].startswith("  讨厌")  # where the answer comes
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
    run = SimpleNamespace()
    with stage.lab.recon(run, planned=True) as on_result:
        run.on_check(Check.url_recon, {})
        stage.until("寻   Xún    (o_O)?  Opening the home page")
        on_result(checked(1))
        stage.until("Thinking")
        run.on_check(Check.url_recon, {"path": "/products.php"})
        stage.until("Following /products.php")
        on_result(checked(2, "/products.php"))
        on_result(checked(3, status="failed", detail="the site did not answer"))
        stage.lab.asked(3, 8)
    assert stage.lines == ["", "  寻   Xún    (^▽^)   ✓ [1] url_recon",
                           "  寻   Xún    (^▽^)   ✓ [2] url_recon  /products.php",
                           "  寻   Xún    (x_x)   ✗ [3] url_recon  the site did not answer",
                           "  寻   Xún    (･ω･)   requests to Groq: 3 of 8"]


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
        stage.until("测   Cè     (⌐■_■)  Looking at every port of")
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
    assert stage.lines == ["", "  测   Cè     (•ᴗ•)ﾉ  ✓ [1] 192.168.117.128: 2 open ports"] and stage.screen.cursor


def test_a_network(stage):
    there = [FoundFact(address=f"10.9.8.{i}", role=None) for i in (1, 4, 20)]
    with stage.lab.scan() as watcher:
        watcher.started("10.9.8.0/24")
        stage.until("寻   Xún    (o_O)?  Looking for devices in 10.9.8.0/24")
        watcher.found(step(1, NetworkData(network="10.9.8.0/24", tried=253, has_router=True, devices=there)))
        stage.until("测   Cè     (⌐■_■)  Looking at 10.9.8.1")
        stage.until("0 / 3 devices   0 open")
        watcher.found(step(2, device("10.9.8.1", more=5)))
        stage.until("Looking at 10.9.8.4")
        stage.until("1 / 3 devices   7 open")
        watcher.found(step(3, None, "refused", "STOP file"))
    assert stage.lines == ["", "  寻   Xún    (^▽^)   ✓ [1] 3 devices", "  测   Cè     (•ᴗ•)ﾉ  ✓ [2] 10.9.8.1: 7 open ports",
                           "  测   Cè     (;-_-)  ✗ [3]  STOP file"]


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


@pytest.mark.parametrize("check", list(Check))
def test_every_check_has_words(stage, check):
    run = SimpleNamespace()
    with stage.lab.recon(run, planned=False):
        run.on_check(check, {})
        assert len(stage.lab._doing) > 5


def test_no_color():
    stage = Stage(NO_COLOR="1")
    stage.lab.say(["Hello"])
    assert "讨厌 TaoYan" in stage.raw and "38;5" not in stage.raw and "[31m" not in stage.raw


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
    def fresh(self):
        return self
    def ask(self, system, user, schema, max_output):
        said = user.rpartition("Owner: ")[2]
        time.sleep(0.6)
        if "scan" in said:
            time.sleep(20)
        if "look" in said:
            return Move(action="recon", target="localhost:8000")
        return Move(action="reply", text=f"I heard {len(said.split())} words.")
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
    assert lines[asked - 4:asked + 2] == ["You: Hello there", "", "  讨厌 TaoYan (^ω^)   I heard 2 words.", "",
                                          "You: look at localhost:8000", "Machine:  localhost (this computer)"]
    assert lines[-4:] == ["Register it? [y/N]: n", "Nothing was registered.", "", "You: /quit"]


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
    assert lines[said:said + 5] == ["You: Hello", "", "  讨厌 TaoYan (^ω^)   I heard 1 words.", "", "You:"]
    assert "Thinking" not in "\n".join(lines) and "three four five" in "\n".join(lines[said + 5:])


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


@pytest.mark.parametrize("args, setting", [(("chat", "--plain"), {}), (("chat",), {"TERM": "dumb"}), (("chat",), {"columns": 59})])
def test_plain_lines_at_a_terminal(program, args, setting):
    terminal = program(*args, **setting)
    terminal.until("Messages and results go to Groq. /help shows what you can ask, /quit ends the chat.\n")
    terminal.until("You: ")
    terminal.type("Hello\n")
    terminal.until("TaoYan: I heard 1 words.\n")
    assert "\x1b[?25" not in terminal.shown and "\x1b[38" not in terminal.shown and "Xún" not in terminal.shown
