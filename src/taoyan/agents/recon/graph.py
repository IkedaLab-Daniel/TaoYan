"""The recon agent.

    baseline -> plan -> act -> plan -> ... -> summarize
                  \\-> fixed -> summarize

The model only ever picks from a list made here. What it picks still goes through `Core.run_check`, so
the scope check and the limits hold whatever the model says.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from taoyan.agents.fixed import ends_run, run_fixed, unvisited, visited
from taoyan.agents.recon.prompts import fits, plan_prompt, summary_prompt
from taoyan.agents.recon.state import NextStep, ReconOutcome, ReconState
from taoyan.llm.provider import InvalidAnswer, ModelUnavailable
from taoyan.scope.models import Check
from taoyan.tools.results import CheckResult, Summary
from taoyan.tools.run import Core, Run

MAX_PATHS_OFFERED = 10
PLAN_OUTPUT, SUMMARY_OUTPUT = 500, 1000
_MAX_STEPS = 60             # far above what the model's call limit allows
_ONCE = (Check.osint_recon, Check.subdomain_enum)


class Planner(Protocol):
    calls_left: int

    def ask[T: BaseModel](self, system: str, user: str, schema: type[T], max_output: int) -> T: ...


def offered(run: Run) -> list[NextStep]:
    """Every step that makes sense and is within the limits now, without `finish`. Can be empty."""
    if not run.budget.has_check():
        return []
    paths = unvisited(run)[:MAX_PATHS_OFFERED] if run.budget.has_request() else []
    done = {r.check for r in run.results}
    return ([NextStep(action="page", path=p) for p in paths]
            + [NextStep(action=check.value) for check in _ONCE if check not in done and run.applies(check)])


def _label(step: NextStep) -> str:
    return f"{step.action} {step.path}" if step.action == "page" else step.action


def run_recon(core: Core, run: Run, model: Planner, on_result: Callable[[CheckResult], None],
              goal: str | None = None, pages: Sequence[str] = (), limits: Sequence[str] = (), only: bool = False) -> ReconOutcome:
    """Do the recon, for the owner's `goal` if there is one. `pages` are those that the owner asked for: they are opened
    first, without asking the model, and with `only` no others. `limits` say in the owner's words what they do not want.
    Nobody but the model can heed those, so without it linked pages stay closed. The caller finishes the run with what
    this returns."""
    waiting, notes = list(pages), []

    def do(check: Check, params: dict | None = None) -> ReconState:
        result = core.run_check(run, check, params)
        on_result(result)
        return {"stopped": result.detail} if ends_run(result) else {}

    def baseline(state: ReconState) -> ReconState:
        return run.applies(Check.dns_lookup) and do(Check.dns_lookup) or do(Check.url_recon)

    def asked_for() -> NextStep | None:
        """The next page that the owner asked for and that can be opened."""
        while waiting:
            path = waiting.pop(0)
            if path in visited(run):
                continue
            why = core.allow_page(run, path)
            if why is None and run.budget.has_check() and run.budget.has_request():
                return NextStep(action="page", path=path)
            notes.append(f"{path} was not opened: {why or 'a limit was reached'}")
        return None

    def plan(state: ReconState) -> ReconState:
        if (step := asked_for()) is not None:
            return {"step": step}
        steps = {} if only else {_label(s): s for s in offered(run)}
        finish = NextStep(action="finish")
        if not steps or model.calls_left <= 1:      # the last call is kept for the summary
            return {"step": finish}
        if not fits(limits):
            return {"fallback": "what you do not want is too long for the model"}
        try:
            choice = model.ask(*plan_prompt(run, [*steps, "finish"], state.get("corrected", False), goal, limits),
                               NextStep, PLAN_OUTPUT)
        except ModelUnavailable as e:
            return {"fallback": str(e), "model_down": True}
        except InvalidAnswer:
            choice = None
        if choice is not None and choice.action == "finish":
            return {"step": finish}
        if choice is not None and _label(choice) in steps:
            return {"step": steps[_label(choice)]}
        if state.get("corrected"):
            return {"fallback": "the model twice chose a step that was not on the list"}
        return {"step": None, "corrected": True}

    def act(state: ReconState) -> ReconState:
        step = state["step"]
        return do(Check.url_recon, {"path": step.path}) if step.action == "page" else do(Check(step.action))

    def fixed(state: ReconState) -> ReconState:
        return {} if run_fixed(core, run, on_result, pages=not limits) else {"stopped": run.results[-1].detail}

    def summary() -> Summary:
        """Now and then one cannot be read. The next one, for the same words, mostly can."""
        try:
            return model.ask(*summary_prompt(run, goal), Summary, SUMMARY_OUTPUT)
        except InvalidAnswer:
            if model.calls_left <= 0:
                raise
        return model.ask(*summary_prompt(run, goal), Summary, SUMMARY_OUTPUT)

    def summarize(state: ReconState) -> ReconState:
        end: ReconState = {"limit": run.budget.reached()}
        if not state.get("model_down"):
            try:
                end["summary"] = summary()
            except (ModelUnavailable, InvalidAnswer) as e:
                end["summary_problem"] = str(e)
        return end

    def after_plan(state: ReconState) -> str:
        if state.get("fallback"):
            return "fixed"
        if state["step"] is None:
            return "plan"
        return "summarize" if state["step"].action == "finish" else "act"

    def unless_stopped(following: str) -> Callable[[ReconState], str]:
        return lambda state: END if state.get("stopped") else following

    graph = StateGraph(ReconState)
    for node in (baseline, plan, act, fixed, summarize):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "baseline")
    graph.add_conditional_edges("baseline", unless_stopped("plan"), ["plan", END])
    graph.add_conditional_edges("plan", after_plan, ["plan", "act", "fixed", "summarize"])
    graph.add_conditional_edges("act", unless_stopped("plan"), ["plan", END])
    graph.add_conditional_edges("fixed", unless_stopped("summarize"), ["summarize", END])
    graph.add_edge("summarize", END)
    end = graph.compile().invoke({}, {"recursion_limit": _MAX_STEPS})

    if only and unvisited(run):
        notes.append("no other pages were opened, as you asked")
    if end.get("stopped"):
        notes.append(f"stopped early: {end['stopped']}")
    if end.get("limit"):
        notes.append(f"reached {end['limit']}")
    if end.get("fallback"):
        notes.append(f"ran in the fixed order: {end['fallback']}")
        if limits and unvisited(run):
            notes.append("linked pages stayed closed, because only a model can tell which ones you mean")
    if end.get("summary_problem"):
        notes.append(f"no AI summary: {end['summary_problem']}")
    return ReconOutcome(end.get("summary"), "; ".join(notes) or None, not end.get("stopped"))
