# The MCP server: design

Status: approved by the owner, 2026-12-24
Needs: lab targets, the chat and the browser part (`feat/browser`)
Replaces: Part B of `2026-12-23-local-targets-and-mcp-design.md`. What changed is listed at the end.

`(Owner)` marks what the owner decided. `(Call)` marks a choice made while designing, which the owner can still
change.

## Intent

The chat with Groq is the main way to use TaoYan. When no provider is available, the owner adds TaoYan to their
Claude CLI as an MCP server, and Claude plans the recon instead. They add it themselves. There is no plugin and
nothing made for Claude alone: any MCP client that starts a local program can use it. (Owner)

## Goals

- "Recon test, look at localhost:8000, I hid a form there" works in the Claude CLI and finds what the chat finds.
- The same scope check, log, limits and saved runs as in the chat and the commands.
- `taoyan` commands, also `taoyan target add`, work while the Claude CLI is open. (Owner was told so)
- It needs no Groq key and never reads `.env`.

## Non-goals

- Registering or removing a target, from any tool. (Owner)
- Port scans, version detection, testing for vulnerabilities.
- A server that others can reach over the network. It only talks to the program that started it.
- A plugin, slash commands, and saving Claude's own summary. `taoyan show` shows the facts of such a run.

## What would make it a failure

- Claude gets TaoYan to contact something that the owner did not register.
- Text on a website makes Claude act, for example register a target.
- Closing the Claude CLI in the middle of a recon leaves the data unusable or a browser running.
- The owner cannot use their own `taoyan` commands because a Claude window is open.

## Approaches

1. **Open the data for each call, and close it after.** Between two calls nothing is open or locked. A run can
   go on in a later call. **Recommended.**
2. **Keep the data open for the server's whole life** (the earlier design). A little less code in the core. But it
   blocks every `taoyan` command and a second Claude window, and it has to clean up at the end, for which the
   Claude CLI leaves half a second before it kills the server.
3. **Start a `taoyan` command for each call.** Nothing new in the core, but a run could not go on, so each page
   would be a run of its own.
4. **One tool that does the whole recon in the fixed order.** The least code, but then Claude chooses nothing, and
   `--no-ai` already does this.

## How it is set up

`taoyan mcp`, started by a person at a terminal, prints what to do, with the real paths filled in:

```sh
claude mcp add taoyan -e TAOYAN_ROOT=/path/to/TaoYan -- /path/to/TaoYan/.venv/bin/taoyan mcp
```

Started by an MCP client, the same command is the server. The entry is active in the folder where it was added;
`--scope user` makes it active everywhere. The MCP package is optional, like the browser:
`pip install -r requirements-mcp.lock`. (Call)

It also prints permission rules for the Claude CLI's settings. (Call)

```json
{"permissions": {
  "allow": ["mcp__taoyan__list_targets", "mcp__taoyan__open_pages", "mcp__taoyan__list_runs", "mcp__taoyan__show_run"],
  "ask": ["mcp__taoyan__recon"],
  "deny": ["Bash(taoyan *)", "Bash(*bin/taoyan *)",
           "Read(//path/to/TaoYan/var/**)", "Edit(//path/to/TaoYan/var/**)", "Read(//path/to/TaoYan/.env)"]
}}
```

They belong in the settings of the folder where the owner uses the server. In the TaoYan folder itself the `deny`
rules would get in the way of developing TaoYan with Claude.

## The tools

| Tool | What it does |
|---|---|
| `list_targets()` | the names that may be mapped now, and whether each is a site or a machine of the owner's own |
| `recon(target)` | starts a run, such as of `localhost:8000`: the home page and every lookup that applies |
| `open_pages(run, paths)` | opens up to 10 pages in that run. Only pages that the site linked to in it |
| `list_runs()` | the newest 20 runs that may go to a model |
| `show_run(run)` | the facts of one of those |

An answer of `recon`:

```text
Run 3f9c1a2b of localhost:8000: completed. Left: 11 checks, 16 requests.
<data>
[1] url_recon: ok; http://localhost:8000/ 200 "My shop"; technology PHP/8.4; form: GET to /search: q (text)
Linked pages that were not opened: /about, /contact, /old/backup-login.php
</data>
```

Everything that a website chose stands between the two marks. Claude then opens the pages that fit what the owner
asked. The facts are those that Groq gets, with more room:
up to 20,000 characters, 50 linked pages and 50 hostnames, and the reason when scripts did not run. (Call)

`check_scope` and the single lookups of the earlier design are gone. `recon` gives the same reason when it
refuses, and it makes the lookups anyway. (Call)

## A run over several calls

- `recon` opens a run, does its checks and saves it as completed.
- `open_pages` opens the same run again, after a new scope check of the target, and saves it again. The limits of
  a run count over all its calls: 12 checks, 20 requests, 40 page files and 5 minutes spent in checks. The log
  shows each time that a run went on.
- What a run may still do is kept in the server's memory. After a restart, an old run can be shown but not go on;
  the answer then says to start a new one.
- If a recon was stopped, the next call first makes the checks that are missing.
- After 20 pages that the site did not link to, a run takes no more, so guessing cannot fill the log.
- One call at a time. Calls that arrive together wait for each other. If a `taoyan` command is using the data, a
  call waits up to 10 seconds and then says so. While a recon by Claude is running, the owner's commands say that
  another command is running, as today.

## Which target

In the chat, TaoYan only looks at a target that the owner typed. The server cannot see what the owner typed: Claude
names the target. An entry for `localhost` covers every port, so Claude could look at any app on this computer.
Three things take the place of the chat's rule: (Call)

1. The target must be registered, as always.
2. With the `ask` rule, the Claude CLI shows the owner the target of every recon and waits for a yes.
3. The server starts at most 10 recons in an hour, counted from the saved runs, so a restart does not reset it.
   Going through many ports, or asking a public site again and again, ends there.

## What a website can do to Claude

This is the main difference from Groq. Groq can only pick from a list. Claude can also run commands and change
files on this computer, so text on a page that reads like an instruction matters more.

- Claude never gets a page, only short facts: titles, paths, names of fields, headers. Each is at most 256
  characters, without control characters or angle brackets.
- They stand in a marked block, and the server's instructions say that it is data.
- No answer of a tool contains a command to register something, except when the owner named a target that is not
  registered. That answer says that only the owner can do it, in a terminal of their own.
- `taoyan target add` and `remove` refuse to work without a terminal, and Claude's commands have none.

**What TaoYan cannot prevent.** The scope check covers TaoYan's tools. Claude can still use `curl` or a script if
the owner allows it, and the `deny` rules for commands match their text, so they stop mistakes, not every way
around them. The README says so, and says not to use this server while Claude's permission questions are off.

## What goes to Claude

- The facts above go to the company behind the client, for Claude that is Anthropic, also those of local machines.
  Values of cookies and form fields never do.
- Runs made with `--no-ai` stay on this computer: `list_runs` and `show_run` leave them out.
- Runs planned by Groq can be shown to Claude, and runs planned by Claude can be opened in the chat. (Call)
- The question when registering a local machine says today that results go to Groq. It will name both.

## When something goes wrong

| What happens | What the owner gets |
|---|---|
| Esc during a recon | It stops before the next request, as with the STOP file. What was found is saved as interrupted |
| The Claude CLI is closed or crashes | Nothing stays locked, the run is interrupted, and the browser ends itself |
| STOP file, expired or removed target | The call is refused with the reason, also in the middle of a run |
| A limit is reached | The answer names the limit and has everything found so far |
| No data, damaged log, wrong folder | A short text that says what the owner has to do in a terminal |
| An unexpected problem | A fixed text. The exception's own text never goes to Claude |

## Known gaps

Found by the final review, minor, and not fixed:

- When a page hangs in the browser, Esc takes up to 15 seconds, the time limit of a page. The data stays in use
  until then. If the client ends the server, it is free at once.
- Ctrl-C alone does not end a server whose client keeps the connection open. The Claude CLI ends it anyway.

## Where it goes in the code

| Part | Change |
|---|---|
| `mcp_server.py` (new) | the five tools and their texts: the only file that imports the MCP package |
| `cli/mcp.py` (new) | `taoyan mcp`: the setup text, or the server |
| `tools/run.py`, `store/db.py` | a finished run can go on after a new scope check; a run can be stopped from outside |
| `scope/budget.py` | says how much is left |
| `agents/facts.py` | the same facts with more room |
| `cli/target.py`, README, `pyproject.toml`, `requirements-mcp.lock` | the texts and the optional package |

A tool runs in a thread of its own, and opens and closes the data there. That settles what the review of the first
part found: SQLite and `asyncio.run` both fail when a server calls the core the usual way.

The package is the official Python SDK, version 2 (`mcp`, 2.4). A dry run showed that it installs on Python 3.15
and changes no package that TaoYan uses. It brings a web server along, which is never started.

## Tests

As before: no internet, no Groq quota, and no Claude quota.

- The tools through the SDK's own test client, with the local test server: the example in Goals, a refused
  target, a page that was not linked, each limit, `--no-ai` runs, a page whose title is an instruction.
- The data opened by another program between two calls, and during one.
- The real `taoyan mcp` as a program of its own: a call, Esc, and being killed in the middle of a page in the
  browser.
- The import rules: the MCP package in one file only, and never in the core.

At the end, a check with the real Claude CLI. Whether it can connect costs nothing. One real conversation uses the
owner's Claude plan, so the owner does it or says yes first.

## Build order

1. Going on with a finished run, and stopping one from outside.
2. The server with its five tools.
3. `taoyan mcp`, the setup text, the README and the check with the real CLI.

## What changed from the earlier design

| Before | Now | Why |
|---|---|---|
| The data stays locked while the server runs | Open only during a call | The owner's commands have to work meanwhile |
| One thread for the core | Each call in its own thread | No longer needed |
| Runs are closed when the server ends | A run is saved after every call | The CLI gives it only half a second to end |
| Nine tools | Five | Two do the recon. The others repeated what `recon` does or says |
| No limit on the number of runs | 10 recons in an hour | Claude names the target, and `localhost` covers every port |
