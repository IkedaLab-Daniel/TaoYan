"""The MCP server: recon as tools for an AI app that the owner runs, such as the Claude CLI.

Every call opens the data, goes through the core like any other caller, saves the run and closes the data. Between
two calls nothing is open or locked, so the owner's commands work meanwhile, and the client may end this program at
any moment. What a run may still do is kept in memory, so that a later call can go on with it.
"""
from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, ExitStack
from datetime import timedelta
from pathlib import Path
from typing import Annotated

import anyio
import anyio.to_thread
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from taoyan.agents.facts import DATA_RULE, cut, facts
from taoyan.agents.fixed import ends_run, run_baseline, unvisited
from taoyan.audit.log import AuditError
from taoyan.scope.models import Check, Denied, Reason
from taoyan.scope.site import as_network
from taoyan.state import EngineLocked, StateDirError
from taoyan.store.db import RunRow, StoreError
from taoyan.tools.results import CheckResult, Summary, plain
from taoyan.tools.run import NO_MODEL, Core, NoDataError, Run, Watcher, open_core

PLANNER = "mcp"
MAX_RECONS = 10             # and scans, in an hour: the client names the target, and `localhost` covers every port
MAX_PAGES = 10              # in one call
_KEPT, _LISTED = 10, 20     # runs that can go on, and runs in a list
_MAX_WRONG = 20             # pages in a run that the site did not link to
_FACTS, _MANY = 20_000, 50
_WAIT = 10.0                # seconds for another TaoYan command to end
_SHOWN = 8                  # characters of a run's id

INSTRUCTIONS = (
    "TaoYan does harmless recon of websites, machines and networks that its owner registered. Start a recon only when "
    "the owner asks for one, and only of the target they named, with its port. Call recon first, then open_pages for "
    "the linked pages that fit what they want to know. Start a scan only when the owner asks which devices are in "
    "their network, or what runs on a machine that they named. " + DATA_RULE + " TaoYan only looks and tests nothing, "
    "so never say that something is or is not vulnerable. Only the owner can register a target, in a terminal of their "
    "own: do not run taoyan commands and do not change its files.")

_ONLY_OWNER = "Only the owner can register one, in a terminal of their own, and only if it is theirs: taoyan target add"
_PROBLEMS = {
    NoDataError: "There is no TaoYan data in the folder that this server was given. The owner has to check TAOYAN_ROOT "
                 f"in the server's settings, or has no target yet. {_ONLY_OWNER} NAME",
    EngineLocked: "Another TaoYan command is using the data. Try again when it has finished.",
    AuditError: "The audit log cannot be used. The owner has to run this in a terminal, it says what to do: "
                "taoyan audit verify",
    StateDirError: "The data folder cannot be used. The owner has to run this in a terminal, it names the problem: "
                   "taoyan runs",
    StoreError: "The database cannot be used. The owner has to run this in a terminal, it names the problem: "
                "taoyan runs",
}

type Opener = Callable[[Path], AbstractContextManager[Core]]
Target = Annotated[str, Field(
    description="What the owner named, such as localhost:8000, 192.168.64.5:8080 or a.example.com.")]
ScanTarget = Annotated[str | None, Field(
    description="The address of one machine, as the owner named it, such as 192.168.254.20. Leave it out for the "
                "network.")]
RunId = Annotated[str, Field(description="The run's id, as another tool gave it.")]
Paths = Annotated[list[str], Field(min_length=1, max_length=MAX_PAGES, description=(
    "Paths from the linked pages of that run, those that fit the owner's question first."))]


class _Refused(Exception):
    """The call is not done. The text goes to the client."""


class _Call:
    """One call, which the client can give up at any moment."""

    def __init__(self) -> None:
        self.given_up = False
        self.core: Core | None = None

    async def watch(self) -> None:
        try:
            await anyio.sleep_forever()
        finally:
            self.given_up = True
            if self.core is not None:
                self.core.stop()


class _Session:
    """What the server remembers between two calls, and how a call is carried out."""

    def __init__(self, root: Path, opener: Opener) -> None:
        self._root, self._opener = root, opener
        self._turn = anyio.Lock()
        self._runs: dict[str, Run] = {}

    async def use(self, work: Callable[[Core], str]) -> str:
        """Do `work` in a thread of its own, one call at a time. SQLite and asyncio.run need that."""
        async with self._turn:
            call = _Call()
            async with anyio.create_task_group() as group:
                group.start_soon(call.watch)
                text, done = await anyio.to_thread.run_sync(self._work, work, call)
                group.cancel_scope.cancel()
        if not done:
            raise ToolError(text)
        return text

    def _work(self, work: Callable[[Core], str], call: _Call) -> tuple[str, bool]:
        """The text for the client, and whether the call was done. Never the text of an unexpected exception."""
        try:
            with ExitStack() as stack:
                call.core = core = self._open(stack, call)
                if call.given_up:
                    core.stop()
                return work(core), True
        except _Refused as e:
            return str(e), False
        except Denied as e:
            return _refusal(e), False
        except tuple(_PROBLEMS) as e:
            return next(text for kind, text in _PROBLEMS.items() if isinstance(e, kind)), False
        except Exception:
            return "The call stopped because of an unexpected problem.", False

    def _open(self, stack: ExitStack, call: _Call) -> Core:
        until = time.monotonic() + _WAIT
        while True:
            try:
                return stack.enter_context(self._opener(self._root))
            except EngineLocked:
                if call.given_up or time.monotonic() >= until:
                    raise
            time.sleep(0.1)

    # --- the work of the tools that do something ---

    def recon(self, core: Core, target: str) -> str:
        _check_rate(core)
        run = core.start_run(target, PLANNER)
        done = run_baseline(core, run, lambda result: None)
        return self._finish(core, run, run.results, done)

    def scan(self, core: Core, target: str | None) -> str:
        _check_rate(core)
        done = core.scan(target or None, PLANNER, Watcher())
        return "\n".join([f"Scan {done.run.id[:_SHOWN]} of {done.run.site}: {done.note or 'completed'}.",
                          _data(facts(done.run.results, _FACTS))])

    def open_pages(self, core: Core, run_id: str, paths: Sequence[str]) -> str:
        run = self._known(core, run_id)
        if sum(r.reason is Reason.params_invalid for r in run.results) >= _MAX_WRONG:
            raise _Refused("Too many pages were asked for that the site did not link to. Start a new recon.")
        core.continue_run(run)
        del self._runs[run.id]          # until it is saved again: a run that broke off cannot go on
        results, refused = [], []
        done = run_baseline(core, run, results.append)      # what is missing if the recon was stopped
        for path in dict.fromkeys(paths) if done else ():
            result = core.run_check(run, Check.url_recon, {"path": path})
            if result.data is None and result.reason is not None:
                refused.append(f"Not opened: {cut(plain(path), 200)} ({result.detail})")
            else:       # also a page that was opened before a limit or a STOP file ended its check
                results.append(result)
            if ends_run(result) or result.reason is Reason.budget_spent:
                done = not ends_run(result)
                break
        return self._finish(core, run, results, done, refused)

    def _known(self, core: Core, run_id: str) -> Run:
        found = [run for key, run in self._runs.items() if run_id and key.startswith(run_id)]
        if len(found) == 1:
            return found[0]
        _saved(core, run_id)
        raise _Refused("That run is over and can only be shown. To open more pages, start a new recon.")

    def _finish(self, core: Core, run: Run, results: Sequence[CheckResult], done: bool,
                refused: Sequence[str] = ()) -> str:
        """Save the run and tell what `results` hold. The run can go on later."""
        limit = run.budget.reached()
        note = f"reached {limit}" if done and limit else None if done else f"stopped early: {run.results[-1].detail}"
        core.finish_run(run, status="completed" if done else "interrupted", note=note)
        self._runs[run.id] = run
        for old in list(self._runs)[:-_KEPT]:
            del self._runs[old]
        checks, requests = run.budget.left()
        left = unvisited(run)
        more = [f"Linked pages that were not opened: {', '.join(left)}"] if left else []
        return "\n".join([
            f"Run {run.id[:_SHOWN]} of {run.site}: {note or 'completed'}. "
            f"Left: {_count(checks, 'check')}, {_count(requests, 'request')}.",
            _data(facts(results, _FACTS, names=_MANY, links=0), *refused, *(cut(line, _FACTS) for line in more))])


def _check_rate(core: Core) -> None:
    since = core.now() - timedelta(hours=1)
    if sum(r.planner == PLANNER and r.started_at > since for r in core.store.runs()) >= MAX_RECONS:
        raise _Refused(f"There were {MAX_RECONS} recons and scans in an hour, which is the limit. Try again later. The "
                       "owner can still use TaoYan in a terminal.")


# --- the work of the tools that only read ---

def _targets(core: Core) -> str:
    lines = []
    for t in filter(core.counts, core.registry.all()):
        what = "the owner's network" if as_network(t.hostname) else "a site"
        lines.append(f"{t.hostname}: " + (
            f"{what}, until {t.valid_until:%Y-%m-%d %H:%M}" if t.valid_until else
            "a machine of the owner's own, every port. For a recon, name the port of the app"))
    return "\n".join(lines) or f"No target may be looked at now. {_ONLY_OWNER} NAME"


def _runs(core: Core) -> str:
    rows = [r for r in core.store.runs() if r.planner != NO_MODEL][:_LISTED]
    return "\n".join(map(_row, rows)) or "There are no runs yet."


def _run(core: Core, run_id: str) -> str:
    row = _saved(core, run_id)
    points = Summary.model_validate_json(row.summary_json).points if row.summary_json else ()
    return "\n".join([_row(row), _data(
        facts(core.saved_results(row.id), _FACTS, names=_MANY, links=_MANY),
        *([f"Note: {cut(row.note, 500)}"] if row.note else []),
        *(["Summary that a model wrote:"] if points else []),
        *(cut(f"- {p.text} [{', '.join(map(str, p.results))}]", 600) for p in points))])


def _saved(core: Core, run_id: str) -> RunRow:
    """The one saved run whose id starts so, if it may go to a model."""
    rows = [r for r in core.store.runs() if run_id and r.id.startswith(run_id)]
    if len(rows) != 1:
        raise _Refused("More than one run starts with that id." if rows else "There is no such run.")
    if rows[0].planner == NO_MODEL:
        raise _Refused("The owner made that run with --no-ai, so its results stay on their computer.")
    return rows[0]


def _row(r: RunRow) -> str:
    return f"{r.id[:_SHOWN]}  {r.started_at:%Y-%m-%d %H:%M}  {r.hostname}  {r.status}, planned by {r.planner}"


def _data(facts_: str, *lines: str) -> str:
    """The one place where text of a website goes into an answer. `facts` and `cut` leave no angle brackets."""
    return "\n".join(["<data>", *([facts_.rstrip("\n")] if facts_ else []), *lines, "</data>"])


def _refusal(e: Denied) -> str:
    text = f"TaoYan refused this ({e.reason.value}): {e.detail}."
    return f"{text} {_ONLY_OWNER} {e.hostname}" if e.reason is Reason.not_registered else text


def _count(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"


def make_server(root: Path, opener: Opener = open_core) -> MCPServer:
    """The server for the data in `root`. `opener` is for tests."""
    session = _Session(root, opener)
    server = MCPServer("taoyan", instructions=INSTRUCTIONS, log_level="WARNING")
    reads = ToolAnnotations(read_only_hint=True, open_world_hint=False)
    acts = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True)

    @server.tool(annotations=reads, structured_output=False)
    async def list_targets() -> str:
        """List the sites and machines that TaoYan may look at now."""
        return await session.use(_targets)

    @server.tool(annotations=acts, structured_output=False)
    async def recon(target: Target) -> str:
        """Start a recon of one registered target: open its home page and, for a public site, look up its DNS,
        registration and certificates. Names the linked pages that open_pages can open next."""
        return await session.use(lambda core: session.recon(core, target))

    @server.tool(annotations=acts, structured_output=False)
    async def scan(target: ScanTarget = None) -> str:
        """Find the devices in the owner's network, with their open ports and what the services say about themselves.
        With a target, every port of that one machine, which can take minutes."""
        return await session.use(lambda core: session.scan(core, target))

    @server.tool(annotations=acts, structured_output=False)
    async def open_pages(run: RunId, paths: Paths) -> str:
        """Open linked pages in a run of recon, and list their forms, cookies and headers. Sends no form."""
        return await session.use(lambda core: session.open_pages(core, run, paths))

    @server.tool(annotations=reads, structured_output=False)
    async def list_runs() -> str:
        """List the newest runs, without those that the owner made with --no-ai."""
        return await session.use(_runs)

    @server.tool(annotations=reads, structured_output=False)
    async def show_run(run: RunId) -> str:
        """Show what one earlier run found."""
        return await session.use(lambda core: _run(core, run))

    return server
