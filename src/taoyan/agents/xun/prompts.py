"""What the model is shown: the owner's goal and short facts."""
from __future__ import annotations

from collections.abc import Sequence

from taoyan.agents.facts import DATA_RULE, cut, facts
from taoyan.tools.results import plain
from taoyan.tools.run import Run

PLAN_LIMIT = 4500           # characters, system and user text together
SUMMARY_LIMIT = 7500
GOAL_LIMIT = 300

_PLAN = ("You plan harmless recon of a website for its owner. Choose the one next step that would teach the owner "
         "most about what the site exposes. Prefer pages that look like logins, admin areas, APIs or forms. "
         "Choose only from the list of possible steps. Choose finish when the rest would add little. " + DATA_RULE)
_PLAN_GOAL = (" Prefer the steps that are most likely to show what the owner asked for. If that is a question about "
              "something certain, choose finish as soon as the results answer it. If it is a recon in general, go on as "
              "long as a step can show something new.")
_SUMMARY = ("You summarize recon of a website for its owner, a developer. Write at most 10 short points in plain "
            "language, most important first: what is exposed, what protection is missing and what looks fine. Every "
            "point names the numbers of the results that support it. State only what the results show. Do not "
            "guess at vulnerabilities, and do not call something a risk without saying why. " + DATA_RULE)
_SUMMARY_GOAL = (" The first point answers what the owner asked, and begins with the answer itself, or says that the "
                 "results do not show it. This recon only looks at pages and tests nothing, so never say that something is "
                 "or is not vulnerable. A form with a hidden field such as csrfmiddlewaretoken carries a CSRF token; "
                 "whether the site checks it was not tested.")
_CORRECTION = "Your last choice was not on the list. Choose exactly one step from the list below.\n"


def plan_prompt(run: Run, options: Sequence[str], corrected: bool = False,
                goal: str | None = None) -> tuple[str, str]:
    after = ("\n" + (_CORRECTION if corrected else "") + "Possible steps:\n" + "\n".join(f"- {o}" for o in options))
    system = _PLAN + (_PLAN_GOAL if goal else "")
    return system, _with_facts(run, goal, after, PLAN_LIMIT - len(system))


def summary_prompt(run: Run, goal: str | None = None) -> tuple[str, str]:
    system = _SUMMARY + (_SUMMARY_GOAL if goal else "")
    return system, _with_facts(run, goal, "\nWrite the summary.", SUMMARY_LIMIT - len(system))


def _with_facts(run: Run, goal: str | None, after: str, limit: int) -> str:
    where = " (an app on a machine of the owner's own, not on the internet)" if run.site.local else ""
    asked = f"The owner asked: {cut(plain(' '.join(goal.split())), GOAL_LIMIT)}\n" if goal else ""
    before, end = f"Website: {run.site}{where}\n{asked}<data>\n", "</data>"
    return before + facts(run.results, limit - len(before) - len(end) - len(after)) + end + after
