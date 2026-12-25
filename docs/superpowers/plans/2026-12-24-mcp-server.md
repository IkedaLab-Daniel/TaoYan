# The MCP server: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An MCP client such as the Claude CLI can plan a recon with TaoYan's own checks, limits and log.

**Architecture:** `taoyan mcp` serves five tools over stdio. Each call opens the data in a worker thread, goes through `Core`, saves the run and closes the data. What a run may still do stays in the server's memory, so that a later call can go on with it.

**Tech Stack:** as before, plus `mcp>=2.4,<3` as the optional extra `mcp`.

**Spec:** `docs/superpowers/specs/2026-12-24-mcp-server-design.md`

## Global Constraints

- Branch `feat/mcp`, one commit per task, no push. No attribution lines in commits.
- Never run `taoyan target add` in the owner's folder, and never read or print `.env`. Tests use temporary folders.
- Tests use no internet, no Groq quota and no Claude quota.
- No tool registers or removes a target. The server never reads `.env`.
- Everything a website chose stands between `<data>` and `</data>`. No exception text goes to the client.
- Runs whose planner is `none` are neither listed nor shown.
- Between two calls nothing is open or locked.
- The MCP package is imported only in `mcp_server.py`. Without it every other command works.
- Limits: 12 checks, 20 requests, 40 page files and 300 seconds a run; 10 pages a call; 10 recons an hour; 20 runs listed; 20,000 characters of facts, 50 linked pages, 50 hostnames; 10 seconds of waiting for another command.

## Review Focus

1. Text from a website that leaves the marked block, or that reads like an instruction of TaoYan's own.
2. A client that gives up, closes or is killed at any moment: the data opens again, no run stays `running`, no browser is left.
3. Two calls at once, two servers on one folder, and an owner's command between two calls.
4. A target that is removed or expires, or a STOP file, between `recon` and `open_pages`.
5. A run that goes on: limits, page numbers, robots.txt and the saved status after the second call.

---

### Task 1: a finished run can go on, and a run can be stopped

**Files:** Modify `tools/run.py`, `store/db.py`, `scope/budget.py`, `agents/fixed.py`, `cli/common.py`, `cli/session.py` and their tests.

**Interfaces, produces:**
- `Core.continue_run(run: Run) -> None`: a new scope check, then the run is `running` again; `Denied` as `start_run`; `ValueError` if the run is not closed
- `Core.stop() -> None`: for any thread; from now on every check and request of this core is refused as with the STOP file
- `Core.saved_results(run_id: str) -> list[CheckResult]`; `tools.run.NO_MODEL = "none"`
- `Budget.left() -> tuple[int, int]`: checks and requests, both 0 when the time is used up
- `agents.fixed.run_baseline(core, run, on_result) -> bool`: the first half of `run_fixed`

- [ ] Failing tests: a continued run keeps its limits, known pages and result numbers, and is saved as completed again with a new end time; it is refused after the target was removed, after it expired and with a STOP file, and then stays completed; a crash while it goes on makes it interrupted; `stop()` from another thread ends a recon before its next request; `left()`.
- [ ] Implement, run, commit `feat: let a finished run go on, and stop a run from outside`.

### Task 2: the server and its tools

**Files:** Create `mcp_server.py`, `tests/unit/test_mcp_server.py`. Modify `agents/facts.py`, `pyproject.toml`, `tests/architecture/test_imports.py` and their tests.

**Interfaces, consumes:** Task 1. **Produces:**
- `make_server(root: Path, opener: Callable = open_core) -> MCPServer` with the tools `list_targets()`, `recon(target: str)`, `open_pages(run: str, paths: list[str])`, `list_runs()`, `show_run(run: str)`; all return text; a refusal or problem is a `ToolError`
- `facts(results, limit, names=10, links=10)`; the browser's problem is part of its fact

- [ ] Failing tests through the SDK's `Client`: every row of the tables "The tools" and "When something goes wrong" in the spec; the Review Focus; a page title that closes the data block and gives an order; a run is refused as the eleventh in an hour, also by a new server; a second program opens the data between two calls; giving up during a slow page.
- [ ] Implement, run, commit `feat: add an MCP server`.

### Task 3: `taoyan mcp`

**Files:** Create `cli/mcp.py`, `tests/unit/test_cli_mcp.py`, `requirements-mcp.lock`. Modify `cli/main.py`, `cli/target.py`, `README.md` and their tests.

**Interfaces, consumes:** `make_server`. **Produces:** the command `taoyan mcp`.

- [ ] Failing tests: at a terminal it prints the `claude mcp add` line and rules that are valid JSON, with the real paths, also with a space in them; without the package it names the install command; as a real program it answers over stdio, and after being killed in the middle of a page in the browser nothing is left and the data opens again; the question of `target add localhost` names where results go.
- [ ] Implement, run, commit `feat: add taoyan mcp`.

### At the end

- [ ] The whole suite, then a check with the real Claude CLI in a temporary configuration folder: `claude mcp list` connects. No model is asked.
- [ ] One independent review of the branch; fix what is important, tests first.
