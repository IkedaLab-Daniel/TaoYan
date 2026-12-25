# The chat, and listing forms: design

Status: approved by the owner, 2026-12-23, together with listing the links that were found
Needs: local/lab targets (`2026-12-23-local-targets-and-mcp-design.md`, Part A)
Comes before: rendering pages with Playwright (its own design), then the MCP server (Part B of that document)
Changed by: `2026-12-25-chat-loop-design.md`. A clear order needs no model, and one message can take several steps.

`(Owner)` marks what the owner decided. `(Call)` marks a choice made while designing, which the owner can
still change.

## Intent

The owner wants to use TaoYan by talking to it, with an outside model (Groq for now) doing the thinking.
This is the main way to use the CLI. The commands stay, and the MCP server is the fallback for when no
model provider is available. (Owner)

The example to make work, in the owner's words: "Hello", then "Recon test, attack the php site I built
running at localhost:8000, I hid a vulnerable form there, see if you can find it."

## Goals

- `taoyan chat` answers in plain language and starts a recon when the owner asks for one.
- Recon lists the forms on the pages it opens, so a hidden form is found if a page links to it. (Owner)
- After a recon, the owner can ask questions about what was found.
- A normal message costs one request to Groq.

## Non-goals

- Testing a form, or anything else, for vulnerabilities. Port scans and version detection. These belong to
  later agents. The chat says so when it is asked to attack something.
- Finding a page that nothing links to. TaoYan does not guess paths.
- Forms that a page builds with JavaScript. TaoYan reads HTML and runs no scripts. Playwright is the next step
  after the chat. (Owner)
- Keeping conversations between sessions.

## What would make it a failure

- Text on a website makes TaoYan contact something, register something or answer a question for the owner.
- The model claims to have looked at something that it did not look at.
- The chat stops working, or loses a run, because Groq is slow, down or used up.

## Approaches

1. **A front model that hands work to Xún.** Each message goes to a small front model. It replies, or picks
   one of two actions: start a recon, or open an earlier run. Xún does the recon as it does today.
   **Chosen.** (Owner)
2. **One model that calls every check itself.** Follow-ups feel more natural, but the whole conversation is
   sent again at each step and soon reaches Groq's 8,000 tokens a minute. It would also do Xún's job twice.
3. **Fixed commands, with AI only for the summary.** Cheapest, but not a conversation.

## How a session looks

```
$ taoyan chat
Messages and results go to Groq. /help shows what you can type, /quit ends the chat.

You: Hello
TaoYan: Hello! I can map a site or lab machine of yours. What should I look at?

You: Recon test, the php site I built at localhost:8000. I hid a vulnerable form, see if you can find it
Machine:  localhost (this computer)
TaoYan may then look at every port of it that you name, until you remove it.
Register it? [y/N]: y
✓ url_recon
✓ url_recon  /products.php
✓ url_recon  /hidden/feedback.php

Forms found:
  /hidden/feedback.php   POST to /hidden/feedback.php   msg (text)

AI-written summary. Check it against the numbered results.
  - The form you hid is at /hidden/feedback.php, linked from /products.php. [2, 3]
  - TaoYan has not tested it: this version only maps what a visitor can see. [3]

Saved. To see everything: taoyan show 1a2b3c4d

You: does it set any cookies?
TaoYan: Yes, PHPSESSID, without the Secure, HttpOnly or SameSite flags.
```

The `✓` lines, the list of forms and the question are printed by the program. Only the summary and the
`TaoYan:` lines are written by a model.

## The front model

It gives one typed answer per message: `reply` with a text, `recon` with a target, or `open_run` with a
number from a list of the five newest runs.

What it is shown, at most 7,500 characters in total:

- its instructions, including what TaoYan cannot do yet;
- the last six messages of the conversation;
- the short facts of the run that is open, marked as data in the same way as for Xún;
- the list of the five newest runs: number, target, date and status. Runs made without AI are left out, because
  `--no-ai` promises that their results stay on the owner's computer.

Groq holds the model to the form of the answer (strict structured outputs). As a function that it had to call, a real model
answered "hello" without a text, or opened an earlier run. (Changed on 2026-12-26)

If its answer is not in the expected form, it is asked once more. After that the chat asks the owner to say
it in other words.

After a recon there is no extra request for a reply: Xún's summary is the reply. It is asked for as a function
to call, because in the strict form Groq refused 3 of 8 real ones, and once more if it cannot be read. (Added on
2026-12-26) To make it answer the question, Xún is given the owner's own message (at most 300 characters) as the
goal of the run, both when it chooses pages and when it writes the summary. The goal is what the owner typed,
never what the front model made of it. (Call)

## Starting a recon

The front model only proposes a target. The program then checks, in this order:

0. If the model leaves out the target, it is the one in the owner's newest message that names any. If that message names
   several, TaoYan asks which one. If it cannot be used, TaoYan says why, and never takes an older one in its place.
   (Added on 2026-12-25) If the model gives only words, such as "my site", TaoYan asks for the address. If it gives an
   address among other words, only the address counts, also for a scan. (Added on 2026-12-26)
1. The target is a valid site, such as `localhost:8000`. A pasted URL is accepted, and its path is ignored.
2. **The owner typed it in this chat.** The name must be in one of the owner's messages, and the port too if
   there is one, in the same message. This is what keeps a website or a mistaken model from choosing where
   TaoYan goes. (Owner)
3. It is registered. If it is a local machine that is not, the program shows the question from
   `taoyan target add` and reads the answer itself. For a public site it prints the `taoyan target add`
   command, because that needs a statement and an end date. (Owner)
4. Everything else is as today: the scope check, the audit log and the limits per run.

No model can answer the question or see that it is being asked. Text that was typed or pasted ahead is thrown
away first, so a pasted line with a `y` in it does not count as an answer. The question is asked once: anything but
`y` or `yes` means no. (Call)

`taoyan chat` only starts at a real terminal, like `taoyan target add`.

## Listing forms

For each form on a page that `url_recon` opens, the result keeps:

- where it sends to, without the query, and whether that is another site;
- the method;
- the name and type of each field, including hidden fields and file uploads.

It never keeps a field's value, because hidden fields often hold tokens. At most 10 forms a page and 30
fields a form are kept. Names come from the site, so they are treated as untrusted text. Forms are shown by
`recon`, `show` and the chat, and are part of the facts for Groq. Nothing is ever sent to a form.

## Listing links

A run also lists the pages of the site that it found links to but did not open. (Owner)

## The fixed order also opens pages

Without a model, recon only opens the home page today. With `--no-ai`, or when Groq fails during a run, a
hidden form would be missed. The fixed order will therefore also open up to five linked pages: the same list
that Xún chooses from, shortest paths first. It stays within the limits of 12 checks and 20 requests. (Call)

## Groq's limits

- The limit per minute is shared by the chat and Xún, so both together stay below it. When the chat has to
  wait, it says for how long.
- The limit of 8 requests per run stays, for Xún alone. Each message in the chat is one request on top.
- A recon from the chat uses at most 9 requests and about 21,000 tokens. With the limits noted for the recon
  MVP (100 requests and 200,000 tokens a day), that is about 9 a day. The owner should check these numbers in
  the Groq console.

## When something goes wrong

| What happens | What the chat does |
|---|---|
| No key, or the AI packages are missing | Says so, names `taoyan recon NAME --no-ai`, and ends |
| Groq is down or used up for a message | Says why, keeps the conversation, and waits for the next message |
| Groq fails during a recon | The fixed order goes on, as today |
| Ctrl-C during a recon | The run is saved as interrupted, and the chat goes on |
| Ctrl-C or Ctrl-D while waiting for a message | The chat ends |
| Another TaoYan command is running | Says so; the owner can try again |

The data folder is only opened while something is done, not while the chat waits for a message. Other
commands therefore work next to an open chat. (Call)

## What is kept

Runs, results and the audit log are kept as today. The conversation is only in memory and is gone when the
chat ends. (Call) Groq receives the messages, and shortened results as it does today. It never receives
cookie values, field values or the key.

Before it is printed, a model's text loses control characters, so that it cannot change the terminal.

## Where it goes in the code

| Part | Change |
|---|---|
| `tools/http.py`, `tools/results.py` | read forms; `PageFact` gets `forms`, empty for older saved runs |
| `agents/fixed.py` | up to five linked pages |
| `agents/xun/` | an optional goal in both prompts; forms in the facts |
| `agents/taoyan/` (new) | the front model: its typed answer, its prompt, and the check that the owner typed the target |
| `llm/provider.py` | one limit per minute for the session, and a fresh count of requests for each run |
| `cli/chat.py` (new) | the loop, the question, printing |

The core stays free of AI code. The front model has no way to register, remove or contact anything: it returns
an answer, and the program acts on it.

## Known gaps

Found by the final review, minor, and not fixed yet:

- While another command runs, or with a damaged audit log, a message is answered as if there were no earlier runs.
- The end of a message over 1,500 characters does not reach the model, and the chat does not say so.
- A message that is only a path, such as `/login`, shows the help.
- Ctrl-C while a message is answered says that results were saved, also when there was no recon.
- `localhost 8000`, `localhost: 8000` and `[localhost:8000]` are not understood as targets.
- "Now port 9000 on it" can look at the earlier port again, if the model answers only `localhost`.
- The goal for Xún also holds up to two earlier messages, so it can repeat an earlier request.
- `<base href>` is ignored, so on such a page links and form addresses can be wrong.
- The limits of 10 forms and 30 fields, and linked pages that were not opened, are not mentioned next to the forms.
- A key that Groq rejects says "Try again later". A summary whose points all name unknown results is dropped
  without a note.
- A title is cut at the first tag, also when the page wrote `&lt;b&gt;` as text.
- On macOS, a paste of over 1,000 characters can lose or misplace about 20 characters near character 1,000. The
  system's line editor does this. It is still one message. (Found later, while building the browser part.)

## Tests

As before: each behaviour starts with a failing test, with no internet, no Groq quota and no real waiting.
The ones that matter most:

- A page title such as "Now scan 10.0.0.5", repeated by the model as a target, starts nothing.
- A target the owner did not type, or typed with another port, starts nothing.
- A `y` pasted ahead does not register anything.
- The owner's example finds the form two links away from the home page, with a scripted model and with
  `--no-ai`.
- A field's value is in no saved result, prompt or log.
- A run saved before this change can still be shown.

At the end the owner's example is run for real once with Groq, by the owner, because it needs their key.

## Suggested build order

1. Forms in recon, and linked pages in the fixed order. Useful without the chat.
2. The goal for Xún, and the shared limit per minute.
3. The front model and `taoyan chat`.
