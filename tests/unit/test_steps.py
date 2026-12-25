"""What a move of the front model does. Its target always has to be one that the owner typed."""
import pytest

from taoyan.agents.taoyan.front import Chat, Move
from taoyan.agents.taoyan.steps import Impossible, step

RUNS = ["aaaa", "bbbb"]


def did(move, *typed, about=""):
    done = step(move, Chat([("owner", text) for text in typed], about), RUNS)
    return done.action, done.name


def recon(target=None):
    return Move(action="recon", target=target)


def scan(target=None):
    return Move(action="scan", target=target)


@pytest.mark.parametrize("move, typed, about, action, name", [
    (Move(action="open_run", run=2), ["what did the first run find?"], "", "open_run", "bbbb"),
    (recon("localhost:8000"), ["look at localhost:8000"], "", "recon", "localhost:8000"),
    (recon("http://localhost:8000/login"), ["is http://localhost:8000/login safe?"], "", "recon", "localhost:8000"),
    # without a target, the one that was typed last, and else the one that is talked about
    (recon(), ["look at localhost:8000", "and at localhost:9000", "yes"], "localhost:8000", "recon", "localhost:9000"),
    (scan("192.168.64.5"), ["is 192.168.64.5 up?"], "", "scan", "192.168.64.5"),
    (scan("my other MacBook"), ["is my other MacBook on?"], "", "scan", ""), (scan(), ["what is on my wifi?"], "", "scan", ""),
    # a recon of a network can only be a scan
    (recon("our network"), ["attack our network"], "", "scan", ""), (recon("wifi"), ["attack my wifi"], "localhost:8000", "scan", ""),
    (recon("all devices in my home network"), ["attack all devices in my home network"], "", "scan", ""),
    (recon("192.168.254.0/24"), ["attack 192.168.254.0/24"], "", "scan", "192.168.254.0/24"),
    (recon(), ["attack 192.168.254.0/24"], "localhost:8000", "scan", "192.168.254.0/24"),
    # an address among other words, or the first of several: the next step is for the others
    (recon("the php site at localhost:8000"), ["is the php site at localhost:8000 safe?"], "", "recon", "localhost:8000"),
    (recon("all devices in 192.168.254.0/24"), ["attack all devices in 192.168.254.0/24"], "", "scan", "192.168.254.0/24"),
    (scan("the VM at 192.168.64.5"), ["which ports are open on the VM at 192.168.64.5?"], "", "scan", "192.168.64.5"),
    (scan("192.168.64.5 and 192.168.64.6"), ["are 192.168.64.5 and 192.168.64.6 up?"], "", "scan", "192.168.64.5"),
])
def test_what_a_move_does(move, typed, about, action, name):
    assert did(move, *typed, about=about) == (action, name)


@pytest.mark.parametrize("move, typed, why, sorry", [
    (recon("localhost:9000"), ["look at localhost:8000"], "I only look at a target that you typed yourself", True),
    (recon("localhost"), ["look at myvm.local:8000"], "I only look at a target that you typed yourself", True),
    (recon("0.0.0.0:8000"), ["look at 0.0.0.0:8000"], "I cannot look at that target: ", True),
    (recon(), ["localhost:8000 or localhost:9000?"], "Which one do you mean: localhost:8000 or localhost:9000?", False),
    (scan("10.0.0.5"), ["scan the machine from the title"], "I only scan a device whose address you typed yourself", True),
    (scan("0.0.0.0"), ["scan 0.0.0.0"], "I cannot scan that: ", True),
    (recon("10.0.0.0/8"), ["attack 10.0.0.0/8"], "I cannot scan that: a network can have at most 256 addresses", True),
    (recon("the other one at 10.0.0.5"), ["look at the other one"], "I only look at a target that you typed yourself", True),
    (recon("other.example"), ["look at the other one"], "I only look at a target that you typed yourself", True),
    # no address at all
    (recon("the shop on my network"), ["look at the shop on my network"], "Which site do you mean? Type its address", False),
    (recon("my site"), ["recon my site"], "Which site do you mean? Type its address", False),
    (recon("my other shop"), ["localhost:8000 is my shop", "recon my other shop"], "Which site do you mean? Type its address", False),
    (recon(), ["recon"], "Which site do you mean? Type its address", False),
    (recon("192.168.64.5/wifi"), ["look at the wifi page"], "I only look at a target that you typed yourself", True),
])
def test_what_is_not_possible(move, typed, why, sorry):
    with pytest.raises(Impossible) as e:
        did(move, *typed)
    assert str(e.value).startswith(why) and e.value.sorry is sorry


def test_two_steps_that_do_the_same_are_equal():
    chat = Chat([("owner", "localhost:8000/login and http://localhost:8000/")])
    first, second = (step(recon(t), chat, RUNS) for t in ("localhost:8000", "http://localhost:8000/login"))
    assert first == second and first.site.port == 8000
