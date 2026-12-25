# Xún recon CLI: MVP design

Date: 2026-12-23
Status: approved by the owner, 2026-12-23
Covers: target registry, scope check, audit log, four recon checks, the Xún agent and its CLI.
The MCP server and Claude plugin come next. This design prepares for them but does not build them.

"Owner" marks a decision the owner made. "Call" marks one made for them, open to correction.

## Intent

TaoYan is a personal security-testing project for the owner's own sites. The first usable piece is
Xún, the recon agent, run from the command line. The longer-term target is an MCP server, so that
Claude can drive the same tools as a plugin when no other model is available. (Owner)

That makes one rule more important than the rest: **the recon tools must not know which AI is using
them, or whether there is one at all.**

## Goals

- `taoyan recon <hostname>` maps one of the owner's live sites and saves the result. (Owner)
- Groq's free tier does the planning for now. (Owner)
- Adding MCP later means adding one folder, not rewriting the core.
- Nothing contacts a site that the owner has not registered.
- Every request, allowed or refused, is recorded.

## Non-goals for this slice

- The MCP server, the Claude plugin, Django, the dashboard and the persona.
- Port scanning, directory guessing, nmap and Docker. These belong to Cè.
- Testing anyone else's systems. (Owner)
- Local, private-network and bare-IP targets. The prototype still covers the local lab.

## Anti-goals

Any of these is a failure even if recon works:

- The model can add a target, skip the scope check or choose a hostname.
- A discovered subdomain or redirect is contacted without being registered.
- A check that cannot decide lets the request through.
- Recon stops working because Groq is down or its quota is used up.

## Approaches

**1. Plain Python package with a CLI (chosen by the owner).** Quickest to finish and easy to test
alone. Costs a small hand-written database layer. Django can import the package later.

**2. Django from day one.** Familiar ORM and admin pages, but ties the scanner to a web framework
before there is a website.

**3. Separate MCP servers from the start.** Closest to the project document, but several processes to
run for one command.

## How it fits together

```text
 taoyan recon (CLI)              Claude, through MCP (next slice)
        │                                   │
   Xún: LangGraph + Groq                    │
        │                                   │
        └──────────────┬────────────────────┘
                       ▼
        run_check()  the only way to do anything
        scope check → audit log → tool → save result
```

When Claude is connected, Claude does the planning and Groq is not used. The core offers three
functions, and both sides use only these:

- `start_run(hostname, planner)`: open a run for a registered target.
- `run_check(run, check, params)`: check scope, record it, run one check, save the result.
- `finish_run(run, summary)`: close the run, with or without a summary.

Limits are counted per run inside `run_check`, so they apply equally to Groq, Claude and no AI.

## Folder structure

```text
TaoYan/
├── pyproject.toml
├── example.env           template; copy it to .env and put the Groq key there
├── src/taoyan/
│   ├── cli/              the commands you type
│   ├── scope/            target registry, scope check, address rules
│   ├── audit/            tamper-evident log, from the prototype
│   ├── tools/            run.py (the three functions above)
│   │                     dns.py  http.py  whois.py  subdomains.py
│   ├── store/            SQLite tables and queries
│   ├── agents/xun/       graph.py  prompts.py  state.py
│   └── llm/              the only place that knows about Groq
├── tests/
└── var/                  taoyan.db, audit.jsonl, STOP; not in git
```

Next slice: `src/taoyan/mcp_server/` and `plugin/`. Later: `agents/ce/`, `agents/xi/`, `web/`.

Import rules, enforced by a test:

- `scope`, `audit`, `tools` and `store` never import `agents`, `llm`, LangGraph, LangChain or Groq.
- `agents` and `cli` never import an individual tool, only `tools/run.py`.

LangGraph and `langchain-groq` are an optional install (`pip install -e ".[agent]"`), so the future
plugin does not need them. (Call)

## Technologies

| Used for | Choice |
|---|---|
| Language | Python 3.15, already installed. The full stack, MCP 2.4 included, resolves on it. |
| CLI | Typer |
| Agent flow | LangGraph 1.3, `langchain-groq` |
| Typed results | Pydantic 2 |
| Web requests, DNS | `httpx`, `dnspython` |
| Finding the registered domain | `tldextract`, bundled list only, private suffixes on |
| Storage | SQLite through Python's built-in `sqlite3` |
| Tests | pytest |

Tracing to LangSmith, which LangGraph installs, is switched off in code. (Call)

## Commands

```text
taoyan target add HOST | list | remove HOST
taoyan check HOST                 dry run of the scope check
taoyan recon HOST [--no-ai]
taoyan runs [HOST]                past runs
taoyan show RUN_ID [--json]
taoyan audit verify
```

Data lives in `var/` under `TAOYAN_ROOT`, or the current folder if that is not set. In a folder with no
registry, everything is refused.

## Registering a target

Authorization is the owner's written statement. (Owner) `target add` asks why testing is allowed and
until when, shows where the hostname points, and asks for the hostname again to catch typos.

- A target is one exact hostname. `example.com` does not include `www.example.com`.
- IP addresses, wildcards, ports, URLs and paths are refused. Names are stored in lowercase ASCII form.
- An authorization lasts at most 90 days. (Call)
- Entries are never edited. `remove` marks one as revoked, and adding it again creates a new entry.
- `target add` and `target remove` work only in an interactive terminal. No agent or MCP tool can do
  either. (Call)

## Scope check

The checks run in this order. The first failure refuses the request with a stable reason code, and any
unexpected error is also a refusal.

1. There is no `var/STOP` file.
2. The hostname is well formed and exactly matches an active entry.
3. The current time is inside the authorization dates.
4. The check and its parameters are known and valid.
5. The run has budget left.
6. For checks that contact the site: every address the hostname resolves to is a public internet
   address. One private, loopback, link-local, cloud-metadata or reserved address refuses the request,
   including IPv4 addresses embedded in IPv6 ones.
7. The decision is written to the audit log. If it cannot be written, the request is refused.

The connection then goes to an address that was just checked, without a second lookup, while the TLS
certificate is still verified against the hostname. Every request opens a new connection, because a
reused one skips that certificate check. Redirects are never followed automatically: each one
goes through the scope check again. A redirect to an unregistered hostname stops there and is reported,
with the `target add` command that would allow it.

## The four checks

Names follow the project document.

| Check | Contacts | Collects |
|---|---|---|
| `dns_lookup` | DNS resolver | A, AAAA, CNAME, MX, NS, TXT, SOA and CAA records |
| `url_recon` | The site | Status, redirects, headers, missing security headers, cookie flags, title, technology hints, TLS certificate, `robots.txt`, `sitemap.xml`, `security.txt` |
| `osint_recon` | Public registration data (RDAP) | Registrar, dates, name servers |
| `subdomain_enum` | Certificate logs (crt.sh) | Names below the registered hostname |

- `url_recon` sends only GET requests, without credentials. A follow-up call may fetch one page that the
  site itself linked to in this run, without its query string. Paths listed in `robots.txt` as
  disallowed for every visitor, or for TaoYan by name, are recorded, not fetched, also when another page
  redirects to them. If `robots.txt` cannot be read, no linked page is fetched. (Call)
- `osint_recon` looks up the registered domain above the hostname. A name on a shared platform, such as
  `my-app.vercel.app`, has no registration of its own, and the result says so.
- `subdomain_enum` never asks about the parent domain. Names it finds, and names in the TLS certificate,
  are saved as candidates and never contacted.
- A lookup service that is down or has no data gives an "unavailable" result. The run continues.
- The three lookup services see the hostname. They use a separate client from the one for the site, and
  only that client may follow redirects, over HTTPS to public addresses.

Limits per run (Call): 12 checks, 20 requests to the site, 1 request per second, 10 seconds and 1 MB per
response, 5 minutes in total. Reaching a limit is not a failure: what is still possible goes on, the summary
is written, and the run is saved as completed with a note.

## Xún, the agent

```text
baseline → plan → check → plan → … → summarize
```

- **Baseline:** `dns_lookup` and `url_recon` always run first, without a model call. (Call)
- **Plan:** the model picks one next step from a fixed list, or finishes. It never supplies a hostname.
  An invalid choice is returned to it once, then the fixed order takes over.
- **Summarize:** the model writes short points, each naming the results that support it. A point that
  names no real result is dropped. The summary is labelled as AI-written and shown apart from the facts.
- **`--no-ai`:** runs every check in a fixed order and prints the facts, with no model-written summary.

### Working within Groq's free tier

Groq's limits page lists 100 requests a day, 8,000 tokens a minute and 200,000 tokens a day for
`openai/gpt-oss-120b`. It does not clearly label these as free-plan limits, so the owner should confirm
them in the Groq console. They are settings, not constants.

- At most 8 model calls a run: 7 to plan and 1 for the summary.
- A planning call uses at most about 2,000 tokens in total, and the summary about 3,500. A full run is
  then under 18,000 tokens, which allows about 11 full runs a day.
- The agent waits when it would pass the per-minute limit. A full run can take two to three minutes.
- The model gets shortened results, never raw pages.
- With no key, no quota or no connection, the run switches to the fixed order and says so.

`llm/` returns a LangChain chat model from settings, so Ollama or another provider can be added there.

## Untrusted content and private data

- Text from the site is data, never instructions. It is stripped of control characters, shortened, and
  marked untrusted, as in the prototype.
- Even if a page manipulates the model, it can only pick from the fixed list, within scope and budget.
- Cookie values are removed before anything is saved, shown or sent to a model.
- Shortened recon results are sent to Groq. `--no-ai` keeps them on this Mac.

## Storage

SQLite tables: `targets`, `runs`, `results` (typed JSON, one row per check) and `candidates` (discovered
hostnames). The schema has a version number. Only `store/` contains SQL, so a later move to Django
and PostgreSQL stays in one place.

The audit log is a separate file, so a database problem cannot hide what was done. Only one run happens
at a time. Ctrl-C or a `STOP` file ends a run, which is saved as interrupted.

## What carries over from the prototype

| Part | Plan |
|---|---|
| Audit log, private state folder, `STOP` file, lock | Copy with their tests |
| Untrusted-text cleaning | Copy |
| Scope check: ordered, refuses on any error | Same pattern, rewritten for hostnames |
| Docker, firewall and nmap code | Stays in the prototype until Cè |

## Testing

Each behavior starts with a failing test. The normal test run uses no internet and no Groq quota: DNS,
lookup services and the model are replaced with fakes, and web tests use a small local server. The real
address rules stay active in those tests. Only the final connection is redirected to the local server,
by an object that tests pass in and no setting can enable.

## Done when

1. All tests pass.
2. `recon` completes on a site the owner registered, with Groq and with `--no-ai`.
3. An unregistered host, an expired entry, a name that resolves to a private address and a redirect to
   another host are each refused, recorded and never connected to.
4. Without a Groq key, `recon` still completes and says that it ran without AI.
5. No candidate hostname appears in the audit log as contacted.
6. The import rules pass, which shows that the core is ready for MCP.

## Build order

1. Registry, scope check, audit log; `target`, `check` and `audit verify`.
2. `run_check`, `dns_lookup`, `url_recon`; `recon --no-ai`, `runs` and `show`.
3. `osint_recon` and `subdomain_enum`.
4. Xún with Groq.

After step 3 there is already a useful tool, and MCP could be added before Groq if priorities change.

## Next slice: MCP and the Claude plugin

This gets its own short design. What this one assumes:

- `mcp_server/` is a thin layer over the three core functions. It offers `list_targets`, `check_scope`,
  the four checks and access to past runs.
- `plugin/` holds the Claude plugin: its manifest, the MCP server settings and a skill that explains how
  to do recon with these tools. Claude plans and writes the summary, so no other model key is needed.
- MCP will offer no way to add or remove a target.
- Known limit: Claude Code can also run shell commands and edit files as the owner. The scope check
  covers TaoYan's tools, not that access. The plugin's setup should block `taoyan target` commands and
  changes to `var/` in Claude's permissions.
- Before Cè adds port scanning, the registry must record whether the owner controls the server itself.
  On shared hosting such as Vercel or Netlify, permission covers the hostname only.

## Left to the builder

Module internals, reason-code names, table columns, prompt wording, terminal layout, test helpers and
exact dependency pins.
