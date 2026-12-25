# The TaoYan Project

> An **authorization-aware, cloud-capable personal agentic AI security testing platform** built as a set of modular AI agents, one per phase of the security-testing process, that can run individually or be orchestrated together under a single character persona: **TaoYan**.

## Concept

TaoYan is a modular AI-powered offensive security platform designed to assess real-world applications, APIs, network services, and cloud infrastructure that the operator owns or is explicitly authorized to test.

Instead of a monolithic recon-to-report agent, TaoYan is split into independent, single-purpose AI app agents. Each owns one phase of the security-testing workflow and exposes its capabilities through its own MCP tool server.

The platform must support both local and remote targets.

A target may be:
- A localhost application or Docker-based security lab.
- A publicly accessible website or web application.
- A cloud-hosted API or backend service.
- A domain or subdomain owned by the operator.
- An explicitly authorized external IP address or network range.
- An AWS, Azure, or GCP deployment.
- An authorized third-party penetration-testing target with documented permission and defined rules of engagement.

**Local execution is an optional deployment mode, not a restriction on what TaoYan can test.**

The platform may run its agents locally, on a cloud VM, or through a remote execution worker. Its target applications and infrastructure do not need to share a machine or network with the AI platform.

## Core Principles

- **Remote-capable by design.** Agents can reach public URLs, remote hosts, APIs, and authorized cloud infrastructure.
- **Modular.** Each phase agent can operate independently through its own MCP server.
- **Composable.** TaoYan orchestrates the agents into a coordinated testing workflow.
- **Authorization-aware.** Scope is determined by ownership, explicit permission, and rules of engagement, not by whether an address is local or public.
- **Auditable.** All actions, commands, target resolutions, findings, and approval decisions are recorded.
- **Human-supervised.** Potentially disruptive or intrusive operations require explicit approval.
- **Evidence-driven.** Findings are supported by reproducible evidence, not just AI-generated claims.
- **Cloud-native.** The architecture accommodates remote execution, cloud infrastructure, persistent state, and distributed agents.

## Scope & Authorization Policy

The previous local-only restriction is removed.

TaoYan may test remote and internet-accessible targets, provided the operator has ownership or explicit authorization to assess them.

The shared Scope Validator must support:

1. Local targets.
2. Public websites and web applications.
3. Public IP addresses and explicitly authorized IP ranges.
4. Cloud-hosted environments and infrastructure.
5. Authorized external engagements with documented testing boundaries.

The scope configuration should define:

- Authorized domains, subdomains, and URLs.
- Authorized IP addresses and CIDR ranges.
- Cloud account identifiers and permitted resources.
- Target-specific testing permissions.
- Excluded third-party services and infrastructure.
- Permitted testing methods.
- Rate limits and concurrency limits.
- Engagement start and expiration times.
- Whether intrusive validation or exploitation is permitted.

The operator should be able to add a remote target such as:

    https://my-project.example.com

and configure it as an authorized assessment target without modifying the agent architecture or deploying a local copy of the application.

### Authorization and Safety Controls

- Require explicit authorization context when registering a new target.
- Validate all target-bearing actions against the configured scope.
- Resolve domains and validate their resulting IP addresses before network operations.
- Revalidate redirects, resolved destinations, and dynamically discovered hosts.
- Prevent scope expansion through discovered links, subdomains, or neighboring network addresses without approval.
- Protect the platform from SSRF, DNS rebinding, and unintended access to cloud metadata endpoints or internal networks.
- Keep destructive operations, denial-of-service testing, persistence, and unrestricted post-exploitation disabled.
- Require explicit human approval for intrusive testing and controlled exploitation.
- Maintain a complete audit trail and a kill switch for active runs.

**The validator must enforce authorization, not artificially force all testing into localhost.**

## The Cast & The Lore

The six phase-agents are fragments of TaoYan — aspects she split herself into so no single piece carries the whole weight. Each has the name of a flower that reminds you of its job, and a personality that comes from that flower.

| Agent | Name | Flower | Why this flower | Personality |
|---|---|---|---|---|
| Recon | Dandelion | ❋ | Its seeds fly everywhere | Cheerful, curious, never sits still |
| Scan & Enumeration | Daisy | ❁ | You pluck its petals one by one | Patient, counts everything |
| Vulnerability Assessment | Violet | ✾ | Small and shy, sees what others overlook | Quiet, careful, checks twice |
| Exploitation | Snapdragon | ❃ | Snap, and a dragon | Hot-headed, but waits for your yes |
| Post-Exploitation | Spider Lily | ✻ | Japan's flower of the afterlife | Calm, a little eerie |
| Reporting | Forget-me-not | ❀ | It is in the name | Gentle, remembers everything |
| Orchestrator | TaoYan, the Black Rose | ✿ | Thorns outside, but in Japan it can mean eternal love | Proud, sharp-tongued, secretly cares |

The betrayed-genius backstory and anime companion persona live in the presentation layer. The core engine remains independently testable, secure, and auditable.

## Architecture

                         ┌────────────────────────────┐
                         │      TaoYan Orchestrator  │
                         │    Persona + Planner      │
                         │    Workflow Coordinator   │
                         └──────────────┬─────────────┘
                                        │
              ┌─────────────┬───────────┼────────────┬────────────┐
              ▼             ▼           ▼            ▼            ▼
          ┌───────┐     ┌───────┐   ┌────────┐  ┌────────┐  ┌────────┐
          │ Recon │     │ Scan  │   │  Vuln  │  │Exploit │  │ Report │
          │ Agent │     │ Agent │   │ Agent  │  │ Agent  │  │ Agent  │
          └───┬───┘     └───┬───┘   └───┬────┘  └───┬────┘  └───┬────┘
              └─────────────┴───────────┴────────────┴──────────┘
                                        │
                         ┌──────────────┴──────────────┐
                         ▼              ▼              ▼
                   ┌──────────┐  ┌────────────┐  ┌────────────┐
                   │ Scope &  │  │ Findings   │  │ Knowledge  │
                   │ Policy   │  │ Store      │  │ / RAG      │
                   │ Engine   │  │            │  │            │
                   └──────────┘  └────────────┘  └────────────┘

                   ┌─────────────────────────────────┐
                   │      Execution Infrastructure  │
                   │                                 │
                   │ Local Worker | Remote Worker    │
                   │ Cloud Worker | Network Worker   │
                   └─────────────────────────────────┘

### Execution Architecture

TaoYan must separate the AI control plane from the security-testing execution plane.

**Control Plane**
- TaoYan orchestrator.
- Agent planning and reasoning.
- MCP server coordination.
- Scope and policy management.
- Findings Store.
- Knowledge/RAG.
- Web dashboard and run management.

**Execution Plane**
- Local security-tool worker.
- Remote Linux worker.
- Cloud-hosted execution worker.
- Network-capable worker with controlled outbound connectivity.

Agents request security operations through the execution layer instead of directly accessing arbitrary host resources.

The execution worker can access authorized remote targets over HTTP/HTTPS, TCP, DNS, and other explicitly permitted protocols.

Workers must support:
- Target-specific network access.
- Controlled outbound connections.
- Execution timeouts.
- Command and resource limits.
- Network isolation between unrelated engagements.
- Secure storage of credentials and temporary artifacts.
- Centralized logs and evidence collection.

A remote worker must not be allowed to access arbitrary internal networks simply because it has network connectivity.

## Shared Services

### Scope Validator / Policy Engine MCP

A central authorization and policy service.

Responsibilities:
- Validate domains, URLs, IPs, ports, and target resources.
- Enforce engagement authorization and permitted testing methods.
- Validate DNS resolution and prevent unauthorized address transitions.
- Recheck scope before every target-bearing operation.
- Enforce rate limits and operation-specific permissions.
- Track approval state.
- Block unauthorized targets regardless of which agent initiates the request.

### Execution Worker MCP

A dedicated tool execution service that enables agents to run security tools against authorized remote targets.

Responsibilities:
- Execute network and web testing tools.
- Support local and remote target connectivity.
- Return structured results.
- Capture evidence and execution logs.
- Apply timeouts and resource limits.
- Enforce scope checks before launching target-bearing operations.

### Findings Store

A shared SQLite or PostgreSQL database.

Stores:
- Engagement metadata.
- Target inventory.
- Reconnaissance results.
- Scan results.
- Vulnerability findings.
- Exploitation evidence.
- Risk ratings.
- Remediation recommendations.
- Agent execution history.

### Knowledge / RAG MCP

Indexes:
- CVE and vulnerability databases.
- Security tool documentation.
- OWASP Web Security Testing Guide.
- OWASP API Security Top 10.
- OWASP ASVS.
- Cloud security documentation.
- Prior authorized engagement findings.

## 1. Recon Agent — Dandelion

Goal: Discover and map authorized remote and local targets.

MCP tools:

| Tool | Wraps | Purpose |
|---|---|---|
| `url_recon` | httpx, custom HTTP client | Analyze reachable websites |
| `dns_lookup` | dig, dnspython | DNS records and resolution |
| `subdomain_enum` | subfinder, amass | Discover candidate subdomains |
| `host_discovery` | nmap, fping | Discover hosts in authorized network ranges |
| `network_map` | nmap | Build network inventory |
| `osint_recon` | whois, public sources | Gather public information |
| `scope_check` | Scope Validator | Confirm authorization |

OSINT and passive reconnaissance are supported against registered targets.

Active subdomain discovery and network probing require the relevant scope permissions.

## 2. Scan & Enumeration Agent — Daisy

Goal: Map reachable services, ports, application surfaces, and APIs.

MCP tools:

| Tool | Wraps | Purpose |
|---|---|---|
| `port_scan` | nmap | Authorized remote port scanning |
| `service_version` | nmap -sV | Service fingerprinting |
| `web_fingerprint` | whatweb, httpx | Technology detection |
| `dir_enum` | ffuf, gobuster | Web content discovery |
| `vhost_enum` | ffuf | Authorized virtual-host discovery |
| `api_enum` | OpenAPI parsers, HTTP clients | API endpoint mapping |
| `smb_enum` | enum4linux-ng | Authorized SMB enumeration |
| `snmp_enum` | snmpwalk | Authorized SNMP enumeration |
| `cloud_asset_enum` | Cloud provider SDKs | Inventory authorized cloud resources |

Support:
- Public web applications.
- Cloud-hosted applications.
- APIs and backend services.
- Authorized network infrastructure.

## 3. Vulnerability Assessment Agent — Violet

Goal: Identify and rank weaknesses without exploitation.

MCP tools:

| Tool | Wraps | Purpose |
|---|---|---|
| `network_vuln_scan` | Nmap NSE | Authorized network vulnerability checks |
| `web_vuln_scan` | Nikto, Nuclei | Web vulnerability detection |
| `cms_scan` | WPScan, WhatWeb | CMS assessment |
| `ssl_tls_check` | testssl.sh, sslscan | TLS and certificate analysis |
| `api_security_scan` | DAST and API testing tools | Authentication, authorization, and API weaknesses |
| `cloud_security_scan` | Prowler, ScoutSuite | Authorized cloud configuration assessment |
| `dependency_scan` | Trivy, OSV-Scanner | Dependency vulnerability detection |
| `cve_lookup` | Knowledge/RAG MCP | Identify relevant CVEs and severity |

The agent should distinguish confirmed findings from theoretical risks and false positives.

## 4. Exploitation Agent — Snapdragon

Goal: Validate whether identified vulnerabilities are practically exploitable within the authorized engagement.

MCP tools:

| Tool | Wraps | Purpose |
|---|---|---|
| `exploit_search` | SearchSploit, CVE databases | Identify relevant public PoCs |
| `controlled_exploit` | Metasploit RPC, approved PoCs | Controlled vulnerability validation |
| `web_injection_test` | SQLMap, controlled HTTP tests | Confirm injection weaknesses |
| `auth_validation` | Custom security testing | Validate authentication and authorization flaws |
| `proof_of_impact` | Custom verification scripts | Demonstrate limited, measurable impact |

Rules:
- Every operation requires scope validation.
- Intrusive operations require explicit approval.
- Prefer non-destructive proof-of-impact techniques.
- No uncontrolled exploitation, persistence, or denial-of-service testing.
- Do not extract real user data when synthetic evidence can demonstrate the issue.
- Maintain an evidence record for every confirmed vulnerability.

## 5. Post-Exploitation Agent — Spider Lily

Goal: Assess impact after a controlled, authorized compromise.

MCP tools:

| Tool | Wraps | Purpose |
|---|---|---|
| `session_manager` | Metasploit sessions | Manage approved testing sessions |
| `privesc_check` | LinPEAS, WinPEAS | Assess privilege escalation opportunities |
| `cloud_identity_audit` | Cloud SDKs | Assess identity and permission exposure |
| `loot_collector` | Controlled scripts | Collect minimal proof artifacts |
| `impact_analyzer` | Custom analysis | Determine security impact |

Rules:
- No unrestricted persistence.
- No uncontrolled lateral movement.
- No mass credential collection.
- No destructive changes.
- No actions outside the authorized engagement.
- Any elevated or intrusive activity requires explicit approval.

## 6. Reporting Agent — Forget-me-not

Goal: Transform findings and evidence into professional security deliverables.

MCP tools:

| Tool | Purpose |
|---|---|
| `severity_scorer` | CVSS and risk scoring |
| `report_builder` | Structured findings to PDF |
| `evidence_formatter` | Screenshots, logs, and proof artifacts |
| `remediation_generator` | Technical mitigation recommendations |
| `video_script_generator` | Narrated security assessment summary |
| `chat_context_export` | Make findings queryable in post-run chat |

Outputs:
- Professional penetration-testing report.
- Executive summary.
- Technical findings with severity.
- Reproduction steps.
- Evidence and impact.
- Remediation guidance.
- Asset inventory.
- Testing activity log.

## 7. TaoYan Orchestrator — the Black Rose

Goal: Reassemble the six fragments into a single agentic security testing experience.

The orchestrator should:
- Accept a registered target or engagement.
- Read scope and authorization rules.
- Build a testing plan.
- Select the relevant phase agents.
- Execute authorized operations.
- Track findings and evidence.
- Ask for approval when necessary.
- Reassess discovered vulnerabilities.
- Produce the final report.

Example interaction:

Operator:

"Assess my recruitment.mabalacat.site deployment. Check its public attack surface, enumerate reachable endpoints, inspect its security posture, and report potential vulnerabilities. Do not modify production data."

TaoYan:
1. Loads the registered target and scope.
2. Performs reconnaissance.
3. Maps the web application and APIs.
4. Identifies security weaknesses.
5. Validates non-destructive findings.
6. Requests approval for intrusive validation if needed.
7. Produces a structured report.

The target is assessed remotely; no local copy of the production application is required.

## Models

The model layer must be configurable independently of the security-tool execution layer.

Supported inference:
- Ollama.
- vLLM.
- OpenAI-compatible APIs.
- Azure (not ready for now)
- Other configurable model providers.

Potential models:
- Qwen3-Coder for planning and tool orchestration.
- Security-oriented models for vulnerability analysis.
- General reasoning models for report generation and complex findings.

Requirements:
- Reliable structured tool calls.
- Agent-specific model configuration.
- Configurable reasoning and token limits.
- Tool permissions enforced outside the model.
- Model outputs must never directly bypass the policy engine.

## Interface

Long-term goal: a web dashboard for TaoYan.

Features:
- Register targets and engagements.
- Configure authorization and scope.
- Start independent agents.
- Launch full orchestrated assessments.
- Monitor execution in real time.
- Approve or deny intrusive operations.
- Review findings and evidence.
- Export reports.
- Chat with TaoYan about completed assessments.

The dashboard is a control interface, not an unrestricted public proxy into the operator's network.

## Roadmap

1. Build the Scope Validator and authorization-aware target registry.
2. Build the Execution Worker MCP with remote HTTP and network capabilities.
3. Build Dandelion — Recon Agent.
4. Build Daisy — Scanning & Enumeration Agent.
5. Build Violet — Vulnerability Assessment Agent.
6. Build Forget-me-not — Reporting Agent.
7. Add cloud security and API assessment capabilities.
8. Build the controlled agents Snapdragon and Spider Lily.
9. Build TaoYan orchestration and agent hand-offs.
10. Develop the web dashboard and remote worker management.

## Stack

- Language: Python.
- Agent/MCP layer: Modular MCP servers.
- Inference: Ollama / vLLM / configurable external model APIs.
- Execution: Local worker + remote Linux/cloud workers.
- State: SQLite initially, PostgreSQL for multi-worker deployment.
- Knowledge: RAG over security documentation, CVEs, and prior findings.
- Web interface: React / Next.js.
- Cloud deployment: Configurable AWS, Azure, or GCP infrastructure.

## Final Design Philosophy

TaoYan is not a localhost-only cybersecurity sandbox.

It is a personal, authorization-aware AI offensive security platform that can assess real applications and infrastructure over the internet.

**Local labs are one supported target environment among many, not the boundaries of the platform.**
