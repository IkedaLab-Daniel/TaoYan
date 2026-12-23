# Scanning the owner's network: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `taoyan scan` lists the devices in the owner's own network with their names, open ports and services, also without internet and without a model.

**Architecture:** An entry for a network is a target such as `192.168.254.0/24` with the hardware address of its router. The gate decides about each device: it compares the entry with what the system says about this computer's networks. `Core.scan()` finds devices and looks at their ports with plain non-blocking sockets, and saves one result for each device. The command, the chat and the MCP server only call `Core.scan()`.

**Tech Stack:** as before. No new package.

**Spec:** `docs/superpowers/specs/2026-12-24-network-scan-design.md`

## Global Constraints

- Branch `feat/network-scan`, one commit per task, no push. No attribution lines in commits.
- Never run `taoyan target add` in the owner's folder, and never read or print `.env`. Tests use temporary folders.
- No test and no trial contacts another device. A connector sends every made-up address to this computer or answers itself.
- Tests use no internet, no Groq quota and no Claude quota.
- A model never registers, removes or contacts anything, and never sees or answers a `[y/N]` question.
- Before a device is contacted: one decision of the gate and one record in the audit log, with its address and ports.
- Nothing is ever sent to a printer port. TaoYan sends only an empty packet to the router, one mDNS question and `GET /`.
- Hardware addresses are in the entry and the audit log only: not in results, and never given to a model.
- What a device says is `UntrustedText`, and for a model it stands between `<data>` and `</data>`.
- Scans made with `taoyan scan` have the planner `none`: neither the chat nor the MCP server lists or shows them.
- `subprocess` only in `tools/browser.py` and `tools/neighbours.py`. Network packages only in `tools/`.
- Limits: 256 addresses; 7 days, or the same day without a router; 100 connections at once for a network and 200 for one device; 1 s for an answer, 2 s to find a device, 3 s for a web page; 10 minutes a scan; 100 open ports kept for each device.

## Review Focus

1. The same numbers somewhere else: another router, no router, a VPN that covers them, a laptop that wakes up in another place in the middle of a scan.
2. A device that does unusual things: accepts every port, never stops talking, sends nothing, sends control characters or text that reads like instructions.
3. macOS keeps local devices from TaoYan: nothing may be reported as "no other device" without saying so.
4. Ctrl-C, the STOP file, a removed entry and a client that gives up, at any moment of a scan: it ends within about a second, and what was found is saved.
5. A scan that the owner did not ask for: chosen by a model, suggested by a website or a device name, or of an address the owner did not type.

---

### Task 1: the entry for a network and its scope check

**Files:**
- Create: `src/taoyan/scope/network.py`, `src/taoyan/tools/neighbours.py`, `tests/unit/test_network.py`, `tests/unit/test_neighbours.py`
- Modify: `scope/models.py`, `scope/site.py`, `scope/registry.py`, `scope/gate.py`, `store/db.py`, `tools/run.py`, `cli/target.py`, `cli/common.py`, `cli/main.py`, `cli/show.py`, `agents/taoyan/targets.py`, `tests/architecture/test_imports.py`, `tests/fakes.py`, `tests/unit/conftest.py`

**Interfaces, produces:**
- `scope/network.py`: `Link(interface: str, address: IPv4Address, network: IPv4Network, router: IPv4Address | None, router_id: str | None)`; `NetworkError(Exception)`, text safe to print; protocol `Surroundings` with `links() -> Sequence[Link]` and `source(ip) -> IPAddress | None` (this computer's address that a connection to `ip` would use; sends nothing); `as_network(raw: object) -> str | None` (one spelling of `a.b.c.d/nn`, `None` if not written like that, `HostnameError` if it cannot be registered); `link_for(target: Target, links) -> list[Link]` (raises `Denied`); `MAX_ADDRESSES = 256`
- `scope/models.py`: `Target.router: str | None = None`; `Reason.wrong_network`
- `Registry.entries(name) -> list[Target]`: those that could allow `name`, newest first; `check_new_network(raw, links) -> NewNetwork(name, link, ends)`; `add_network(new: NewNetwork) -> Target`
- `Gate(registry, resolver, audit, state, clock, surroundings)`; `Gate.counts(target: Target) -> bool`
- `Core.new_network(raw) -> NewNetwork`, `Core.add_network(new) -> Target`, `Core.counts(target) -> bool`, `Core.covered(name) -> bool`
- `tools/neighbours.py`: `SystemNetwork()` with `links()`, `source(ip)` and `hardware() -> dict[IPv4Address, str]`; `parse_links(ifconfig: str, routes: str, table: dict) -> list[Link]`; `parse_table(arp: str) -> dict[IPv4Address, str]`
- `open_core(..., surroundings: Surroundings | None = None)`; `tests/fakes.py`: `FakeNetwork(links, hardware)`

**Steps:**

- [ ] **1. Failing tests, `test_network.py` and `test_neighbours.py`:**
  - `as_network`: `192.168.254.0/24` and `192.168.254.174/24` give `192.168.254.0/24`; `10.0.0.0/25` stays; `None` for `a.example.com`, `192.168.254.20`, `192.168.64.5/shop`, `None`, `http://192.168.254.0/24`; `HostnameError` for `8.8.8.0/24` (private), `192.168.0.0/16` (at most 256 addresses), `192.168.254.20/32` (one machine), `192.168.254.0/33`, `999.1.1.0/24`
  - `parse_links` from made-up output of `ifconfig`, `netstat -rnf inet` and `arp -an`: one Wi-Fi with a router; a VPN (`POINTOPOINT`) and `lo0` left out; a VM network without a router; the default route of another interface not used; `0:1c:42:0:0:8` becomes `00:1c:42:00:00:08`; `(incomplete)` left out
  - `SystemNetwork` with commands that are functions: the router missing in the table → exactly one empty packet, and the table is read again; the commands run once for two calls within a second and again after it; other systems than macOS → `NetworkError`
- [ ] **2. Failing tests, `test_registry.py`, `test_store.py`, `test_gate.py`:**
  - an entry has the router's hardware address and ends after 7 days; without a router at midnight; no private network, unknown router and "already registered" are `RegistryError`; a second entry for the same numbers is possible at another router, and each counts at its own
  - a version 1 database is upgraded, keeps its entries, and is version 2 afterwards
  - gate, `authorize_run("192.168.254.20:8000")` and `authorize_request`: allowed inside the network; `wrong_network` with another router, without a router, with an unknown one, in another network, through a VPN (`source` is not the link's address), and when the system cannot be asked; `not_active` after 7 days; `address_refused` for `.0` and `.255`; `not_registered` for an address outside; a public site cannot redirect there
- [ ] **3. Failing tests, `test_cli_target.py`, `test_targets.py`, `test_run.py`:**
  - `target add 192.168.254.0/24`: the question names every device, 7 days, Groq and the MCP app; `y` registers, all else does not; `target_added` is in the log with the router before the entry exists; the network changes during the question → nothing is registered
  - `target list` says `active`, `not here`, `expired` or `removed`; `target remove` and `check` take a network; `runs 192.168.254.20` lists its recons under a network entry; `recon 192.168.254.0/24` says to use `taoyan scan`
  - in the chat's `typed_sites`, `192.168.254.0/24` is not the site `192.168.254.0`
- [ ] **4. Run them.** `.venv/bin/pytest -q tests/unit/test_network.py tests/unit/test_neighbours.py tests/unit/test_registry.py tests/unit/test_store.py tests/unit/test_gate.py tests/unit/test_cli_target.py tests/unit/test_targets.py tests/unit/test_run.py`. Expected: the new ones fail because the names do not exist.
- [ ] **5. Implement.** The commands are `/sbin/ifconfig`, `/usr/sbin/netstat -rnf inet` and `/usr/sbin/arp -an`, by full path, with an empty environment and 5 s. `source` is `getsockname()` after `connect()` of a UDP socket. What was read counts for one second of wall-clock time: the monotonic clock stands still while a Mac sleeps.
- [ ] **6. Run them again, then the whole suite in four parts.** Expected: all pass.
- [ ] **7. Commit:** `feat: register a network, and check where this computer is`

---

### Task 2: `taoyan scan`

**Files:**
- Create: `src/taoyan/tools/ports.py`, `src/taoyan/tools/services.py`, `src/taoyan/tools/scan.py`, `src/taoyan/cli/scan.py`, `src/taoyan/cli/devices.py`, `tests/unit/test_ports.py`, `tests/unit/test_services.py`, `tests/unit/test_scan.py`, `tests/unit/test_cli_scan.py`
- Modify: `scope/gate.py`, `scope/budget.py`, `tools/exchange.py`, `tools/site_client.py`, `tools/http.py`, `tools/results.py`, `tools/run.py`, `cli/main.py`, `cli/show.py`, `cli/common.py`, `cli/target.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `tools/results.py`: `PortFact(port, service: str | None, usually: bool, said: UntrustedText | None, secure: bool, technologies: list[UntrustedText])` with `line() -> str`; `DeviceData(kind="device", address, name, role: "router" | "this computer" | None, ports, more: int, tried: int, refused: int, unreachable: int)` with `note() -> str | None`; `NetworkData(kind="network", network, tried, devices: list[FoundFact(address, role)], has_router: bool)` with `note() -> str | None`
  - `Gate.authorize_scan(run_id, target) -> Decision`, `Gate.authorize_device(run_id, target: str, address: IPAddress, ports: str, budget) -> Decision` (events `device_allowed` and `device_denied`), `Gate.stopped(target: str, address, budget) -> Denied | None` (not recorded)
  - `tools/services.py`: `USUAL: dict[int, str]`, `PRINTERS: frozenset[int]`, `recognise(said: bytes) -> tuple[str | None, str | None]`
  - `tools/ports.py`: `Connections(stopped: Callable[[], bool], connector: Connector | None)` with `answering(addresses, port, at_once)`, `open_ports(address, ports, at_once, on_progress)`, `web(address, port, name)` and `name(address)`, all `async`
  - `Core.scan(target: str | None, planner: str, on_result, on_progress=None) -> Scanned(run: Run, note: str | None, complete: bool)`; raises `Denied`. `None` is the registered network that this computer is on
  - `cli/scan.py`: `perform_scan(core, target, planner) -> Scanned`; `cli/devices.py`: `device_lines(results) -> list[str]`

**Steps:**

- [ ] **1. Failing tests, `test_services.py` and `test_ports.py`** (real sockets on this computer):
  - `recognise`: `SSH-2.0-OpenSSH_10.2\r\n` → `SSH`, `OpenSSH_10.2`; a MySQL greeting → `MySQL`, `8.4.3`; `RFB 003.889\n` → `screen sharing`; `220 mail ESMTP Postfix` → `mail`; `220 (vsFTPd 3.0.3)` → `FTP`; `+OK`, `* OK`; nonsense and binary → nothing recognised, printable words only
  - `USUAL` has 140 to 160 ports, all of 22, 80, 443, 445, 3000, 3306, 5000, 5173, 5432, 5900, 6379, 8000, 8080, 27017 and every printer port
  - an open, a closed and a silent port; one that never stops talking ends after about a second with at most 512 bytes; a connection to itself is not an open port; `stopped` ends 65,535 ports within a second; no more than `at_once` sockets are open together
  - `web`: title and server of an app over http and over https; `400` on http is asked again over https; a slow app gets 3 seconds; `name` from an mDNS answer, none from silence or nonsense
- [ ] **2. Failing tests, `test_scan.py`** (made-up network through a connector):
  - a router, another computer, this one and an address without a device: found by an answer, by a refusal, and by the hardware address alone; a router that answers the system for every address gives one device
  - one record before each device, with its address and ports, and none after the scan is refused
  - a printer gets no byte on 515, 631 and 9100, and none on an unusual port; its web page on 80 is read
  - a device that accepts every port: 100 are kept, the rest is counted, and it ends in time
  - STOP file, removed entry, another router and used-up time, between two devices and inside one: what was found is saved, the run is `interrupted` (or `completed` with a note for the time limit), and the note says why
  - `scan("localhost")` looks at both addresses; `scan("192.168.254.20")` looks at 65,535 ports, usual ones first; an address outside, a public name, a port and an unregistered machine are refused
  - `scan(None)`: the network this computer is on; two registered ones → the owner has to name one; none → `not_registered` with its name
- [ ] **3. Failing tests, `test_cli_scan.py`, `test_results.py`:** the output of the design's example, line by line; a single device with one line for each port; the four messages of the design's table; `runs`, `show` and `show --json`; exit codes 3 for refused and 1 for stopped; Ctrl-C keeps the devices that are done; control characters in a name or in words are gone
- [ ] **4. Run them.** Expected: the new ones fail because the names do not exist.
- [ ] **5. Implement.** Each port is tried by one of `at_once` workers that share an iterator. While they work, `stopped` is asked every 0.25 s. `exchange()` gets an `async` form, because a scan already runs in an event loop.
- [ ] **6. Run them again, then the whole suite in four parts.** Expected: all pass. Then scan this computer with the real command, in a temporary folder.
- [ ] **7. Commit:** `feat: add taoyan scan`

---

### Task 3: the chat, the MCP tool and the README

**Files:** Modify `agents/facts.py`, `agents/taoyan/front.py`, `agents/taoyan/targets.py`, `cli/session.py`, `cli/chat.py`, `cli/mcp.py`, `mcp_server.py`, `README.md` and their tests.

**Interfaces:**
- Consumes: `Core.scan`, `perform_scan`, `device_lines`, `register_network(core, raw)` from `cli/target.py`.
- Produces: `Move.action` also `"scan"`; `asks_for_scan(message: str) -> bool` in `targets.py`; MCP tool `scan(target: str | None = None)`

**Steps:**

- [ ] **1. Failing tests, `test_cli_chat.py`, `test_front.py`, `test_targets.py`:**
  - "Scan my network and find my other MacBook": the question for an unregistered network, then the scan, then an answer of the model that has the device names in its data; `n` contacts nothing
  - a target that the owner did not type is refused, also when a device's name or a website names it; an address the owner typed is scanned
  - the last message has no such word → `[y/N]` first; `n` starts nothing
  - a scan made with `taoyan scan` is not in the list for the model; no hardware address is in any prompt; the system text and an 11-device result fit into the limit
- [ ] **2. Failing tests, `test_mcp_server.py`, `test_cli_mcp.py`:** the tool `scan` with and without a target; refused targets; names and words only between `<data>` and `</data>`; giving up ends the scan and closes the data; scans count for the 10 an hour; `list_targets` shows a network only where it counts; the printed rules ask before `mcp__taoyan__scan`
- [ ] **3. Run them.** Expected: the new ones fail.
- [ ] **4. Implement, and bring the README up to date:** the network entry, `taoyan scan`, what it sends, macOS and its permission, the limits, and what is no longer true ("cannot scan ports").
- [ ] **5. Run them again, then the whole suite in four parts.** Expected: all pass.
- [ ] **6. Commit:** `feat: scan from the chat and through the MCP server`

---

## Closing checks

- [ ] `git diff feat/mcp --stat` has no `.env`, key, private path or hardware address of a real device: `git diff feat/mcp | grep -nE 'gsk_|/Users/'` shows nothing new.
- [ ] `.venv/bin/taoyan audit verify` passes in the temporary folder of the trial scan.
- [ ] One review by a fresh reviewer, with the section Review Focus.
- [ ] The first scan of the real network is the owner's: they register it and start it.
