# TaoYan

A personal, authorization-aware security-testing project. The first part is Dandelion, a recon agent that maps websites,
lab machines and networks you have registered as your own and never contacts anything else.

Use it only on sites, machines and networks you own.

## Setup

Needs Python 3.15 or newer. From the project folder:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.lock
.venv/bin/pip install --no-deps -e .
cp example.env .env && chmod 600 .env
```

Get a Groq key at <https://console.groq.com/keys> and paste it after `GROQ_API_KEY=` in `.env`. Git ignores
`.env`. Never put a key in `example.env`, which is committed.

To also see forms and links that a page builds with JavaScript, install the browser part. It uses your Chrome. If
you have none, `.venv/bin/playwright install chromium` downloads a browser.

```sh
.venv/bin/pip install -r requirements-browser.lock
```

To let the Claude CLI plan a recon, see [Without Groq: the Claude CLI](#without-groq-the-claude-cli).

Commands below are written as `taoyan`. Either run `source .venv/bin/activate` first, or type
`.venv/bin/taoyan`. Run them from this folder, or set `TAOYAN_ROOT` to it: the data is in its `var/` folder.

## Chat

```sh
taoyan chat
```

Talk to it in your own words, for example:

> Recon localhost:8000, is /login CSRF protected?

> Recon test, the php site I built at localhost:8000. I hid a form there, see if you can find it.

- It maps the target you name, lists the forms it found, and answers questions about the results or earlier runs.
- One clear message is enough. A recon first opens the pages that you ask about, and the answer stands at the top of its
  summary. If an earlier run or a scan does not answer you, TaoYan goes on by itself, for at most four decisions.
- "Recon localhost:8000, but leave /reset-db alone": then nothing opens that page for the rest of the chat, no link, no
  redirect and no script. "Open /reset-db" ends that. For every recon, also outside the chat, use `Disallow` in the
  `robots.txt` of your app.
- If you name a page and it is not clear whether you want it opened, as in "/reset-db wipes everything", TaoYan asks once
  before the recon. Enter means no.
- "Only look at /login" opens the home page and `/login`. "Leave the admin area alone" has no path that TaoYan could
  close, so the model decides which pages you mean. To be certain, name the path.
- It only looks at a target that you typed yourself, with its port, in one message.
- "Scan my network and find my other MacBook" [scans your network](#scan-your-network), and so does "recon our network".
  For every port of one device, type its address.
- If a local machine or your network is not registered yet, it asks you first. A public site has to be registered
  with `taoyan target add`.
- It cannot test for vulnerabilities yet. "Attack localhost:8000" starts a recon and "attack our network" a scan, which
  only look.
- It answers in English, or in your language if you write in another one.
- Runs made with `--no-ai` or `taoyan scan` stay on your computer: the chat does not list or open them.
- The conversation is not saved. Runs and the audit log are. Ctrl-C stops a recon, and `/quit` ends the chat.

It needs internet and a Groq key. TaoYan starts a clear order, such as "recon localhost:8000" or "scan my network",
without asking Groq what to do. Any other message usually takes one request. After a scan, or after it opened an
earlier run, one more follows, to answer you or to go on. A recon itself takes up to eight, so a free plan's limit per
day allows only a few recons.

## The lab

At a terminal, `chat`, `recon`, `scan` and `show` look like a small laboratory. The chat begins like this:

```text
    ∧,,,∧✿    ┬─┬
   ( ^ω^ )    │°│      T A O Y A N   L A B
   /  v  \づ ╱ o ╲     Recon for sites, machines and networks you own.
   |__:__|  ╱▄▄▄▄▄╲

   ❋ Dandelion (･ω･) awake   ✾ Violet     (-_-) zzz   ✻ Spider Lily   (-_-) zzz
   ❁ Daisy     (･ω･) awake   ❃ Snapdragon (-_-) zzz   ❀ Forget-me-not (-_-) zzz

   Messages and results go to Groq.
   /help shows what you can ask, /quit ends the chat.

  ✿ TaoYan    (¬_¬)   You again? Fine. What do you want me to look at?
```

Each agent has the name of a flower that reminds you of its job. TaoYan, the Black Rose, talks with you: a genius who never
admits that she cares. Dandelion, who never sits still, does the recons and finds the devices in a network. Daisy counts
their open ports one by one, while a flask fills with the ports that were really tried. The others are asleep until they
are built.

- You can call them by name, as in "Daisy, scan my network". It changes nothing about what is done.
- Below an answer TaoYan may add a remark in her own color. It is never a finding, and it takes no extra request to Groq.
  What the others say comes from the lists in `src/taoyan/cli/crew.py`. You can change them there.
- `--plain` shows plain lines without characters instead, for example to copy them. A file, a pipe, a job in the
  background and a window narrower than 60 columns get plain lines without it.
- `NO_COLOR=1` keeps the lab and leaves out the colors.

## Scan your network

Register the network that your computer is in, once a week, and scan it:

```sh
taoyan target add 192.168.254.0/24
taoyan scan
```

If you do not know its numbers, `taoyan scan` tells you. It needs no internet and no key, and its results stay on
your computer.

```text
  ╭─ SPECIMEN 192.168.254.0/24 ───────────────────────────────────────────╮
  │ 192.168.254.20   Marks-MacBook.local  22   SSH OpenSSH_10.2           │
  │                                       5900 screen sharing             │
  │ 192.168.254.174  this computer        5000 AirPlay AirTunes/1005.13.5 │
  │ 192.168.254.254  router               53 DNS (usually)                │
  │                                       80 web "Home Gateway"           │
  ╰─ 3 devices ───────────────────────────────────────── filed: 1a2b3c4d ─╯
```

"Usually" means that the port is known for it, but the service did not say so. `taoyan scan` tries about 150 usual
ports of each device. `taoyan scan 192.168.254.20` tries all 65,535 of one device, which takes seconds or, if its
firewall keeps silent, up to 6 minutes. Ctrl-C ends a scan and shows what was found until then. A machine that you
registered by itself, such as `localhost` or a VM, can be scanned the same way.

- **Every device in the network has to be yours**, also phones and TVs. Do not register a network that other people
  use.
- The entry ends after 7 days and only counts at the same router, because many places use the same numbers. Without a
  router it ends the same day, and also when macOS hides the hardware address of the router from Python. TaoYan then
  cannot tell your network from another one with the same numbers, so use it only at home.
- TaoYan makes ordinary connections, asks each device for its name, reads what a service says first, and asks a silent
  one for a web page. It signs in nowhere and tries no passwords. Neither a scan nor a recon sends anything to a
  printer port, because a printer may print it.
- It works on macOS only. A machine that you registered by itself can be scanned elsewhere too.

If a device is missing:

- **macOS may keep local devices from TaoYan.** Allow it for Python and for the app that runs TaoYan in System Settings,
  Privacy & Security, Local Network.
- **It may say nothing at all**, for example a Mac whose firewall is in stealth mode. Newer versions of macOS hide such
  devices from Python. Scan it by its address: `taoyan scan 192.168.254.20`.
- **The Wi-Fi may keep its devices apart.** Look for "client isolation" in the settings of the router.
- **The device may be asleep.** Wake it up and scan again.

## Without Groq: the Claude CLI

When Groq is not available, an AI app that supports MCP can plan the recon instead. Install the package once, then
let TaoYan say how to add it. It prints the command and the permission rules with your own paths:

```sh
.venv/bin/pip install -r requirements-mcp.lock
taoyan mcp
```

Then ask Claude as you would ask in the chat. It needs no Groq key.

- Claude can list your targets, start a recon, open pages that the site links to, and show runs. It cannot register
  or remove a target. Do that in a terminal; it works while Claude is open.
- It can also scan your registered network or a device in it.
- TaoYan cannot see what you typed, so Claude names the target. With the printed rules it asks you before every
  recon and scan. TaoYan starts at most 10 of them in an hour. If you added TaoYan to Claude before it could scan, run
  `taoyan mcp` again and replace the rules.
- What Claude writes is not saved. `taoyan show` shows what the run found.

Claude can also run commands and change files on your computer, and TaoYan does not check those. Text on a website
could try to give Claude orders. TaoYan passes on only short facts and marks them as data, but do not use this while
Claude's permission questions are turned off. The rules that deny commands match their text, so they stop mistakes,
not every way around them.

## Commands

Register a site you own. TaoYan asks why you may test it, until when (at most 90 days), and for the name again:

```sh
taoyan target add my-site.example.com
```

One entry covers one exact hostname: `example.com` does not cover `www.example.com`.

An app on your own computer or in a local VM is registered once, by `localhost` or its private IP. TaoYan
asks only for a yes. The entry has no end date and covers every port. Name the port when you map it:

```sh
taoyan target add localhost
taoyan recon localhost:8000
```

| Command | What it does |
|---|---|
| `taoyan chat` | Talk to TaoYan |
| `taoyan recon my-site.example.com` | Recon, planned by Groq |
| `taoyan recon my-site.example.com --no-ai` | The same checks in a fixed order and up to five linked pages, without a model |
| `taoyan scan` | The devices in your network, and what runs on them |
| `taoyan scan 192.168.254.20` | Every open port of one device |
| `taoyan mcp` | How to use TaoYan from the Claude CLI |
| `taoyan check my-site.example.com` | Says whether TaoYan may contact it, without contacting it |
| `taoyan target list` | Every entry, including expired and removed ones |
| `taoyan target remove my-site.example.com` | Withdraws the permission |
| `taoyan runs` | Past runs |
| `taoyan show 1a2b3c4d` | One run; add `--json` for everything that was saved |
| `taoyan audit verify` | Checks that the log was not changed |

To stop a run and refuse new ones, press Ctrl-C or create the STOP file; delete it to go on:

```sh
touch var/STOP
rm var/STOP
```

If there is no key, or Groq fails or its quota is used up, `recon` goes on in the fixed order and says so.
The limits per run are 12 checks, 20 requests and 5 minutes spent in checks. A scan has 10 minutes.
When a run reaches one of its limits, it still finishes with what it has, and a note names the limit.

## What it does and does not do

Recon makes at most 20 requests per run to the site, one per second, all of them plain page views without
signing in. Every request is checked against your entries first and recorded in `var/audit.jsonl`. Other
hostnames it finds, and redirects to them, are listed but never contacted.

It shows what an app answers to any visitor: status, titles, headers, cookies, redirects and forms of the
home page, of the pages that you name in the chat, and of some pages that the site links to. The other links are listed.
It also says when an app shows Django's error page, with its code and settings, to every visitor. It does not guess pages
that nothing links to, send forms, click or test for vulnerabilities. Only a scan looks for devices and open ports.

With the browser part, a page that has scripts is also opened in a browser. That browser has no network access:
TaoYan fetches up to 40 scripts and data files per run for it, each one checked and recorded like every request,
without the pause on your own machines. Files of other sites, such as a CDN, are not loaded but named. Whatever a
page tries to send is not sent.

A run of a local machine stays on that machine and port, and a public site can never lead TaoYan to a local
machine, even a registered one. The certificate of a local machine is not checked, because lab apps sign their
own. The DNS, RDAP and crt.sh lookups are skipped there.

Others see some of this:

- **DNS, RDAP (rdap.org and the domain's registry) and crt.sh** see the name being looked up.
- **Groq** gets what you type in the chat and shortened results, also of local machines and of scans from the chat:
  names, addresses, open ports and what the services say. It never gets the values of cookies or form fields, or
  hardware addresses. Use `--no-ai` or `taoyan scan` to keep results on your computer.
- **The devices that you scan** can log the connections.
- **The company behind the AI app**, for Claude that is Anthropic, gets the same when you use the MCP server.

Pages that your `robots.txt` disallows for every visitor, or for `TaoYan` by name, are not opened. If
`robots.txt` of a public site cannot be read, only the home page is.

## If the audit log is damaged

A crash can cut off the last line of `var/audit.jsonl`. TaoYan then stops at every command and prints an `mv`
command. Run it to keep the old log under another name and go on with a new one. Your sites and past runs are
in another file and stay as they are. If nothing crashed, first find out what changed the log.

## Known limits

- The scope check covers TaoYan's own tools. A program or AI assistant that can run commands or edit files as
  you can go around it. Do not let one run `taoyan target` or change `var/`.
- A device that left a few minutes ago can still be in the list, because the system remembers it for a while.
- Whoever copies the hardware address of your router can make another network look like yours.
- The audit log shows edits, but not whether its newest records were removed.
- crt.sh is often slow or down. The check is then marked unavailable.
- A public server is registered by its hostname, never by its IP. Local machines are `localhost` and private
  addresses (`10.x`, `172.16.x` to `172.31.x`, `192.168.x`, `fc00::/7`). Names such as `myvm.local` are not
  accepted; use the IP.

## Tests

```sh
.venv/bin/pytest -q
```

The tests use no internet and no Groq quota.

## Measure the chat

Does a change to the prompts, or another model, make the chat decide better? This asks Groq what to do with 30 messages
and shows which decisions were right:

```sh
.venv/bin/python evals/chat.py
.venv/bin/python evals/chat.py --plain
.venv/bin/python evals/chat.py --no-rules --effort low
TAOYAN_LLM_MODEL=openai/gpt-oss-20b .venv/bin/python evals/chat.py
```

It judges one decision for each message, not what the chat does after it. TaoYan has her character there, as in the lab,
and each of her remarks is shown. With `--plain` it asks without the character, so you can see whether that costs right
decisions. It contacts no site and opens none of your runs. It uses your key and up to about 60,000 tokens, and takes
several minutes because of Groq's limit per minute. A difference of one or two messages can be chance. Another model has to accept a reasoning effort of `low`, `medium` or
`high`, and Groq's structured outputs (`json_schema`), as Groq's two gpt-oss models do.
