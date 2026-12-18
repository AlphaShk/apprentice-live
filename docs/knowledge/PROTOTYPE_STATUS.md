> **Ledger of the prototype built before the event**, kept as knowledge. Its code is not in
> this repository; commit hashes, tags (`mvp-demo`, `green-*`) and issue numbers below refer to
> the prototype's repository. Read it for what was proven to work, what failed and why, and
> what was never tried: the same risks apply to the rebuild.

# Status

Last updated: 18 December 2026, 03:30 (the night before the hackathon). The one ledger of what
has been seen to work and what has not. The tag `mvp-demo` is the state everything under
"Verified" ran on; what changed after it is listed at the end.

## Verified on the real guest

Windows 11 Pro ARM64 in VMware Fusion, Windows PowerShell 5.1.26100, PIN-only account,
screen 2498x1562. Everything below ran there, driven from the Mac.

| What | How |
| --- | --- |
| Pairing without any password; worker on the desktop; self-update; `guest exec` | `make guest-pair`, one line pasted into PowerShell; `make guest-update` used about ten times |
| Demo app starts and looks right on ARM (it runs as emulated x64) | screenshot through the worker |
| Recorder: hooks, control tree, who changed what, dialogs, success message | `make selftest`: a scripted person demonstrates the booking with real mouse and keyboard input, five ways: **Tab between fields**, **mouse only**, **keyboard only** (F2, F10, Enter), **hasty** (types on the instant after Tab, 5 ms per key) and **human speed with a typo in every field** corrected with Backspace. All five: 12 of 12 fields bound, dialog learned, replay books the record. Also run by hand: 150, 200 and 350 ms per key |
| Replay (`LegacyUI.psm1`, generated `run.ps1`): typing, drop-downs, check box, read-back, cross-checks, dialog, success wait | the example record is booked by each of the five learned scripts: `Beleg 2026-000001 gebucht.`, about 5.5 s per record |
| Every outcome type on the sample CSV | 16 rows: 7 ok, 4 rejected by the app (E012, E002, E013, E015), 5 to a person (date format, unknown code NET14, Brutto mismatch, app question W101, supplier name mismatch) |
| Review: a person's answer is used and remembered | the W101 row answered "Yes, always" is booked; the answer is stored in the skill |
| `skills/book_invoice` (in the repo) | taught on the real guest by the scripted person through the page's own buttons, then the CSV above was run through it |
| Web page, by clicking its buttons | headless Chrome driven over the DevTools protocol: Reset app data, Start watching, (scripted person in the VM), Stop, Send record, Send batch, open the W101 record, tick "always", answer Yes. Result on the page: 12 fields learned, 9 done, 4 rejected by app, 4 need a person; no JavaScript errors. (Send record answers "Sent." next to the button; the outcome appears in the record list and its detail panel, by design) |

### The three roles (added in the night of 17/18 December)

| What | How |
| --- | --- |
| Researcher battery (`make research`) | 15 experiments on the real application in about 100 s: 9 answers kept as rules (E002, E006, E007, E008, E011, E012, E013, E014 and the question W101), each with the record and screenshot that show it; 6 experiments simply accepted |
| MCP connector (`make mcp-check` lists, `apprentice mcp --call` calls) | tools listed and called over stdio with the official SDK client (`mcp` 2.3) against the real guest: a record booked, one refused in the program's words, one handed to a person |
| Page in the order of the demo script (`docs/PLAN.md`) | headless Chrome, buttons clicked: teach again over the existing skill (9 rules, their meanings and the descriptions are kept), **Research the app** (progress line for each of the 15 experiments, table refreshed while it runs, a second press answers "Experiments are already running." and the message stays readable), a click on a rule opens the record with its screenshot, then one MCP call (booked) and the sample CSV: 7 done, 4 rejected by app, 5 need a person. No JavaScript errors |
| The roles, run once by agents | Subagents of another coding-agent host as stand-ins for Grok Build. Each was told to follow its role file (`.grok/skills/<role>/SKILL.md`) and was also given a brief with the situation, the order of steps and a budget (for example "at most 8 experiments of your own"), so "act as the researcher" alone has not been tried: **observer** (mid-size model, medium effort) taught `book_invoice` from the scripted person and flagged that the check box binding is not proven; **researcher** (strongest model, medium) ran the battery and 8 experiments of its own (9.999,99 booked, 10.000,00 asks; the limit is on the net amount; 40 characters of text booked, 41 refused) and wrote a meaning for each rule and `skills/book_invoice/RESEARCH.md`; **connector** (mid-size model, medium) rewrote title, description and field meanings and ran three acceptance calls over MCP |
| An agent that knows nothing about the application (a small model, low effort), with only the MCP tool | first try: it sent `30 days net` where the contract knows `NET30`; nothing was guessed, both records went to a person, the program was not touched. Cause: `apprentice mcp --list` did not print field formats and allowed codes (fixed). Second try, same request: invoice of 480 euros booked (`Beleg 2026-000003 gebucht.`), invoice of 15.000 euros stopped at the program's question and left for a person; the agent did not answer it |
| Video of all of the above | `docs/demo/three-agents.mp4` (3.5 minutes): screen capture from inside the VM beside the commands each agent ran. Waiting time is cut, long runs are sped up and marked |

`skills/book_invoice` in the repo is the state after the page run in the table above: taught
again at 01:21 (a new demonstration by the scripted person; bindings and steps came out the
same) with the battery run again. The 9 rules with their meanings and the connector's
descriptions were kept. The record ids under `evidence` point into `var/` on the machine
where the research ran.

Host side: `make test`, 92 tests, no VM needed. 25 of them run the analysis on the five
traces the real recorder wrote (`tests/traces/real_*.json`); 6 run the model step against a
stand-in for the xAI API on a local port (`tests/test_llm.py`). 10 cover the researcher
(`tests/test_research.py`) and 20 the MCP connector, one of them through the SDK's client over
stdio (`tests/test_mcp.py`).

### On the morning of 18 December, on the code of `7a54a4c`

| What | Result |
| --- | --- |
| Worker back after the night (Windows had slept; started again with `C:\apprentice\start-worker.cmd` from the Run dialog) | `worker : connected`; Windows sleep and display timeout switched off with `powercfg` through `guest exec` |
| `make selftest` | `SELFTEST PASSED` |
| `make research` | 15 experiments, 9 not simply accepted; new evidence ids committed in `skills/book_invoice` |
| `make mcp-check` | `book_invoice`, `apprentice_review_queue`, `apprentice_record`, `apprentice_answer` |
| Screen guard (`cdf6cbd`): a reset sent while a record waits is refused | `POST /api/app/launch {"reset":true}` right after queueing the example record: 409, "The screen is in use. 1 record waits in the queue to be entered. ..."; `guest status` printed `screen : A record is being entered.`, then `free`; the same reset then 200 |
| `make deploy ISSUE=2` (first run, no earlier deploy recorded) | pulled nothing, 92 passed, service restarted in the background, build, guest-update, `SELFTEST PASSED` with the guard in place, research, mcp-check; summary on issue 2 with no address or account name in it |
| Second review's fixes (`be2b4f0`) through `make deploy ISSUE=2` | **selftest failed on the "hasty" style** (and once on "mouse"): the recorder missed the change of one or two fields (IBAN, text) although the record was booked. Re-runs: mouse passed, hasty failed 4 of 4, including once with the selftest client of `cdf6cbd`, which passed at 11:00. The failing trace (kept in `var/`, not committed) has the keys but no `change` for those fields, and its events come in late and out of order: the recorder fell behind. The guest was idle at rest; on the Mac an unrelated computation used a full core from 11:12, when the failures began. Cause not proven; rerun `make selftest` when the Mac is quiet. `make research` passed afterwards (15 experiments, 9 rules). Last green tag stays `green-1050` |
| SSH tunnel over Tailscale (`scripts/share-*.sh`, `make tunnel`) | written and reviewed; **not yet run**: Tailscale is not installed and both need the owner's Mac password (sudo); no second laptop has connected |

## Not verified

- **A real person teaching.** The scripted people cover even typing, hasty typing, slow typing
  and typos. A real hand will do what they do not. Read from the code and from edited traces,
  not tried in Windows: picking a drop-down option with the mouse held for a human moment
  takes a branch of the recorder that the 40 ms scripted click never reaches, and if the
  change comes out as the application's, that field is dropped without a word; Ctrl+V and
  the right-click menu end up as steps (`docs/ARCHITECTURE.md`, limits); a double click on
  **Buchen** or Esc by mistake spoils the lesson. Typing every value and choosing from
  drop-downs with the keyboard is the way four of the five scripted people prove.
- **Grok Build itself.** It is not installed on this machine. `.grok/config.toml` and the
  skill files are written from its documentation, read again on 18 December: it lists
  `.grok/skills/<name>/SKILL.md`, `AGENTS.md`, `[mcp_servers.<name>]`
  with `command` and `args`; a skill is started with
  `/<name>` or picked by its description. None of that has been run.
- **The roles as agents of their own type.** Last night's agents were general-purpose subagents
  of another host told to follow the role files, each with a step-by-step brief. None was
  run as a role of its own type, and "act as the researcher for book_invoice" alone has
  been tried in no host.
- **The roles on anything but the demo application**, and with a person rather than a script
  demonstrating.
- **The real xAI API.** No key was available, so Grok has never been called. What is tested,
  against a local stand-in: the request we send (chat completions, bearer key, model name),
  merging a good answer under the rules, and that a wrong answer, a slow model and a dead
  network all end in the skill the demonstration alone gave, within the time limit. What can
  still be wrong: the base URL (xAI's documentation now names `https://api.grok.com/v1`; the
  default here is `https://api.x.ai/v1`), the model name `grok-4.7` (listed there), and how
  the real model words its JSON. With a key in `.env`, every teaching and every `apprentice
  learn` asks the model, and a code it proposes for a drop-down option is used at once: the
  selftest and the demo both expect `NET14` to go to a person, and that may then change.
- **Teaching without an example record on the real guest**, and a second task of any kind.
- **The worker after a break.** It was never restarted by hand with
  `C:\apprentice\start-worker.cmd`, and never brought back after a Mac sleep, a VM suspend or
  a Windows restart. On the night of 18 December it was connected at 01:50 and gone at 02:33
  with the VM still running and nothing sent to it in between; why is not known (Windows
  going to sleep is the first thing to rule out, its sleep setting had not been switched off).
- **Any application other than the demo app.** Controls here are WinForms. VB6, Delphi,
  owner-drawn grids and terminal emulators will each show something new. Today only the
  HTTP call that starts teaching can name another process; the page and `lab` cannot.
- Another display scaling, a second monitor, RDP.

Known gaps in the design: "Limits known today" in `docs/ARCHITECTURE.md`.

## Changed after `mvp-demo`

Host side only, covered by `make test`; nothing under `guest/` and nothing in `service.py`.
**Not yet run on the real guest**: when the changes were finished the worker was no longer
connected (see above), so `make selftest` and `make research` are still to be done on this
code. `make mcp-check` ran. The service that was running that night was started before the
changes: stop it and start `make serve` again first.

- Removed: the commands `apprentice run` and `apprentice batch` (`mcp --call`, the page and
  the HTTP endpoints do the same), `PUT /api/skills/<name>` (nothing called it, and it let any
  local client replace a contract), the `?token=` form of the worker token, two conversions
  nothing could produce, `make guest-status`.
- Added: `apprentice lab try` refuses an application that is not a test copy, as the battery
  does; a title with a line break can no longer leave its comment line in `run.ps1`, and a
  control type that is not a plain word is refused when the script is written.
- Added after a review of the rewritten documents: a meaning the researcher adds to a rule
  no longer wipes what the battery recorded as tried (`research.merge_rules`);
  `data/demo_short.csv`, six rows of the sample CSV for the demo (never run on the guest
  as a file, its rows are rows of `data/invoices.csv`).
- Found by that review: the busy screen is **fixed** in `cdf6cbd` (starting or resetting
  the application, a demonstration, `guest-update` and `lab person` are refused while
  something has the screen, and `guest status` prints `screen :`). **Not fixed**:
  `lab research` starts while the queue is paused; a question nobody taught is declined by
  caption only, so on a Windows that is not English, German or French it stays open. The
  role files and `docs/PLAN.md` say how to work around each.
