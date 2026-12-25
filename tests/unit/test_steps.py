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
])
def test_what_is_not_possible(move, typed, why, sorry):
    with pytest.raises(Impossible) as e:
        did(move, *typed)
    assert str(e.value).startswith(why) and e.value.sorry is sorry


def test_two_steps_that_do_the_same_are_equal():
    chat = Chat([("owner", "localhost:8000/login and http://localhost:8000/")])
    first, second = (step(recon(t), chat, RUNS) for t in ("localhost:8000", "http://localhost:8000/login"))
    assert first == second and first.site.port == 8000
