# Opening pages in a browser: design

Status: approved by the owner, 2026-12-23
Needs: the chat with form listing (`2026-12-23-chat-design.md`)
Comes before: the MCP server (Part B of `2026-12-23-local-targets-and-mcp-design.md`)

`(Owner)` marks what the owner decided. `(Call)` marks a choice made while designing or building, which the
owner can still change.

## Intent

Recon reads the HTML that a server sends. A page that builds its forms and links with JavaScript looks empty to
it. TaoYan should see what a visitor's browser shows, so that a hidden form in such an app is found too. (Owner)

## Goals

- Forms and links that a page builds when it loads are listed like all others.
- Nothing but TaoYan's own, checked and logged requests reaches any machine, whatever a page tries.
- A site without JavaScript costs no extra request and no extra time.

## Non-goals

- Clicking, typing, signing in or sending a form. A form that only appears after a click stays hidden. (Owner)
- Screenshots, and testing for vulnerabilities.
- Files from other sites, such as a library from a CDN. The result names the sites instead.

## What would make it a failure

- The browser contacts something itself, or a page makes TaoYan send something other than a plain GET.
- A page starts another program, such as the mail program.
- A page that never stops, or a crash, loses the run or leaves a browser running.
- TaoYan stops working for someone who does not install the browser part.

## Approaches

1. **A browser without network access that TaoYan feeds.** TaoYan fetches each file through its scope check, and
   the browser only runs what it is given. **Chosen.** (Owner)
2. **A browser with network access and a filter in front of it.** Simpler and faster, but the prototype showed
   that the filter misses things: speculative page loads, raw connections and WebRTC packets. The browser also
   follows redirects without asking again.
3. **Reading the JavaScript without running it.** No browser needed, but it finds little in a bundled app.

The prototype (Playwright 1.66.1, Chrome 159, Python 3.15) tried over 30 ways out of a page. With approach 1
none reached a server. The final review found two more ways, which are closed now: a `mailto:` address opened the
mail program, and WebRTC looked up names by asking the local network. A small React app needed 12 files from its development server and 2 when built.

## How it works

`url_recon` opens a page as before. If the answer is an HTML page of this site with status 2xx that contains a
script, the page is then opened in the browser. (Owner: only pages with scripts.) After the first check that is
the home page, on the scheme that answers. `robots.txt` has been read by then.

The browser runs in a process of its own. That process is not told where TaoYan's data is and does not get the
Groq key. It can only ask the main process for a file, and gets an answer or a refusal. (Call)

| The page asks for | Answer |
|---|---|
| itself, the first time | the page that was already fetched |
| a script, or data by a GET, of this site and port, also when it is loaded early or by a worker | fetched like every request: scope check, log, limits |
| the same file again in this run | the copy from before, without a new request |
| a stylesheet | an empty one: some apps do not start if it fails |
| a picture, font, video, frame, event stream or WebSocket | refused, not needed |
| anything that is not a GET | refused and counted |
| a file of another site, machine or port | refused; the site is named in the result |
| a file that `robots.txt` disallows | refused and counted |
| another page, by moving away | refused, so the page stays as it is. A page of this site is added to the links |
| an address for another program, such as `mailto:`, or a new window | refused |

The page is read when it is loaded and has asked for nothing for half a second, at the earliest after one
second. (Call) What the browser shows then goes through the same reader as every page: forms, links and the
title, never the value of a field. The page itself is not kept.

A form that was not in the HTML from the server, or that a script changed, is marked "built by a script". A
browser moves the fields of a form that starts inside a table out of it, so the same form with fewer fields is
not listed again.

If `robots.txt` cannot be read, the home page is still opened, but gets no files. (Call)

## Sealing

Interception answers every request the page makes. The browser is also started so that it cannot reach a
network by itself: a proxy that does not exist, for local addresses too, no name lookups, also none in the local
network, no direct WebRTC and no QUIC. Its own sandbox is on, it has an empty profile, and both are gone after
each page.

An address such as `mailto:` makes no request, so interception never sees it. The page therefore gets a second
content policy, which stops frames and windows, and a script of ours stops the page itself.

The process also ends the browser and deletes its folder when TaoYan is gone, for example because the terminal
was closed.

## Limits

- Up to 40 page files per run, on top of the 20 requests. (Owner) The scope check still sees each one.
- No pause between those files on the owner's own machines. On public sites one request per second stays. (Owner)
- A file may have 5 MB; a page still 1 MB. (Call) Development servers send large scripts.
- A page gets 15 seconds in the browser, without the time for fetching. Then the process is ended. (Call)
- The limit of five minutes for a run includes all of it.

## When something goes wrong

| What happens | What TaoYan does |
|---|---|
| The browser part or Chrome is not installed | Recon works as before, and says once how to install it |
| A page never stops or the browser crashes | The process and its browser are ended. The page keeps what its HTML showed, with a note |
| The limit of files is reached, or a file fails | The browser goes on without it. The result says how many are missing |
| A STOP file, or the target is no longer active | The browser is ended when the page asks for its next new file, and so is the run |
| Ctrl-C | The browser is ended, its folder is deleted, and the run is saved as interrupted |
| TaoYan is killed, or its terminal is closed | The browser ends within seconds, and its folder is deleted |

## Known gaps

Forms that appear only after a click, or more than about a second after loading, are not found. Neither are
those in a frame or a shadow DOM, or in an app that must send a POST to start.

Found by the final review, minor, and not fixed yet:

- After a STOP file, a page that asks for no new file is still shown for up to 10 seconds. Nothing is requested.
- One page can use most of the five minutes: the time for fetching has no limit per page.
- If the server sent 10 forms, one that a script built is not listed.
- A page of over 2,000,000 characters is cut without a note, for example by very large styles.
- "With N of its files" counts a file again each time the page asks for it.
- A page that asks for thousands of files writes a record for each one, also after the limit.
- The result says that a page's scripts did not run, also when they ran but did not finish in time.
- A page that goes back in its history empties itself, and what its scripts built is lost.

## Installing

Optional: `playwright` as the extra `browser`. (Owner) It uses the installed Chrome. If there is none,
`playwright install chromium` downloads one.

## Where it goes in the code

| Part | Change |
|---|---|
| `scope/budget.py` | a count of its own for page files, with the same time limit |
| `tools/site_client.py` | page files: their size limit, and no pause on the owner's own machines |
| `tools/browser_process.py` (new) | the browser: the only file that imports Playwright |
| `tools/browser.py` (new) | starts that process, answers its questions and ends it |
| `tools/browser_folder.py` (new) | the browser's temporary folder, which both processes can delete |
| `tools/rendering.py` (new) | the table above: which file a page gets |
| `tools/http.py`, `tools/results.py` | opens the page, adds what it finds, and `PageFact.browser` |
| `cli/show.py`, `cli/session.py`, `agents/facts.py` | show it |

## Tests

As before: no internet, no Groq quota. The rules in the table are tested without a browser. The seal, the end of
a page that never stops and a form built by a script are tested with the installed Chrome, and skipped where
there is none.
