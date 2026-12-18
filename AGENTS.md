# Project rules for coding agents

Read by Grok Build and any other coding agent. Keep it short and true.

## State: fresh start, nothing built

This repository was started on 18 December 2026 at the event. **No product code exists yet**:
every file under `src/`, `guest/` and `tests/` (except the recorded traces) is a header that
says what goes there. What carries over from the design work before the event is knowledge
only: `docs/ARCHITECTURE.md` (formats), `docs/knowledge/` (how each part worked, its pitfalls,
the demo application's spec, what the prototype proved and what it did not), the role files
under `.grok/skills/`, the plan (`docs/PLAN.md`, start with "Fresh start"), the team setup
and `tests/traces/` (five real recordings, the analysis's first test input).

The commands below are the **target interface**: build them; until a command exists, it fails.
The team builds with **Grok Build** (`grok` in this folder reads this file, `.grok/skills/`
and `.grok/config.toml`).

## What this is

Apprentice watches a person do one task in a screen-only Windows application, turns the
demonstration into a contract (`skill.json`) plus a plain PowerShell script (`run.ps1`), and
serves that script behind an HTTP API with a serial queue and a human review step.
`README.md` has the picture and the setup; `docs/ARCHITECTURE.md` has the formats.

The work is split into three roles, each with a file under `.grok/skills/`: the **observer**
(demonstration to contract), the **researcher** (what the application refuses and asks, found
by experiment, kept with evidence) and the **connector** (HTTP, OpenAPI and MCP for callers).
If you are asked to act as one of them, read that file first and stay inside its commands.

Two machines are involved. The **host** (macOS, Python) runs the service. The **guest**
(Windows 11 in VMware Fusion) runs the legacy app, the recorder and the worker. You edit
everything on the host; `make guest-update` sends the Windows side to the worker in the VM.

## Commands (target interface)

```bash
make setup         # uv sync
make test          # the whole suite, no VM needed (fake_guest.py simulates Windows; tests/traces/ are real recordings)
make build         # dotnet build of guest/legacy_app and guest/recorder -> guest/dist/*.exe
make serve         # host service + web page on :8765
make guest-pair    # first time: prints the line to run in Windows PowerShell, one per VM network (README.md)
make guest-update  # send the current guest/ files to the running worker and restart it
make selftest      # on the real guest: scripted people teach, replay, sample CSV, review (6 min);
                   # it clears the record list and the demo app's data, and leaves skills/book_invoice alone
make research      # on the real guest: the researcher's 15 experiments on book_invoice (100 s)
make mcp-check     # the connector's tools as an agent sees them (same as `apprentice mcp --list`)
make deploy        # VM laptop only: refuses if the screen is busy; pull, test, restart, checks (ISSUE=<n>)
make restart       # VM laptop: restart the background service deploy started (where docs say "restart make serve")
make tunnel        # teammate laptop: SSH tunnel to the VM laptop's service on :8766 (README, "Working as a team")
uv run apprentice guest exec "<powershell>"                  # run something inside the worker, see its output
uv run apprentice learn <skill>                              # rebuild a skill from its saved trace
uv run apprentice lab look | shot | try | research | rules   # study the application (see `apprentice --help`)
uv run apprentice mcp --list                                 # the connector's tools as an agent sees them
uv run apprentice connect <skill>                            # what a caller needs: endpoint, OpenAPI, MCP entry, rules
```

After changing anything under `guest/`, run `make build` (for C#) and `make guest-update`,
then `make selftest` (or `uv run apprentice selftest --style mouse|keys|hasty|typos` for one
way of working). The same after changing `service.py`. The selftest empties the record list,
so run `make research` afterwards to put the evidence behind the rules back.
`apprentice learn` and teaching again rebuild a skill from a trace: what people decided at
the review queue (`answers` in `skill.json`, and the codes they added to a lookup) is
dropped; the observed `rules` and the descriptions written for callers (`words`) are kept.
After changing `understand.py` or `compiler.py`, run `make test`, then
`APPRENTICE_LLM=off uv run apprentice learn book_invoice` to regenerate the skill from the
saved trace (without the switch a key in `.env` makes it ask the model again). Not while a
record is being entered: `learn` opens the job database.

## Rules that are easy to break

- **No model at run time.** `llm.py` is called only while teaching. Nothing under
  `service._run`, `prepare`, `compiler` or `guest/` may call a model.
- **Never guess a value.** If a record does not fit the contract, raise `Unclear`
  (`transforms.py`) so it goes to a person. Do not add "best effort" parsing.
- **A binding must be proven.** A field mapping is accepted only if its transform chain
  reproduces what the person typed (`candidate_chains`). Model proposals go through the
  same check. Two kinds of binding are reached without proof and used by the script at
  once: the last free drop-down or check box (`source: by elimination`, with a line under
  `notes` for a person to confirm) and every field of a task taught without an example
  record (`source: inferred from the screen`). Do not add a third.
  A lookup code the model proposes for a drop-down option is **stored and shown, not used**,
  until a person confirms it at the review queue (`docs/PLAN.md` point 5, default). Build
  `llm.apply_reading` that way from the start; the prototype used such codes at once, which
  broke this rule.
- **A rule must quote the application.** What the researcher records under `rules` is the
  application's own sentence plus the record that shows it (`research.check_evidence`). An
  agent's reading goes in `meaning`. Never write a rule from the demo app's source code or from `docs/knowledge/DEMO_APP.md`
  (its spec, for whoever builds the demo app; the roles do not read it).
- **Experiments only on a test copy.** `research.is_sandbox` refuses any application that is
  not listed (`APPRENTICE_SANDBOX_APPS`), for the battery and for `lab try`; experiments
  save test records.
- **Agents change words, not behaviour.** `lab describe` and `lab rule` are the only ways an
  agent's own wording reaches a contract. Bindings, conversions and steps come from the
  analysis alone, `rules` from what the application answered, `answers` from a person at
  the review queue (`apprentice_answer` relays that decision). Do not add another way.
- **One screen, one record at a time.** Every record goes through `Apprentice._queue_loop`
  and every command to the guest through the one link (`GuestLink`), one at a time.
  Do not add a second path to the guest.
- **Find controls by identity** (AutomationId, control type, name), never by coordinates.
- **UI Automation from PowerShell needs `[ApprenticeNative]::LoadUiaProviders()` first**
  (importing `LegacyUI.psm1` does it). Without it every control is a nameless `Pane`.
  Dialogs are found with `Get-UiDialogs`, never by searching under the desktop root.
- **The recorder decides what an input was aimed at inside the hook** (`Aim`), not later:
  by the time the input is processed the app has reacted and the dialog may be gone.
  For the same reason `Flush` leaves alone any control that a still-queued key is aimed at,
  and dates a person's change by their last key into the control. Change these only with
  `make selftest` green afterwards: the `hasty` and `typos` people exist to catch exactly this.
- **Write through the screen like a person**: focus, keystrokes, then read the control back.
  Do not use `ValuePattern.SetValue` or `InvokePattern.Invoke` in `LegacyUI.psm1`: the first
  skips the app's key handlers, the second blocks when the button opens a dialog.
- **Windows PowerShell 5.1 only** in `guest/*.ps1` and generated scripts: no `??`, no `?.`,
  no ternary, no `-AsHashtable`. Hand-written `.ps1/.psm1` files stay **ASCII-only** (5.1
  reads BOM-less files as ANSI); generated scripts are written with a UTF-8 BOM.
- **Secrets**: `.env` and `var/` are git-ignored. Never print, log or commit `XAI_API_KEY` or
  the worker's token (`var/guest_token`, also inside `C:\apprentice\start-worker.cmd`).
  Whoever holds that token and sits on the VM network controls the Windows desktop.
  Never type the Windows PIN. Never commit raw command logs or screen captures from the VM:
  they show the Windows account name and the host's addresses. No capture is in this
  repository; whoever adds one (the demo video) checks it for both before it is committed.
- The service binds `0.0.0.0` so the VM can reach it, and `api.only_local` rejects every
  client that is not loopback or a VM network. Do not remove that check.

## Where things go

| Change | File |
| --- | --- |
| New value conversion (e.g. another date style) | `transforms.py` + a candidate in `understand.candidate_chains` + test |
| Recorder misses or mislabels an action | `guest/recorder/Program.cs` (`Handle`, `Flush`) |
| Replay cannot operate a kind of control | `guest/LegacyUI.psm1` + emit it in `compiler.py` |
| New kind of step in the contract | `understand.derive_steps` + `compiler.compile_script` + test |
| What the model is asked / allowed to change | `llm.py` (`SYSTEM`, `apply_reading`) |
| Review UI | `src/apprentice/web/index.html` (plain JS, no build step). `make test` only fetches the page and does not run its JavaScript: after a change, click through the demo order in `docs/PLAN.md` by hand |
| Another kind of experiment | `research._variations` + test in `tests/test_research.py` |
| What a calling agent sees or can do | `mcp_server.py` (`describe_skill`, `FIXED_TOOLS`) + test |
| How a role works | `.grok/skills/<role>/SKILL.md`; model per role in your own `~/.grok/config.toml` under `[subagents.models]` |
| What a voice call asks, or may relay to the service | `src/apprentice/voice/cases.py` + `voice/agent/` (the agents) + test |

## Style

Python 3.11+, standard library first, type hints, no new dependencies without a reason.
Comments say why, not what. Messages shown to people are full sentences in plain words:
they are read by the person at the review queue, not by developers.

## The board: GitHub issues

Work is tracked as issues in this repository (`gh issue list`), shown as columns on the
project "Hackathon board" (`https://github.com/users/AlphaShk/projects/3`): Todo, In progress,
Waiting for VM, Done. Labels `A`, `B`, `C`, `D` name the owner's area (below), `needs-vm` means
the step needs the one screen, `blocked` that it waits on something (say what in a comment).
An agent takes **one** issue at a time: assign it (`gh issue edit <n> --add-assignee @me`) and
`scripts/board.sh <n> "In progress"`, work only in that owner's files, push, then comment the
commit, the commands run and their verdict lines (passed or failed, record ids), and close it
(closing moves it to Done). A change that must be tried on the screen: `needs-vm` label and
`scripts/board.sh <n> "Waiting for VM"`. A new task: `gh issue create --label <area>`, then
`scripts/board.sh <n> Todo`. `scripts/board.sh` needs `gh auth refresh -h github.com -s project`
once. An issue marked `needs-vm` is
run on the VM laptop with `make deploy ISSUE=<n>`, by the person there or the one agent there
that works those issues; nothing that changes the screen is run through the tunnel from
another laptop. Issue text becomes public with the repository: no addresses, account names,
keys or tokens in it. Never paste the output of `guest status`, `guest exec` or the selftest
verbatim: it shows the Windows account, the computer's name and the host's addresses.

Work goes in through a pull request whose description starts `Closes #<n>` (the template
does this; write `Refs #<n>` when the issue stays open, as for a `needs-vm` check), or by a
direct push whose issue is then commented and closed by hand as above. CI (`.github/workflows/ci.yml`)
runs `make test` and two hygiene checks (no home folder paths in committed files, guest
PowerShell ASCII-only) on every push to main and every pull request. A red CI on main is
fixed before anything else is merged. The board moves cards by itself: an added issue goes
to Todo, a linked pull request moves it to In progress, closing or merging moves it to Done.
`scripts/board.sh <n> "Waiting for VM"` is still the way to set that column.

## Workstream ownership on hackathon day

See `docs/PLAN.md`. To avoid merge conflicts, one owner per area:
**A** `guest/` · **B** `understand.py`, `transforms.py`, `compiler.py`, `llm.py`, `research.py` ·
**C** `service.py`, `api.py`, `web/`, `mcp_server.py` · **D** demo data, the demo script, rehearsal.
**E** `src/apprentice/voice/`, `voice/`, `voice/agent/`, `tests/test_voice_*`,
`docs/knowledge/VOICE.md`. Voice agent (Mazed); uses only the service's public HTTP API.
The observer and researcher role files go with B, the connector's with C.
