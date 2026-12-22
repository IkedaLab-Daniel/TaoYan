# Local/lab targets (Part A) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `taoyan recon localhost:8000` and `taoyan recon 192.168.64.5:8080` map a lab app the owner registered.

**Architecture:** A new `Site` (name and optional port) says what one run may look at. The gate, the site client and `url_recon` take a `Site` instead of a bare hostname. Whether a target is public or local follows from its name alone.

**Tech Stack:** as in the recon MVP. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-23-local-targets-and-mcp-design.md`, Part A

## Global Constraints

- Branch `feat/local-targets-mcp`, one commit per task, no push. No attribution lines in commits.
- Never run `taoyan target add` in the owner's folder. Tests use temporary folders.
- Tests use no internet and no Groq quota, and never really sleep.
- Local names: `localhost` (also written `127.0.0.1` or `::1`), `10/8`, `172.16/12`, `192.168/16`, `fc00::/7`. Nothing else, and not `fd00:ec2::254`.
- A public target keeps every rule it has today.
- Any exception during a scope check is a refusal. An audit record that cannot be written is a refusal.

## Review Focus

1. The owner pastes `http://localhost:8000/`, or types `0.0.0.0:8000` as their server printed it. The message names what to type.
2. The app listens only on `::1`, or only on `127.0.0.1`. It is found either way.
3. A public site redirects to `localhost` or a private IP that is registered. It is refused, and the output does not suggest registering it.
4. The lab app speaks HTTPS with a self-signed certificate, on any port. It is mapped.
5. Nothing listens on the port. The result says so, and the run finishes.

---

### Task 1: `Site`, the place a run may look at

**Files:** Create `src/taoyan/scope/site.py`, `tests/unit/test_site.py`. Modify `scope/models.py`, `tests/unit/test_registry.py`.

**Interfaces, produces:**
- `is_local(name: str) -> bool`
- `parse_target(raw: object) -> str`: a public hostname, `localhost` or a private IP, else `HostnameError`
- `Site(name: str, port: int | None = None)`, frozen. `str(site)` is `a.example.com`, `localhost:8000` or `[fd00::5]:8000`. `site.local`. `site.covers(url: str) -> bool`
- `parse_site(raw: object) -> Site`; `site_of(url: object) -> Site`: the name and explicit or default port of a plain web URL, else `HostnameError`
- `Target.valid_until: datetime | None`; `Target.active(now: datetime) -> bool`

- [ ] Failing tests: every accepted and refused form; `covers` for aliases, ports, schemes, `@` and broken URLs; an entry without an end date is active only for a local name.
- [ ] Implement, run, commit `feat: add lab names and the site of a run`.

### Task 2: the time limit counts only checks

**Files:** Modify `scope/budget.py`, `tools/run.py`, `tests/unit/test_budget.py`, `test_xun.py`, `test_fixed.py`.

**Interfaces, produces:** `Budget.running()`: a context manager. Only time inside it counts. `Core.run_check` uses it around the tool.

- [ ] Failing tests: 400 seconds between checks change nothing; 300 seconds inside checks, also added up over several, end the run; a slow model does not.
- [ ] Implement, run, commit `feat: count only the time spent in checks`.

### Task 3: register lab machines, and keep runs in their place

**Files:** Modify `scope/models.py`, `scope/registry.py`, `scope/gate.py`, `store/db.py`, `tests/unit/test_gate.py`, `test_registry.py`, `test_store.py`.

**Interfaces, produces:**
- `Registry.add_local(name: str) -> Target`, `Registry.check_new_local(name: str) -> str`
- `Decision.addresses: tuple[IPAddress, ...]`, `Decision.port: int | None`; `Decision.address` is the first address or `None`
- `Reason.outside_run`
- `Gate.authorize_request(run_id, url, budget, site: Site | None = None)`. Without a `site`, a lab URL is refused.
- `Gate.authorize_run` and `dry_run` accept `localhost:8000`

- [ ] Failing tests, one per rule in "The address rule" of the spec. A public run, or a request without a site, never reaches a lab address even if it is registered.
- [ ] Implement, run, commit `feat: authorize lab machines in their own runs`.

### Task 4: connect to a lab machine

**Files:** Modify `tools/exchange.py`, `tools/site_client.py`, `tests/unit/test_site_client.py`.

**Interfaces, produces:** `SiteClient.fetch(run_id, url, budget, site=None)`, `follow(run_id, url, budget, max_hops, stop_at, site=None)`, `NO_CONNECTION` in `exchange.py`.

- [ ] Failing tests against real local servers: any port; the `Host` header with its port and IPv6 brackets; only `::1`; only `127.0.0.1`; a self-signed certificate on a lab machine works and on a public site is still refused.
- [ ] Implement, run, commit `feat: connect to lab machines on any port`.

### Task 5: map a lab app

**Files:** Modify `tools/http.py`, `tools/run.py`, `agents/fixed.py`, `agents/xun/graph.py`, `agents/xun/prompts.py`, and their tests.

**Interfaces, produces:** `Core.add_local_target(name)`, `Core.start_run("localhost:8000", planner)`, `Run.site`, `Run.applies(check) -> bool`.

On a given port, `http` is tried first and `https` only if the answer is an error or 400. On 443 and 8443 it is the other way round.

- [ ] Failing tests: links, robots rules and redirects on a port; plain and TLS servers; only `url_recon` runs, with and without a model; another port is reported, not visited; nothing listening.
- [ ] Implement, run, commit `feat: map lab apps`.

### Task 6: the commands

**Files:** Modify `cli/target.py`, `cli/recon.py`, `cli/show.py`, `cli/common.py`, `store/db.py`, `README.md`, and their tests.

- [ ] Failing tests: the short confirmation, which says that every port is covered; no `statement` or date is asked; `list` shows "no end date"; `runs localhost` finds `localhost:8000`; a refused redirect is explained in words; pasted URLs get a hint.
- [ ] Implement, update `README.md`, run the full suite, commit `feat: register and map lab machines from the command line`.
- [ ] Real check: start a PHP or Python server on `localhost`, map it with a temporary data folder, and read the output.
