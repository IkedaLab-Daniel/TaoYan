# Pages that stay closed: implementation plan

**Goal:** A page that the owner tells TaoYan to leave alone gets no request, whatever leads to it.

**Spec:** `docs/superpowers/specs/2026-12-25-closed-pages-design.md`

**Method:** each task inline, its tests first and seen failing, one commit per task, then a review and one pass of fixes.

## Global constraints

- No attribution lines in commits. No test and no trial contacts another device, the internet or Groq.
- Never run `taoyan target add` in the owner's folder, and never read or print `.env`.
- The model never registers, removes or contacts anything, and never answers a `[y/N]` question.
- Only GET. Every request goes through the gate and is in the audit log. Nothing outside `tools/` opens a connection.
- At most 4,500 characters for a step of Xún.
- `[y/N]` questions are printed the same in both looks, and never while something moves.
- Which pages count as asked for changes only where the spec names it, or where a clear message would lead to a needless
  question.

## Review focus

- Words that exclude a page and are read as a wish to open it, also in a list, after a comma or in another sentence.
- Clear messages that lead to a needless question.
- Spellings of an address that get past the comparison: encoded, dots, double slashes, case, another folder.
- Ways to a page that are no link: redirects, scripts, `location = `, the sitemap, `robots.txt` itself.
- A wish that gets lost: an older message, another target, a failure of Groq, Ctrl-C at the question.

## Tasks

- [x] **1. The scope check.** `scope/left_alone.py`: `LeftAlone(paths=(), but=())` with `covers(url) -> bool`; `*` stands for
  anything but a slash. `Site.left_alone`, which does not count when sites are compared. `Reason.left_alone`, and the refusal
  in `Gate.authorize_request`. Tests: `test_left_alone.py`, `test_gate.py`.
- [x] **2. The run.** `Core.start_run(hostname, planner, left_alone=LeftAlone())`; these pages are in no list of pages that
  can be opened; `allow_page` says why; a well-known file that is left alone counts as unread. `show` says why a redirect was
  not followed. Tests: `test_run.py`, `test_http.py`, `test_rendering.py`.
- [x] **3. A file of its own for the page rules.** `agents/taoyan/pages.py`, moved out of `orders.py`. Nothing else changes.
- [x] **4. What the words mean.** `wishes.wishes(messages, site, opened=(), answers=(), replies=()) -> Wishes` with `asked`,
  `left_alone`, `unclear`, `limits`, `only`. A clear exclusion no longer keeps `orders.order` from starting a recon. Tests:
  `test_pages.py`, `test_orders.py`.
- [x] **5. The planners.** `run_fixed(…, pages=True)`, `run_xun(…, limits=(), only=False)`, the prompt. Tests:
  `test_fixed.py`, `test_xun.py`, `test_prompts.py`.
- [x] **6. The chat.** The question, its memory, the notes, and when `--no-ai` is suggested. Tests: `test_cli_chat.py`,
  `test_cli_recon.py`.
- [x] **7.** README, the known gap in the design of the chat loop, fresh phrasings, the whole suite, the review, the fixes, the
  whole suite again.
