"""The measurement of the chat's decisions, with a made-up model. With the real one, the owner starts it."""
from pathlib import Path

import pytest
from evals import chat as measure
from typer.testing import CliRunner

from taoyan.agents.taoyan.front import InCharacter, Move, front_prompt
from taoyan.agents.taoyan.orders import order
from taoyan.cli.crew import CHARACTER, TAOYAN
from taoyan.llm.provider import ModelUnavailable

CORRECTED = "Your last answer was incomplete or not in the right form. Answer again.\n"
ALL = len(measure.CASES)
ASKED = [c for c in measure.CASES if c.hint or order(c.message) is None]        # those that no rule decides


def move_for(case, right=None):
    """A move that is right for this case."""
    action, _, name = (right or case.right[0]).partition(" ")
    if action == "reply":
        return Move(action="reply", text=case.says[0] if case.says else "Hello!")
    if action == "question":
        return Move(action="recon", target="my site")
    return Move(action=action, run=int(name)) if action == "open_run" else Move(action=action, target=name or None)


class Made:
    """Answers each message with what `answer` makes of its case."""

    def __init__(self, answer=move_for):
        self.answer, self.asked, self.efforts, self.calls_left, self.forms = answer, [], set(), 8, set()

    def fresh(self, effort):
        self.efforts.add(effort)
        self.calls_left = 8
        return self

    def ask(self, system, user, schema, max_output, strict):
        """As the chat asks: in the lab with a greeting before everything, and with the character."""
        self.forms.add(schema)
        character = "" if schema is Move else CHARACTER
        case = next(c for i, c in enumerate(measure.CASES) if (system, user.removesuffix(CORRECTED)) == front_prompt(
            c.chat("" if schema is Move else TAOYAN.begins.lines[i % len(TAOYAN.begins.lines)]), c.runs, hint=c.hint, character=character))
        self.calls_left -= 1
        self.asked.append(case)
        answer = self.answer(case)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setenv("TAOYAN_ROOT", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "made-up-for-this-test")
    monkeypatch.setenv("TAOYAN_LLM_MODEL", "some/model")

    def go(model, *options):
        monkeypatch.setattr(measure, "Model", lambda settings, sleep: model)
        r = CliRunner().invoke(measure.app, options)
        assert r.exception is None or isinstance(r.exception, SystemExit), r.output
        assert "made-up-for-this-test" not in r.output and list(tmp_path.iterdir()) == []      # it opens nothing of TaoYan
        return r
    return go


def test_a_model_that_is_always_right(run):
    model = Made()
    r = run(model)
    assert r.exit_code == 0 and "✗" not in r.output and f"{ALL} of {ALL} right, {len(ASKED)} requests to Groq" in r.output, r.output
    assert model.asked == ASKED and 0 < len(ASKED) < ALL and model.efforts == {"medium"} and model.forms == {InCharacter}
    assert "some/model" in r.output and "effort medium" in r.output and "in character" in r.output


def test_plain_asks_as_the_plain_chat_does(run):
    model = Made()
    r = run(model, "--plain")
    assert f"{ALL} of {ALL} right" in r.output and model.asked == ASKED and model.forms == {Move}
    assert "in character" not in r.output and "remark" not in r.output


def test_remarks_are_shown_but_not_judged(run):
    remarks = {"hello": "You are loud.", "recon my site": "Port 22? Really?", "what is on the home page": " "}

    def answer(case):
        move = move_for(case)
        return InCharacter(**move.model_dump(), remark=remarks.get(case.message))
    r = run(Made(answer))
    lines = r.output.splitlines()
    assert f"{ALL} of {ALL} right" in r.output and r.output.count("remark") == 3
    for i, line in enumerate(lines):
        if line.endswith("  hello"):
            assert lines[i + 1] == "     remark: You are loud."
        if line.endswith("  recon my site"):
            assert lines[i + 1] == "     remark that is not shown: Port 22? Really?"


def test_a_remark_that_repeats_the_greeting_is_not_shown(run):
    """The chat would not show it either."""
    def answer(case):
        greeting = TAOYAN.begins.lines[measure.CASES.index(case) % len(TAOYAN.begins.lines)]
        return InCharacter(**move_for(case).model_dump(), remark=greeting)
    r = run(Made(answer))
    assert r.output.count("remark that is not shown: ") == len(ASKED) and "     remark: " not in r.output


def test_without_rules_the_model_decides_everything(run):
    model = Made()
    r = run(model, "--no-rules", "--effort", "high")
    assert f"{ALL} of {ALL} right, {ALL} requests" in r.output and model.asked == list(measure.CASES) and model.efforts == {"high"}
    assert "without rules" in r.output and " rule " not in r.output


@pytest.mark.parametrize("case, right", [(c, r) for c in measure.CASES for r in c.right], ids=lambda x: x if isinstance(x, str) else "")
def test_whatever_counts_as_right_is_possible(case, right):
    assert measure.wrong(case, move_for(case, right)) is None


def test_what_was_wrong_is_shown(run):
    r = run(Made(lambda case: Move(action="reply", text="Shall\x1b[2J I?", wants="to know it", missing="the page")))
    assert r.exit_code == 0 and f"{ALL} of {ALL}" not in r.output and "\x1b" not in r.output
    lines = r.output.splitlines()
    i = next(i for i, line in enumerate(lines) if "✗" in line and "visit /login" in line)
    assert "reply" in lines[i] and "right: recon localhost:8000" in lines[i + 1]
    assert "to know it" in lines[i + 2] and "the page" in lines[i + 2] and "Shall" in lines[i + 3]
    assert any("right: reply with one of: token" in line for line in lines)


@pytest.mark.parametrize("move, shown", [
    (None, "no usable answer"), (Move(action="recon", target="10.0.0.9"), "nothing: I only look at a target that you typed"),
])
def test_other_wrong_decisions(run, move, shown):
    r = run(Made(lambda case: move or Move(action="reply")))
    assert shown in r.output and r.exit_code == 0


def test_messages_that_only_look_like_an_order_are_measured_too():
    """The rules leave these to the model, so its answer matters most here."""
    alike = [c for c in ASKED if c.message.startswith(("recon localhost:8000", "scan my network"))]
    assert {c.right[0] for c in alike} == {"reply", "recon localhost:8000"} and len(alike) >= 3
    assert any("no scan" in c.message and c.right == ("recon localhost:8000",) for c in ASKED)


def test_a_greeting_is_measured_with_no_and_with_one_earlier_run():
    """There a real model gave a reply without a text, and opened the run. With three it was right."""
    assert [(len(c.runs), c.right) for c in ASKED if c.message == "hello"] == [(0, ("reply",)), (1, ("reply",))]


def test_a_step_that_nobody_asked_for_is_measured_too():
    """The model is told to choose a step instead of offering it. That must not make it start one for everything."""
    named = [c for c in ASKED if "localhost:8000" in c.message and "recon localhost:8000" not in c.right]
    assert len(named) >= 2


def test_a_question_of_the_program_is_told_from_a_step_that_failed():
    case = next(c for c in measure.CASES if c.message == "recon my site")
    assert measure.did(case, Move(action="recon", target="my site")) == "question" and measure.wrong(case, move_for(case, "question")) is None
    assert measure.did(case, Move(action="recon", target="localhost:1")).startswith("nothing: I only look at a target")


def test_the_number_of_messages_is_said_right():
    assert f"{ALL} messages" in measure.__doc__ and f"{ALL} messages" in (Path(__file__).parents[2] / "README.md").read_text()


def test_words_are_found_however_they_are_written():
    case = next(c for c in measure.CASES if "can't" in c.says)
    assert measure.wrong(case, Move(action="reply", text="I can’t do that.")) is None
    assert measure.wrong(case, Move(action="reply", text="Done.")) == f"reply with one of: {', '.join(case.says)}"


@pytest.mark.parametrize("problem, said", [(ModelUnavailable("Groq's limit is used up"), "Groq's limit is used up"),
                                           (KeyboardInterrupt(), "stopped")])
def test_the_score_so_far_when_it_ends_early(run, problem, said):
    def answer(case):
        if case is ASKED[3]:
            raise problem
        return move_for(case)
    r = run(Made(answer))
    done = measure.CASES.index(ASKED[3])
    assert r.exit_code == 1 and said in r.output and f"{done} of {done} right" in r.output


def test_no_key(run, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY")
    r = run(Made())
    assert r.exit_code != 0 and "GROQ_API_KEY" in r.output
