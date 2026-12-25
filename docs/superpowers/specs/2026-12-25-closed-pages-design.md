# Pages that stay closed: design

Status: the owner asked for the design and the build in one go, 2026-12-25
Builds on: how the chat decides (`2026-12-25-chat-loop-design.md`)

`(Owner)` marks what the owner decided. `(Call)` marks a choice made while designing, which the owner can still change.

## Intent

"Recon localhost:8000 but leave /reset-db alone" has to mean that `/reset-db` is not opened. (Owner) Until now it only kept
TaoYan from opening the page because it was named. If the site linked to it, Xún could still choose it, and without a
model it was one of up to five linked pages that are opened in order. One GET can be enough to do harm on such a page.

## Goals

- A page that the owner tells TaoYan to leave alone gets no request: not as a link, not as a redirect, not from a script.
- The program enforces that. No model has to remember it.
- A page that the owner names is opened only if their words clearly ask for it, or if they say yes.
- The owner sees which pages stayed closed, and can open one with one message.

## Non-goals

- An option of `taoyan recon`, and the MCP server. The first knows no wishes, and the second opens only pages that its
  client names. For a page that has to stay closed always, `Disallow` in the app's own `robots.txt` counts everywhere.
- Remembering a wish after the chat has ended.
- Rules for other languages than English. There, TaoYan asks.

## What would make it a failure

- A page that the owner excluded is requested, whatever way leads to it.
- TaoYan asks about pages although the message was clear.
- The owner cannot see that a page was left out, and believes it was looked at.

## Approaches

1. **Tell the model.** One sentence in Xún's prompt. A model can overlook it, and the fixed order that takes over when Groq
   fails does not read it.
2. **Leave the page out of the list that the model chooses from.** Certain for links. A redirect or a script of another
   page still leads there.
3. **The scope check refuses it**, as it refuses other sites, and the page is left out of the list too. Every request goes
   through that one place and is recorded there. **Chosen.** (Call)

For a page that is named but neither clearly asked for nor clearly excluded, such as "/reset-db wipes everything":

1. **Leave it to Xún**, as until now. Then a warning that no rule knows opens the page.
2. **Keep it closed without a word.** Safe, but an owner who wanted it has to write a second message.
3. **Ask once, before the recon starts.** One key, and Enter is safe. **Chosen.** (Call)

## What the owner's words mean

| Words | Meaning |
|---|---|
| "is /login CSRF protected?", "check /login", "I hid a form on /login", "I fixed /login, recon again" | **asked for**: opened first, as until now |
| "leave /reset-db alone", "don't open /a, /b or /c", "skip /x", "everything except /x", "/x is off limits" | **left alone** |
| anything else that names a page: "/reset-db wipes everything", "open /x later", "/admin must not be public" | TaoYan asks once |

- Both lists hold what is accepted. Words that nobody thought of lead to the question, never to the page.
- The question comes after the one about registering, before anything is contacted:
  `Not sure about /reset-db. Open it too? [y/N]`. It is one question for all such pages. Enter means no, and then they are
  left alone. A no does not stop the recon.
- The question is not asked again for the same words, and not about a page that the owner asked for before, unless the new
  words sound like a limit. It is asked about a page that a recon found by itself: that may have done harm already, and no
  rule knows every word for it.
- Left alone counts for the whole chat, until the owner clearly orders the page: "open /reset-db". A question about it, such
  as "what is on /reset-db?", does not open it. If that very message leads to a recon, TaoYan asks first. (Call)
- If one message asks for a page and excludes it too, it is left alone.
- An order with a clear exclusion, such as "recon localhost:8000 but leave /reset-db alone", starts at once. The model has
  nothing to decide there.
- "Only look at /login", or "nothing else" with a page, mean that the recon opens the home page and the pages that were asked
  for, and no others. This counts for that recon, not for the whole chat. "Recon localhost:8000, nothing else" is a recon as
  always. (Call)
- A caution such as "don't break anything" or "don't submit the form" is about what is done on a page, not about which pages
  are opened. TaoYan does none of that anyway, and Xún gets the words. So a page that is asked for is opened without a
  question, unless its name sounds as if it does something, such as `/delete-user`. (Call)
- In a pasted text, clear exclusions count, and pages near words that sound like a limit are asked about. All other paths in
  it, such as those of a log, mean nothing.
- `reset.php` without a slash counts as `/reset.php`.

### `it`, and answers to TaoYan

- "Leave it alone" means the pages that TaoYan spoke of right before, or else the one that the owner named last.
- "Check it" and "look at it again" are about the site, unless the same message names a page. "Open it" can be about a page
  that is left alone, so it leads to the question.
- TaoYan's words come from a model, and a site can influence that. So an answer to them can close a page or lead to the
  question, but never open one: after "Shall I open /reset-db?", a no leaves it alone, "it wipes the db" and "later" lead to
  the question, and so does a yes if the page was left alone before. (Call)

## Which addresses belong to a page

The owner writes `/reset-db`. The site can link to it in many ways, so these are left alone too: `/Reset-DB/`,
`/reset%2Ddb?now=1`, `/reset-db.php`, everything below it, such as `/reset-db/confirm`, and the same name in a folder, such as
`/shop/reset-db`. Not `/reset-dbx` or `/reset-db-help`. (Call)

- `/users/{id}/delete`, `/users/*/delete` and `/admin/*` mean every page of that form.
- A page that was asked for wins over what contains it: "leave /admin alone but check /admin/login" opens `/admin/login`, and
  nothing else in `/admin`.
- When in doubt, rather more is left alone than less, and the report names it.

## What is enforced where

- `Core.start_run` gets the pages, and they belong to the run's site from then on. So whatever asks for a request carries
  them, and no caller can forget them.
- `Gate.authorize_request` refuses them with the new reason `left_alone`. That covers redirects and the files that a page in
  the browser asks for. The refusal is in the audit log like every other.
- They are not in the list of linked pages that Xún, or the fixed order, can choose from. So no check is wasted on them.

## An area without a path

"Leave the admin area alone" names no page, so the program cannot enforce it. Xún gets these sentences of the whole chat in
its prompt and is told not to choose such a page. If Groq fails during the recon, no linked page is opened by itself, because
the fixed order cannot read. For certainty, the owner names the path. (Call)

When the chat gets no answer from Groq, it suggests `taoyan recon NAME --no-ai`. That command does not know the owner's
wishes, so it is not suggested once the owner limited anything.

## What the owner sees

- The run's note: `left alone, as you asked: /reset-db`. If the site has other addresses for it: `(also /shop/reset-db)`.
- A redirect: `redirects to /reset-db (not followed: you asked to leave it alone)`.
- The chat remembers it, so that the front model can say why a page is missing from the results.

## Where it goes in the code

| Part | Change |
|---|---|
| `scope/left_alone.py` (new) | which addresses belong to a page |
| `scope/site.py`, `scope/gate.py`, `scope/models.py` | the run's site knows them, the gate refuses them |
| `tools/run.py`, `tools/http.py` | `start_run` takes them; they are no linked pages that can be opened |
| `agents/taoyan/pages.py` (new) | reads one message: what it says about each page. The rules were in `orders.py` before |
| `agents/taoyan/exclusions.py`, `agents/taoyan/asking.py` (new) | which words leave a page alone, and which ask for one |
| `agents/taoyan/wishes.py` (new) | what all messages of the chat mean together |
| `agents/fixed.py`, `agents/xun/` | "nothing else", and limits without a path |
| `cli/session.py`, `cli/recon.py`, `cli/show.py` | the question, the memory of the chat, the notes |

## Tests

As before: a failing test first, no internet, no Groq. The ones that matter most:

- The site links to an excluded page, redirects to it, and a script asks for it. The server sees no request for it, in a
  run with a model, in the fixed order, and when Groq fails halfway.
- Every spelling above, and those that must stay open.
- Each way to exclude a page in the tests of the chat's rules leads to "left alone" or to the question, never to nothing.
- A list of clear messages leads to no question, also with a caution in them.
- No, Enter and Ctrl-C at the question. A later order opens the page, a later question does not.

## Known gaps

- If an app does the same under an address of another name, only the owner can know that.
- The home page itself cannot be left alone. Every recon begins with it.
- A page that the owner asked for stays open in that chat until their words clearly take that back or sound like a limit.
  A warning in words that no rule knows does not close it.
- An area without a path is up to the model.
- The rules know English. In other languages every named page leads to the question.
