# How the chat decides: design

Status: approved by the owner, 2026-12-25
Builds on: the chat (`2026-12-23-chat-design.md`) and the lab look

`(Owner)` marks what the owner decided. `(Call)` marks a choice made while designing, which the owner can still change.

## Intent

One clear message should be enough. (Owner) The owner typed "recon localhost:8000, is /login CSRF protected?". The chat
opened an old run, saw that `/login` was not in it, and only offered a recon, so the owner had to ask again. The reason
was in the program: after an old run was opened, a reply was the only thing it accepted.

## Goals

- A clear order starts at once, without asking the model.
- For everything else, the chat can take several steps for one message, and decides after each what is still missing.
- A page that the owner names is opened, or TaoYan says why not. The program checks that, not the model.
- The answer comes first, in the first words.
- The owner can measure whether a change or another model makes the decisions better.

## Non-goals

- Several agents that plan together, and testing for vulnerabilities. Those are later phases.
- Guessing paths. A path that the owner typed is not a guess.

## What would make it a failure

- TaoYan contacts something that the owner did not type or register, or scans without being asked.
- A message uses up Groq's limits because the chat goes round in circles.
- An order that was not meant as one starts something.

## Approaches

1. **ReAct alone.** The model decides after each result what to do next. Flexible, but each step is a request, and a clear
   order depends on the model's mood.
2. **Plan first, then run.** Good for long tasks with known steps. Here the first result usually changes the plan.
3. **The model reviews its own answer.** Twice the requests, and it often approves its own mistakes.
4. **A mix.** Rules for clear orders, a small loop for the rest, and a check by the program. **Chosen.** (Owner)

## Rules for clear orders

The program starts a recon or scan itself if a message begins with the order (after words such as "please", "hi" or "run
a") and leaves no doubt:

| Message | What starts |
|---|---|
| `recon localhost:8000, is /login CSRF protected?` | a recon of `localhost:8000` |
| `run a recon on http://localhost:8000/login` | a recon of `localhost:8000` |
| `scan 192.168.64.5` | a scan of that machine |
| `scan my network and find my other MacBook` | a scan of the network |

The model decides as before if the message names no target or several, talks about something that was done before ("what
did the recon of localhost:8000 find?"), or could mean both: a machine without a port can be meant for a recon or a scan,
and "scan" with a port or a URL can mean a recon. (Call) Being unsure is safe: then the model is asked, as today.

An order goes through the same checks as a choice of the model: typed by the owner, registered or asked about, the scope
check, the audit log.

## The loop

For one message, the model decides up to four times. (Owner) Each time it first writes down what the owner wants and what
the results do not show yet, and then chooses one of the actions of today: reply, recon, scan or open an earlier run.

- After an earlier run was opened, and after a scan, it decides again.
- A recon ends the turn, because the summary of Xún is the answer. Only if the same message also asks for a scan, or names
  another target that nothing was done with, the model decides again. (Call)
- The same step is not done twice for one message. The fourth decision can only be a reply.
- If a later step is not possible, for example because the owner did not type that address, the model is told why and
  replies.
- When an earlier run is opened, the screen says so. After that, the word "scan" in the message is no order for another
  scan: "what did the last scan find?" The owner is asked first.
- Nothing else changes: the model cannot choose a target that the owner did not type, answer a question for the owner,
  or start a scan that the message did not ask for.

## The check by the program

The paths in the owner's message, such as `/login`, are the pages that were asked for. If the message names neither a path
nor a target, as in "yes, do that", those of the message before it count. A path that follows
"not" or "except" in the same sentence does not count. At most three.

- **In a recon** these pages are opened right after the home page, without asking the model. A page that nothing links to
  is opened too, because the owner typed it. (Call) `robots.txt` counts as for every other page. If a page is not opened,
  the run has a note with the reason.
- **Before a reply**, the program looks whether the results show the pages of the message. If not, it sends the model back
  once, with the names of the missing pages. If no better answer comes, for example because Groq fails, the first one is
  shown.
- Xún finishes as soon as the results answer the question, instead of opening every other page too.

## The answer first

A reply, and the first point of a summary, begin with the answer: "/login carries a CSRF token; whether the server checks
it was not tested." In the chat, the summary stands above the list of forms.

## Django's error page

With `DEBUG = True`, Django answers an error with a page that shows code and settings to every visitor. TaoYan recognises
it and says so. The form on it that shares the error on dpaste.com belongs to Django, so it is not listed as a form of the
site. Only Django for now. (Call)

## Thinking and limits

The chat's decisions use reasoning effort `medium`, with 1,500 tokens for thinking and answer. Xún stays at `low`: it
chooses from a list. (Call) One decision counts as up to 4,000 of the 8,000 tokens a minute, so a message that needs
several can wait for the next minute. The screen says so, as before. A clear order costs one decision less than before.

## Measuring

`evals/chat.py` has 20 messages as the owner types them, each with the right step, and for questions about results also
words of which the answer must have one. It asks Groq and prints what was right. It contacts no site and
opens no data of TaoYan. The owner starts it, because it uses their key and up to 50,000 tokens of the 200,000 a day.
Options: the reasoning effort, and to leave out the rules. `TAOYAN_LLM_MODEL` tries another model.

## Where it goes in the code

| Part | Change |
|---|---|
| `agents/taoyan/orders.py` (new) | which message is a clear order, and which pages it asks for |
| `agents/taoyan/steps.py` (new) | what a choice of the model does, or why it is not possible, for the chat and the measurement |
| `agents/taoyan/front.py` | two fields before the choice, what the model is told in later steps |
| `cli/session.py` | the loop and the check before a reply |
| `agents/xun/` | the pages that were asked for come first; finish when the question is answered |
| `tools/run.py`, `tools/http.py` | whether a page that the owner typed may be opened; Django's error page |
| `llm/provider.py` | the reasoning effort |
| `evals/chat.py` (new) | the measurement |

## Tests

As before: a failing test first, no internet, no Groq. The ones that matter most:

- The owner's message starts the recon with no decision of the model, and `/login` is the second page that is opened.
- After an old run was opened, a recon is possible in the same turn.
- Questions about earlier runs, messages with two targets and "do not recon" start nothing by rule.
- A page title that names another target starts nothing, also in later steps.
- The loop ends after four decisions, whatever the model says.
- A path that `robots.txt` forbids is not opened, also if the owner typed it, and the note says why.
