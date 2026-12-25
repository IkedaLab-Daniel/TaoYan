# The flower crew: implementation plan

**Goal:** Each agent has the name of a flower and a personality: TaoYan's through the model, the others' with fixed lines.

**Spec:** `docs/superpowers/specs/2026-12-26-flower-crew-design.md`

**Architecture:** `cli/crew.py` holds the characters: names, colors, faces, fixed lines, and what the model is told about
TaoYan. The lab look says the fixed lines when something really begins or ends. It also gives the text about TaoYan to the
front model, whose answer then has a field for one remark. The plain look does neither.

**Tech stack:** Python 3.15, rich 15, Pydantic 2, pytest, as before. Nothing new is installed.

**Method:** each task inline, its tests first and seen failing, one commit per task. Then a review of the whole branch, one
pass of fixes, and the whole suite again.

**Base:** `main` with the strict form for the chat's decisions, `Model.ask(system, user, schema, max_output, strict=False)`.

## Global constraints

- No attribution lines in commits. No test and no trial contacts another device, the internet or Groq.
- Never run `taoyan target add` in the owner's folder, and never read or print `.env`.
- With `--plain`, a pipe or a narrow window, neither the output nor a request changes by one character.
- Findings, `[y/N]` questions, errors, refusals, notes, `/help`, the summary and the moving line stay plain.
- A fixed line has no digit, no `/`, no name of a target and no result, and fits in 58 cells.
- No request to Groq more than before. At most 7,500 characters for the chat's request, 800 of them for the character.
- What the model wrote never gets into the fixed part of a request.
- Text from sites, devices and models goes into `rich.text.Text` only. Only `cli/look.py` and `cli/lab.py` import `rich`, and
  `agents/` does not import `cli/`.
- Flowers and faces: one cell for each character, also in Asian settings for the flowers. No emoji.

## Review focus

- Someone speaks too early or out of place: the scope check refuses, the network is found but not scanned, a device fails, a
  limit is reached, Ctrl-C.
- A remark that looks like a finding, is there twice, stands below a question, or changes what the next "yes" means.
- The largest request, with a long talk, twelve results, the character and three remarks.
- A name that is no call: `daisy.local`, `daisy:8000`, "Daisy is my server".
- Windows of 60 to 80 columns, one that is made smaller, and `NO_COLOR`.

## Tasks

- [x] **1. Names by job.** `agents/xun/` becomes `agents/recon/`, `run_xun` `run_recon`, `XunState` `ReconState`,
  `XunOutcome` `ReconOutcome`, `test_xun.py` `test_recon_agent.py`. Nothing else changes: the same number of tests passes, and
  `grep -rniE "xun|xún"` finds nothing in `src`, `tests` and `evals` apart from what task 2 changes.
- [x] **2. Who they are.** `crew.Member(flower, name, color, calm, glad, trouble, works)`; `TAOYAN`, `DANDELION`, `DAISY`,
  `CREW`. In `lab.py` the label is `✿ TaoYan    `, still 22 cells with the face; TaoYan has her flower at the ear; the crew
  stands in three columns from 79 cells on, else in two. Colors: 169, 136, 35. Tests, `test_lab.py`:
  - the seven names in their order; each flower is one cell, different, and not ambiguous in width
    (`unicodedata.east_asian_width` is `N`);
  - the boot-up at 60, 78, 79, 80 and 200 columns: no line is too wide, two rows from 79 on and three below;
  - no Chinese character on the screen, and none in the README; the README shows the boot-up exactly as it is drawn.
- [x] **3. The fixed lines.** `crew.Says(face: str, lines: tuple[str, ...])`, `Member.begins` and `Member.ends: Says | None`.
  `Lab(console, sleep=time.sleep, choose=random.choice)`; `Lab.speak(who, says) -> str` gives `choose` all lines but the last
  one that was said. `Look.returned(run, complete)` is called by `perform` after `look.asked`. Tests, `test_lab.py`,
  `test_cli_recon.py`, `test_cli_scan.py`:
  - each line keeps the constraints above, and those of `ends` of Dandelion and Daisy ask nothing;
  - never the same twice in a row, in 200 draws with the real `random.choice`;
  - a recon: Dandelion before the first result, and after the number of requests, if it is complete and a page was opened;
    nothing at the end if it was stopped or no page answered;
  - one device: Daisy at both ends. A network: Dandelion, then Daisy at both ends. No device in it: only Dandelion. The search
    or a device was refused or failed: nothing at the end, and nobody begins what does not follow;
  - with the real core: refused by the scope check, nobody says anything; `show` has no line.
- [x] **4. The character in the request.** `front.py`: `class InCharacter(Move)` with `remark: str | None` as its last field;
  `Chat.remarks: dict[int, str]`, by the place of the answer in `messages`; `front_prompt(…, hint="", character="")`;
  `decide(…, hint="", character="")`; `remark_of(move, chat) -> str`, which is empty if the remark breaks a rule. A remark
  is shown to the model as a line of its own below its answer: `TaoYan's remark: …`. Tests, `test_front.py`:
  - without a character the request and the form are the same as before;
  - with one, it ends the fixed part, and `remark` is the last field, also in the form that Groq gets (`test_provider.py`);
  - the last three remarks, each below its answer, never in the fixed part, and not in `Chat.replies()`;
  - the largest request is within 7,500 and names all twelve results; earlier messages are only shortened if less than 1,000
    characters are left for results;
  - each rule of the remark: two lines, 91 characters, a digit, a `/`, other letters, said before, part of the answer, below a
    question; and good ones, also with a question of their own.
- [x] **5. The chat.** `Look.character: str` (`""`, in the lab `crew.CHARACTER`), `Look.welcome() -> str` (the greeting, `""`
  if plain), `Look.bye()`, `Look.say(lines, sorry=False, remark="")`; `Session(model, look, greeting="")`. The greeting is the
  first message of the conversation. Tests, `test_lab.py`, `test_cli_chat.py`:
  - the remark has its own lines in TaoYan's color below the answer, also in a narrow window, and nothing in it is markup;
  - a chat in the lab look: greeting, answer with remark, farewell after `/quit` and `/exit`, none at the end of input;
  - the model is asked as often as in a plain chat, and sees the greeting and the remark;
  - "yes" after a remark that asks something opens the same pages as without it;
  - a plain chat asks for `Move` without a character, and prints what it printed before.
- [x] **6. Calling them by name.** `words.NAMES`, `words.unaddressed(message) -> str` without `Daisy,` or `Hey
  Dandelion:` at its beginning, and without `, Daisy` at its end. `Session` and `Chat.typed()` use it, `Chat.messages`
  keeps the name. `orders._HEAD` takes all names, so that no comma is needed. Tests, `test_words.py`, `test_orders.py`,
  `test_cli_chat.py`:
  - the names are those of the crew that is awake;
  - every message in the tests of the rules means the same with a name in front;
  - `daisy.local`, `daisy:8000`, `Daisy is my server` and `Daisy` alone stay as they are;
  - `Daisy, scan my network` in a chat needs no decision and no question.
- [x] **7. Measuring.** `evals/chat.py` asks with the greeting and the character, and shows each remark, or that it would not
  be shown. `--plain` asks as before. Tests, `test_measure_chat.py`: both ways, and the output of both.
- [ ] **8.** README (names, the lab, calling by name, measuring), `TheTaoYanProject.md` (cast, headings, roadmap), the whole
  suite, pictures of the real program, the review, the fixes, the whole suite again.
