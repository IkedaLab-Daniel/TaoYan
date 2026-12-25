# The lab look of the command line: design

Status: approved by the owner on 2026-12-25
Needs: the recon command, the chat and the network scan

`(Owner)` marks what the owner decided. `(Call)` marks a choice made while designing, which the owner can still
change.

## Intent

The command line should look cool and cute. The agents are anime characters in a laboratory, as in the project's
description. (Owner) You see who is working and how it is going, instead of plain lines.

## Goals

1. **Lab boot-up.** The crew appears when the chat starts. Agents that are not built yet sleep, and each one wakes up
   when it is built. (Owner)
2. **Everyone has a face and a color.** You see who is talking and how it is going. (Owner)
3. **Live experiment.** A flask fills during a scan, driven by the real port count. (Owner)
4. **Specimen cards.** Results are lab cards instead of plain lines. (Owner)

## Non-goals

- Personality. The characters will not all have the same one, and it is planned in a later phase. For now the style is
  general anime, and every sentence is neutral. (Owner)
- Pixel art, also later. (Owner)
- Sounds, themes and settings.

## What would make it a failure

- The lab hides or changes a fact: a note, a limit, a refusal, or the warning that a summary was written by an AI.
- A number on the screen is decoration and not the real one.
- Text from a website, a device or a model draws something itself, or looks like a line of the crew.
- A script or a file gets colors and moving parts.
- Ctrl-C or an error leaves the terminal without its cursor.

## Approaches

1. **The `rich` package**, only at a terminal. It measures Chinese characters, knows what a terminal can do and can redraw
   a few lines in place. It is already installed, because the command line package needs it. **Chosen.** (Call)
2. **Own color codes.** No package, but widths, wrapping, small windows and redrawing would all be own code.
3. **A full-screen program, such as Textual.** The most room for characters, but the chat would lose the terminal's own
   scrolling, copying and pasting, and it would be a rewrite.

## How it looks

The chat starts. The sleepers are dim:

```text
    ∧,,,∧     ┬─┬
   ( ^ω^ )    │°│      讨厌  T A O Y A N   L A B
   /  v  \づ ╱ o ╲     Recon for sites, machines and networks you own.
   |__:__|  ╱▄▄▄▄▄╲

   寻 Xún   (･ω･) awake     隙 Xì    (-_-) zzz     潜 Qián  (-_-) zzz
   测 Cè    (･ω･) awake     破 Pò    (-_-) zzz     述 Shù   (-_-) zzz

   Messages and results go to Groq.
   /help shows what you can ask, /quit ends the chat.
```

Who is talking, and how it is going. The last line changes while Xún works, and disappears afterwards:

```text
  讨厌 TaoYan (^ω^)   Which port does your site use?
  寻   Xún    (^▽^)   ✓ [1] url_recon
  寻   Xún    (x_x)   ✗ [2] url_recon  /old.php  the site did not answer
  寻   Xún    (O_o)?  Following /products.php..
```

A scan, also only while it runs:

```text
     ┬───┬
     │   │      测   Cè     (⌐■o■)  Looking at every port of 192.168.117.128. If
     │▁▁▁│                          its firewall keeps silent, this takes up to
    ╱█████╲                         6 minutes.
   ╱███████╲
  ╱█████████╲   [██████████████████░░░░░░░░░░░░]  41,200 / 65,535   2 open
  ╰─────────╯
```

A result:

```text
  ╭─ SPECIMEN 192.168.117.128 ───────────────╮
  │ 22    SSH  OpenSSH_10.2                  │
  │ 8000  web  "My test site"                │
  ╰─ 2 open of 65,535 ───── filed: 1a2b3c4d ─╯
```

## Rules

- **Who does what.** TaoYan talks, plans and passes on. Xún does recons and finds the devices in a network. Cè measures
  their ports. That follows the tasks in the project's description. (Call)
- **Out of character** stay the `[y/N]` questions, the findings and the error messages. Being cute there could hide
  something important. (Owner) A finding is in a card, but its words are the same as before.
- **The same facts.** The lab adds faces, colors and movement. Every fact of the plain lines is in it, from the same
  code. The flask and the bar show how many ports or devices were really tried, and the open ones among them.
- **Plain lines** are what TaoYan printed until now, unchanged. They are used with `--plain` (Owner), and by themselves
  when the output is not a terminal, or one that cannot show the lab: `TERM=dumb`, or narrower than 60 columns. (Call)
  A job in the background of a shell gets them too, because the shell would stop it when it changes the terminal.
  `NO_COLOR` keeps the lab and leaves out the colors.
- **Where.** `chat`, `recon`, `scan` and `show` have the lab and `--plain`. Lists such as `runs` and `target list`, and
  everything that registers a target, stay plain. (Call)
- **Text from outside** is printed as it is and never read as markup. Longer text continues below itself, so it cannot
  start a line that looks like the crew's. In a card it continues further to the right than any fact begins, so that the
  long title of a page cannot look like a finding of its own.
- **Commands to copy**, such as `taoyan target add NAME`, are not broken in the middle when they fit on a line.
- **While something moves** nothing is asked. The moving lines are gone before a question, an error or the prompt appears,
  and the cursor is back after Ctrl-C. What is typed meanwhile is not shown, but it is there at the next prompt, as
  before. Ctrl-Z removes them too, and in the background nothing moves until `fg`.
- **A narrow window.** With less than 42 columns, what an agent says starts below its name.
- **Faces** use characters that are one cell wide in every usual font, no emoji. Colors are only used for names, faces,
  frames and the flask, with a contrast of about 3 to 1 or more on black and on white. (Call)
- The boot-up takes about half a second.

## How it is built

- `cli/crew.py`: who they are, with sign, name, color and faces. Later phases add personality and pixel art here.
- `cli/look.py`: `Look` prints the plain lines and says what can be shown. `choose()` decides which look is used.
- `cli/lab.py`: `Lab`, the same with the crew. Only these two files may import `rich`.
- The core knows nothing of this. It tells one thing more than before: which check begins, and how many open ports were
  found so far.

## Tests

- The plain lines: the tests of all commands stay as they are, and none of their expected lines changes.
- The same facts: every word of the plain lines of a run is also in its card.
- A small terminal in the tests turns the output into what a person sees, so leftovers of moving lines are noticed.
- Text that contains markup, control characters, very long words, Chinese characters and imitations of the crew.
- Ctrl-C, errors and questions while something moves. Narrow and small windows, `NO_COLOR`, files and pipes.
- Real programs at a pseudo-terminal, and pictures of the real output, looked at.

## Known gaps

- Ctrl-C in the fraction of a millisecond in which moving lines begin or end can leave the terminal without a cursor.
  `reset` in the shell helps.
- An error while the lab draws would hide the report of a finished run. No such error is known. The run is saved.
