# Plan for Grok Build Hackathon Vienna, Friday 18 December 2026

The one document for the day. Venue: WU Library & Learning Center. Doors 10:00, team meeting
11:00, **build 12:00 to 18:00**, judging and food 18:00 to 19:30, winners from 19:30. Teams of
up to 4, locked at 12:00. Credits for Grok models, Grok Build and Mazed are handed out on
site. The listing's only stated rule about the result: "No pitch decks. No slideware. Just
agents that work." Target: the main prize, **best overall AI agent** (EUR 1,500).

Setup and commands are in `README.md`, rules for changing code in `AGENTS.md`, what is
verified and what is not in `docs/knowledge/PROTOTYPE_STATUS.md`. This file is what we decide, in which order we
work, and what we show.

In one sentence: three agents (observer, researcher, connector) turn an application that has
only a screen into a tool other software can call, and none of them is needed once it runs.

## Fresh start (decided 18 December, 11:55)

Point 1 below was answered **"Work must start on site"**: this is a new repository, and no
code from before 12:00 is in it. The rest of this file is the plan as written the night
before; where it speaks of commands, skills or tags that already exist, read it as the target.
Pre-12:00 rows of "Hour by hour" are void.

What carries over (knowledge, no code): `docs/ARCHITECTURE.md` (formats and the two
machines), `docs/knowledge/` (`GUEST.md`, `ANALYSIS.md`, `SERVICE.md`, `DEMO_APP.md`: how
each part worked and its pitfalls; `PROTOTYPE_STATUS.md`: what was proven and what not), the
role files and the PowerShell pitfalls under `.grok/skills/`, `AGENTS.md`, the team setup
(`docs/TEAMMATE_SETUP.md`, `scripts/`, `Makefile`), the demo data (`data/`) and five real
recorder traces (`tests/traces/`). Say this openly on stage.

**The formats are the contracts between areas**, so all four start at 12:00 in parallel:
the trace format (A writes it, B reads it), `skill.json` and `run.ps1` (B writes them, C
serves them), the worker's commands (A answers them, C sends them). Change a format only in
`docs/ARCHITECTURE.md` first, and say so.

Everyone works in **Grok Build** from 12:00 (`grok` in this folder; first `grok inspect`,
then `grok mcp doctor` once `apprentice mcp` exists). Hand an area to Grok with its knowledge
file, for example: "Read AGENTS.md and docs/knowledge/ANALYSIS.md. Build transforms.py and
understand.py so that tests/traces/real_tab.json with data/example_record.json gives the 12
bindings; tests first."

| Order | A (guest, VM laptop) | B (analysis) | C (service, page) | D (demo) |
| --- | --- | --- | --- | --- |
| 1 | Demo app `guest/legacy_app` from `DEMO_APP.md`, `make build` | `transforms.py` + tests | `config.py`, `store.py`, `api.py` (`only_local`), `guestlink.py`, pairing `/p` | Organizer questions, submission form draft, the two invoices of demo part 5 in `data/` |
| 2 | `worker.ps1` + pairing, `LegacyUI.psm1` (type, read back, dialogs) | `understand.py` on `tests/traces/*`: bindings, steps, success | `service.py` queue, outcomes, review; `tests/fake_guest.py` | Demo script timing, pitch |
| 3 | Recorder (`Aim`, `Flush`), writes the trace format | `compiler.py`: `run.ps1` | `cli.py` (`serve`, `guest`, `learn`), page | Rehearse against whatever runs |
| 4 | `demo_human.ps1`, `make selftest` with C | `llm.py` (proposals wait for a person), `research.py` | `mcp_server.py`, `lab` commands | Video, form |

**E** (owner tdmerci) touches no file of A to D. Issues, in order: E0 (#19, done) writes
the area down; E0b (#23) brings the voice docs in line with Percept-1; E1 (#18) spike; E2
(#24) case logic; E3 (#25) gateway; E4 (#26) rooms and the join page, gated on #18; E5
(#27) the two agents; E6 (#28) end to end on the VM laptop (needs-vm); E7 (#29), a paper
invoice from the camera, was removed from scope. Live parts (E4 on) start after cut
line 1. E2 and E3 can start now.

Checkpoints: **13:30** a trace from the new recorder is turned into `skill.json` + `run.ps1`
by B's code, and the worker runs that script once. **14:30** cut line 1 green (teach, one
record by API, CSV, a rejection in the app's words, one record to a person and resolved).
Researcher and connector only after that. **15:30** freeze, as below.

The board starts empty: the owner creates the repository, labels `A B C D needs-vm blocked`,
the project with columns Todo, In progress, Waiting for VM, Done, and one issue per cell of
the table above.

## What the event's pages say

Read on the night before from the Luma listing, the event site and the source of the
organisers' submission tool. None of it is a published rule; **confirm on arrival**.

| Topic | What was found |
| --- | --- |
| Code written before the event | Not mentioned anywhere, neither allowed nor forbidden |
| Must it use Grok | Not stated as a rule. But "Use of Grok Build" is scored, and the submission form asks how Grok Build was used (plan mode, subagents, `AGENTS.md` or skills, MCP servers, headless runs) |
| Scoring, as the submission tool has it | Agent capability 30 ("how much real work the agent does on its own"), usefulness and impact 25, use of Grok Build 15, creativity 15, demo and pitch 15 ("clear story, working demo, honest about limits") |
| Submission | A form, editable until 18:00: sign in with GitHub and pick the repository (**public repositories only**; a private one gets fallback questions), project name (60 characters), one-line pitch (140), track, teammates, "What does it do, and how does it work?" (1,000), optionally a 2-minute video or a live address |
| Tracks | Business workflows (its own examples: inbox triage, **invoicing**), life sciences, chemistry and engineering, Web3 |
| Prizes | Overall EUR 1,500. Mazed challenge EUR 1,000 plus credits: "the best project with a voice or video call agent powered by Mazed". Imploa "Beyond the Terminal" EUR 1,000: a shared workspace for a team and its coding agents. Crypto EUR 500 |

## To decide together (11:00)

Ten open points. Each has what is known, the choices, and a default that holds if nobody
objects, so the meeting can go down the list in half an hour. Write the answer under each
point and push.

### 1. The rules of the event

**Ask an organizer on arrival, before 11:00:** Is code written before today allowed? Must
the project be built with Grok Build, or call Grok? How long is a team's demo, and is it on
stage or at the table?

| Answer | What we do |
| --- | --- |
| Earlier code is fine | Continue from this repository. The six hours go to the table below. Say openly on stage what existed before 12:00 |
| Work must start on site | New repository at 12:00. Rebuild with Grok Build from `docs/ARCHITECTURE.md`, in this order: demo application, recorder, UI runtime, analysis, queue, page. What carries over is the design, the pitfalls (`.grok/skills/legacy-ui-powershell`), the test traces and the demo script. Cut line 1 only; researcher and connector only if cut line 1 is green at 14:30 |
| The product must use Grok | It does, while teaching: `llm.py` asks Grok what the screen means, and the three roles run in Grok Build. Nothing at run time calls a model, and that is the point of the product, not an omission. Do not change it to satisfy a rule; explain it |
| The team must build with Grok Build | Every owner works in Grok Build from 12:00; other coding agents stay closed during the build |

### 2. Who owns which area

One owner per area, so that nobody edits the same file.

| | Area | Owns |
| --- | --- | --- |
| A | Windows side | `guest/`: recorder, UI runtime, demo application, and the VM itself |
| B | Observer and researcher | `understand.py`, `transforms.py`, `compiler.py`, `llm.py`, `research.py`, the two role files |
| C | Connector and page | `service.py`, `api.py`, `mcp_server.py`, `cli.py`, `web/index.html`, the connector role file |
| D | Demo | `data/`, the demo script below, timing, the pitch, the video, the submission form, the agent that calls the tool on stage |

**Only one laptop has the VM**, and there is one screen: one record, one role, one
experiment at a time. Default: the person with that laptop is A, and A is also the one who
runs other people's work on the real application, so VM time is asked for out loud and A
says whose turn it is. Grok Build is installed on that laptop too: the roles and the agent
on stage run there, because `apprentice lab` and `apprentice mcp` reach `127.0.0.1` only.
Everyone else works against `make test` (a simulated worker) and pushes. With two people: A+B and C+D. With three: A, B, C+D. To decide: who is A, and
whether the VM laptop is also the demo laptop (default: yes, nothing moves after 15:30).

**Decided by the owner on 18 December, 10:10 (how the other laptops reach the service):**
the three laptops join one Tailscale network, and a teammate reaches the VM laptop's service
through SSH port forwarding (`make tunnel`, README "Working as a team"), keys only and
forwarding to `127.0.0.1:8765` only. Through the tunnel: the page, the MCP tools,
`lab look`, `lab rules`. Everything that changes the screen or the code (reset,
teaching, the battery, `guest-update`, the selftest, the three roles) is asked for as a
GitHub issue labelled `needs-vm` and run on the VM laptop, with `make deploy` after a push.
Labels `A`, `B`, `C`, `D` mark the owner of each issue.

### 3. Do the roles run in Grok Build as they did before the event?

Untried. Grok Build was not installed on the machine this was built on. Its documentation
says it reads `AGENTS.md`, `.grok/skills/<name>/SKILL.md` and `.grok/config.toml`, starts a
skill with `/<name>` or by its description, and shows what it found with `grok inspect`.
Last night's agents ran in another coding-agent host, and each got a step-by-step brief in
addition to its role file. What that brief said has since been written into the role files
("Before you start", budgets, when to stop). One sentence alone, "act as the researcher for
book_invoice", has still never been tried in any host.

This is the point the score depends on most: "how much real work the agent does on its
own" and "use of Grok Build" are 45 of 100. First commands of the day in Grok Build:
`grok inspect`, `grok mcp doctor`. Then the researcher, because it needs no person at the
keyboard. To decide: how long to tune before falling back. Default: until 13:30. What a role
needed to be told goes into its role file, not into the prompt. If a role still does not
get through, the same commands are run by hand (`make research`, `make mcp-check`) and the
demo says so.

### 4. The xAI key

Grok has never been called from this code: there was no key. What can be wrong: the base URL
(xAI's documentation now names `https://api.grok.com/v1`; `.env.example` defaults to
`https://api.x.ai/v1`), the model name (`XAI_MODEL`, `grok-4.7`, which the documentation
lists), and how the real model words its JSON. The first call is made under a throwaway
skill name and needs no VM:

```bash
APPRENTICE_LLM=auto uv run apprentice learn try_grok --trace skills/book_invoice/trace.json --example data/example_record.json
```

Good: it prints `read by grok-4.7` and no note "Model reading skipped". Then delete
`skills/try_grok`. To decide: whose key goes into `.env` on the VM laptop, and who makes the
first call (default: B, at 10:15). If it does not work by 12:30: `APPRENTICE_LLM=off`, the
demonstration alone still gives a working skill, and Grok's part in the product is then the
three roles in Grok Build.

### 5. What Grok may add to a contract

With a key in `.env`, every teaching and every `apprentice learn` asks the model, and a code
it proposes for a drop-down option (`NET14` for `14 Tage netto`) is **used at once**, listed
under `proposed_by_model`. That is a value nobody demonstrated or confirmed, which
`AGENTS.md` rules out ("Never guess a value"), and the demo and `make selftest` both expect
`NET14` to go to a person.

| Choice | Effect |
| --- | --- |
| Proposals wait for a person (default) | `llm.apply_reading` stores proposed codes and shows them, and they are not used until someone confirms them at the review queue. About 30 minutes with its test. C makes the change (B's file, handed over for this once because B is at the VM from 12:00; B reads the diff). The demo's "a code it has not seen" stays true |
| Proposals are used at once | Nothing to build. The `NET14` row is booked without a question; the demo script and the selftest's expectation change, and the rules in `AGENTS.md` have to be reworded to say that the model may add codes |

Until this is decided and built, the service runs without the model: the key goes into
`.env` and the `APPRENTICE_LLM` line that is already there is changed to `"off"` (of two
lines the first wins), and `make serve` is restarted. Teaching runs
inside the service, so that line covers the page, the roles and `make selftest`; the same
word typed in front of `make selftest` changes nothing. `apprentice learn` is its own
process: `APPRENTICE_LLM=auto` in front of it reaches the model (point 4),
`APPRENTICE_LLM=off` keeps it out. When the change is in: `"auto"` in `.env`, restart
`make serve`; otherwise teaching on stage never asks Grok.

### 6. What to show

| Choice | For | Against |
| --- | --- | --- |
| A person teaches live | The strongest minute of the demo: one demonstration, and the table of what it understood appears | Never done by a real hand, only by scripted people. A mis-click costs 40 seconds for a second try |
| The pre-taught skill, then **Research the app** and an agent on the MCP tool | Everything in it has run on the real guest several times | The audience does not see where the skill came from; the video has to carry that |

Default: decide by measurement, not by taste. At 10:30 the person who will present teaches
by hand twice, under the names `hand_a` and `hand_b` (never onto `book_invoice`). Both times
the same 12 fields as the committed skill and a booked replay: teach live. Otherwise the
pre-taught skill, and A reads the trace of the failed try. Either way: on stage every value
is typed and drop-downs are chosen with the keyboard. That is the path the scripted people
prove; a drop-down picked with the mouse by a real hand is the one known open risk
(`docs/knowledge/PROTOTYPE_STATUS.md`).

### 7. Mazed

Mazed is a sponsor with a prize of its own (EUR 1,000) for a voice or video call agent. Its
site says an agent can call an API or use an MCP server in the middle of a call; its
documentation is "under construction", so how that is configured has to be asked at their
table. Two things fit without changing what the product is:

- a phone agent takes an invoice by voice and calls `book_invoice` as its action, or
- the review step becomes a call: the application's question is read to the responsible
  person, who answers yes or no. The decision stays with the person; the agent relays it,
  exactly as `apprentice_answer` does today.

A hosted voice agent has to reach the service from the internet, so either one needs a
tunnel, and a tunnel needs point 9 first. To decide: is the second prize worth one person
from 12:00? Default: D asks at the Mazed table at 12:00 how an action calls an HTTP
endpoint, and makes one call from a Mazed agent to a public test address. Go only if that
works by 13:30 and checkpoint 1 is green. Then the voice agent is the stretch and point 8 is
"none": C starts point 9 at 13:30 in place of cut line 4, the tunnel follows at 14:30.
Started later it does not fit before the freeze.

Reopened 18 December, as area E (owner tdmerci): Percept-1 in a LiveKit room, its tools
behind a local voice gateway, no tunnel; the expert and the submitter are both served.
Details in docs/knowledge/VOICE.md. Live parts start after cut line 1.

### 8. The stretch choice at 14:30

Pick **one**, or none.

| Choice | Owner | Effort | Shows | Risk |
| --- | --- | --- | --- | --- |
| A second task, `check_supplier`: Neu, type the supplier number, Tab, Abbruch. The caller sends number and name and the application's own lookup confirms the pair; a wrong pair ends `needs_review` and the result shows the name the application has. Sent without a name it ends `ok` for any number, so its description must say that the name is to be sent | B, then A | 40 min | That teaching is general, and an agent that has the application confirm a supplier before it books | Needs one change in `compiler.compile_script` first: the status line is read before step 1, and a confirmation that never varies ("Erfassung abgebrochen.") fails the second time. That change touches every script, so `make selftest` afterwards |
| Researcher, round two. Drift test: the battery is run again and what the application answers differently is listed. (Pairs of fields find nothing in the demo application: it checks one field at a time) | B, C | 60 to 90 min | The rules are kept true when the application changes; host side only until the last step | Needs A to change one rule in the demo application to have something to show |
| A read tool over the booked list | A, C | 90 to 120 min | An agent that checks what is booked | Unknown whether UI Automation shows the list's cells; ten minutes with `guest exec` answer that, stop if not |
| A second application | A, C | 60 min for the path, then unknown | That the approach is general | The page, `lab` and the worker's start of the program assume the demo application today. Not for today; say it in the pitch |

Default: `check_supplier` if cut lines 1 to 3 are green at 14:30, else nothing.

### 9. Does the service need authentication for the demo?

Today it answers loopback and the VM networks only (`api.only_local`) and has no
authentication of its own. That is enough while everything runs on one laptop, and adding a
key there would touch the page, the command line, the connector and the role files hours
before the demo, with a refused request on stage as the way it fails. It is not enough the
moment anything else calls it: a teammate's laptop, a tunnel, a voice agent. Then: a shared
key in `.env`, checked in `api.only_local` for `/api/`, sent by `mcp_server.Backend`,
`cli._http` and the page; 45 to 60 minutes for C; and loopback must not be exempt, because
through a tunnel every caller looks local. Default: no authentication, everything on the VM
laptop, `api.only_local` stays as it is. If point 7 turns out yes: authentication first, the
tunnel after, never the other way round.

**Decided by the owner on 18 December, 10:10:** no key in the service for now. Teammates come
in through SSH port forwarding, which the service sees as loopback; the SSH key is the key,
and `api.only_local` stays as it is. The Tailscale address range is **not** put into
`APPRENTICE_ALLOW_NETS`. The shared key is still needed first if point 7 (a voice agent
through a public tunnel) becomes yes. Area E needs no tunnel: Percept-1 and the person both
connect out to LiveKit, and the voice gateway stays on 127.0.0.1.

### 10. The submission, and whether the repository becomes public

The form wants a public repository, a 140-character pitch, a track, 1,000 characters on what
it does and how, and optionally a 2-minute video. The repository is private today. Before it
is opened: `.env` and `var/` are ignored, and a search of the tracked files and the history
for the Windows account name and for private addresses found only the example address in
`README.md`. What becomes public with it: every commit's author name and address, the
video of the VM's desktop in `docs/demo/`, this plan, and in the history the documents that
were removed (among them last night's task list with the teammates' GitHub names). Someone
reads `git log --stat` and watches the video once in full before the switch: the search
cannot see into the video. To
decide: public or not (default: public at 16:00, after that look), who fills in the form
(default: D, a first version at 11:30, since it can be edited until 18:00), and the track
(default: business workflows).

## Before leaving home, and on arrival

- [x] Worker paired with the VM, `make selftest` passes, private repository pushed, teammates invited
- [x] VM snapshot from before anything was installed (Fusion, 17 Dec 23:19)
- [x] **Still open from the night** (done 10:37, sleep off with `powercfg`): the worker had dropped off by 02:33, so nothing was run on the VM after the repository was compacted. In Windows: wake it, sign in, look at the worker window (`C:\apprentice\start-worker.cmd` if it is gone), and switch sleep off. On the Mac: stop last night's service, which still runs the old code (`pkill -f "apprentice serve"`), then `make serve`
- [x] Then, in this order: `make selftest`, `make research`, `make mcp-check` (10:50: passed, 15 experiments, 9 rules, 4 tools). The record list stays as `make research` leaves it. If `make research` changed `skills/book_invoice/skill.json` (new evidence ids), commit it
- [ ] Second VM snapshot with everything working (Fusion menu: Virtual Machine > Snapshots)
- [ ] In Windows: screen lock off, sleep off, notifications off; note the display scaling
- [ ] Charger, a second screen or HDMI adapter, phone hotspot as network fallback
- [ ] On arrival: the VM first, then `make serve` (the service reads the VM networks once, when it starts; started before the VM it refuses the worker with 403 until it is restarted); pill red means double-click `C:\apprentice\start-worker.cmd` in Windows, still red means `make guest-pair`
- [ ] Teammates: accept the invitation, clone, `make setup && make test` (README, "Without the VM")

## Hour by hour

One row per owner and slot. "VM" in the owner column means the step needs the one screen or
the VM laptop: A says whose turn it is. Three habits keep the day from tripping over itself:

- **Since 11:00 the service on the VM laptop runs in the background**, started by
  `make deploy`. Wherever this plan says "restart `make serve`", run `make restart` there
  (it refuses while the screen is busy); never start `make serve` beside it.
- **After a change to a `.py` file under `src/`**: on the VM laptop, when the screen is
  idle, `make deploy` (it pulls, tests and restarts). The running service keeps
  the code it started with and writes the script it sends to Windows itself, so a rebuilt
  `run.ps1` on disk changes nothing. The worker comes back by itself within seconds. A
  change to `web/index.html` needs only a reload of the page.
- **Practice skills are removed in the row that made them.** Every folder under `skills/`
  is a tool every agent sees, and the page opens on the alphabetically last one.
- **What passes on the VM is committed, pushed and tagged** (`git tag green-1045 && git push
  --tags`), starting with the 10:45 run, so there is always a state to go back to. What a
  role leaves in `skills/book_invoice` is committed in that role's row: the demo's
  preparation starts with `git checkout -- skills/book_invoice`, which discards everything
  that is not committed.

| Time | Owner | Change (file or command) | Done when | If it fails |
| --- | --- | --- | --- | --- |
| 10:00 | A, VM | Wake Windows and sign in; the open items of the checklist above (old service stopped, VM up, `make serve`); install Grok Build on this laptop and sign in | Pill green; `uv run apprentice guest status` says `worker : connected`; `grok --version` answers | Double-click `C:\apprentice\start-worker.cmd` in Windows; then restart `make serve`; then `make guest-pair`; then the README table |
| 10:00 | B, C, D | Accept the invitation, clone, `make setup && make test`; install Grok Build and sign in | `92 passed` on each laptop | Work in pairs on a laptop where it runs |
| 10:00 | D | Ask an organizer the three questions of point 1; read the challenge board | The answers are written under point 1 and pushed | Ask a mentor; plan for "earlier code is fine" and say what was prepared |
| 10:10 | A, VM | Before any key goes into `.env` (the page's header says `no model key: offline matcher`): `make selftest`, `make research`, `make mcp-check` (not run since the repository was compacted) | `SELFTEST PASSED`; 15 experiments, 9 rules; the tools are listed; `skills/book_invoice` committed if the evidence ids changed | The first failing line names the layer (README table). If it is in last night's changes: `git checkout mvp-demo -- src tests`, restart `make serve`, run again, and tell the team |
| 10:15 | B, at the VM laptop | After A's three commands: the key into `.env` and its `APPRENTICE_LLM` line changed to `"off"`, restart `make serve`; then the `learn try_grok` command of point 4 | It prints `read by grok-4.7` and no note "Model reading skipped"; `rm -r skills/try_grok` | `XAI_BASE_URL="https://api.grok.com/v1"`; another model name; at 12:30 the key stays out |
| 10:20 | C, at the VM laptop | In the repository: `grok inspect`, `grok mcp doctor` | `AGENTS.md`, the four skills and the MCP server `apprentice` are listed; the doctor reaches the server while `make serve` runs | Correct `.grok/config.toml` by what the doctor says |
| 10:30 | A, D, VM | Teach by hand twice as `hand_a` and `hand_b` (page: skill name, **Reset app data**, **Start watching**, key the record in, **Stop**); the compare command below for each; `uv run apprentice lab try hand_a --reset`, the same for `hand_b`. Then `cp skills/hand_b/trace.json var/hand_b-trace.json`, `rm -r skills/hand_a skills/hand_b`, reload the page | Compare prints `same` for both; both `lab try` print `ok` and a `Beleg ... gebucht.` | Point 6 becomes "pre-taught". In `var/hand_b-trace.json` a `change` on `main/Combo1` with `"by": "app"` is the drop-down case: the presenter keeps to the keyboard, and A plans the fix in `guest/recorder/Program.cs` (`Handle`) for 13:30 |
| 10:45 | D, VM | One full run of the demo script below on the venue network, on the committed skill, with a stopwatch on each part. Afterwards `git checkout -- skills/book_invoice`, `make research`, commit and `git tag green-1045` | Every kind of outcome is in the record list: done, rejected by app, needs a person. The measured seconds are written into the demo script | The "If something breaks" table; note what broke under point 6 |
| 11:00 | all | Team meeting: the ten points, top to bottom | An answer is written under each point, pushed; everyone can say what they own | Points without agreement take their default |
| 11:30 | D | First version of the submission form (point 10); pitch in 140 characters; a text file with the two invoices of demo part 5, word for word | The form is saved; the file is in `data/` | Write the texts into this file and paste them later |
| 11:30 | A | Second VM snapshot; in Windows: sleep off, notifications off, screen lock off | Snapshot listed in Fusion | Go on without; the snapshot of 17 December exists |
| **12:00** | | **Build starts. Teams are locked.** | | |
| 12:00 | B, VM | In Grok Build, one sentence and nothing else: `/researcher book_invoice, the screen is yours` (or "act as the researcher for book_invoice, the screen is yours"; without those words the role asks first, as its file tells it to). Where it stumbles: `.grok/skills/researcher/SKILL.md` | Without another prompt: the battery ran, at most 10 experiments of its own, `skills/book_invoice/RESEARCH.md` updated, a short report. Then `git add skills/book_invoice`, commit, push | At 12:30 give it last night's kind of brief (situation, order of steps, budget). Still no: `make research` by hand, and the demo says so |
| 12:00 | A | If 10:30 showed a recorder fault: read `var/hand_b-trace.json` and write the change to `guest/recorder/Program.cs` on a branch; no `make build`, `make guest-update` or `make selftest` while B has the screen. If not: the VM desk for B and C | The faulty event is named and the change is ready to try | The presenter keeps to the keyboard |
| 12:00 | C | Point 5, if the default was taken: `llm.apply_reading` in `llm.py`, `tests/test_llm.py` (the test that expects `NET14` to pass `prepare` turns round) | `make test` green; B has read the diff; `APPRENTICE_LLM=auto uv run apprentice learn try_grok ...` (point 4) shows the proposed codes in `skills/try_grok/skill.json` under `proposed_by_model` and not in `map`; `rm -r skills/try_grok`. The service on the VM laptop gets the change and `"auto"` only after B's researcher run, with a restart | The `lookup` part of `apply_reading` is skipped for today |
| 12:00 | D | Mazed table: how does an action call an HTTP endpoint or an MCP server, and from where; one test call to a public address | How it is done is written under point 7 by 12:45; go or no go at 13:30 | Default of point 7: no voice |
| 12:45 | B, A, VM | In Grok Build: `/observer teach hand_c, the screen is yours, A will demonstrate`; A demonstrates when the agent asks. Where it stumbles: `.grok/skills/observer/SKILL.md` | The agent prints the binding table, names what is proven and what is open, and its `lab try hand_c --reset` ends `ok`. Then `rm -r skills/hand_c`, reload the page | A person runs `lab watch start`, `lab watch stop`; the agent only reviews the result |
| 13:00 | C, VM | In Grok Build: `/connector book_invoice, the screen is yours`. Where it stumbles: `.grok/skills/connector/SKILL.md`, or the tool text in `mcp_server.describe_skill` | Three acceptance calls reported with record ids: one booked, one refused, one left for a person. `answers` in `skill.json` is still `[]`; then commit `skills/book_invoice`, push | `uv run apprentice mcp --call ...` by hand for the three cases |
| 13:15 | C, VM | `ls skills/` shows only `book_invoice`. A fresh Grok Build session with only the MCP tool: the two invoices of demo part 5, pasted from D's file | The first is booked with its number; the second, over 15,000 euros, is left for a person and not answered by the agent | Fix the words (`uv run apprentice lab describe book_invoice ...`), try once more; else `mcp --call` on stage |
| **13:30** | all, VM | **Checkpoint 1.** D runs the demo once from the "before starting" list | Cut lines 1 and 2 are green; commit, `git tag green-1330` | Role work stops at 14:15 at the latest, whatever state it is in; point 8 becomes "none" |
| 13:30 | B, C | Cut line 4, only if checkpoint 1 was green: a skill taught without an example record can be researched. `service.research_start` and `lab try` in `cli.py` fall back to the examples in `inputs[]`; in `service.learn` keep the old field names per control when there is no example | On a laptop with the key (on the VM laptop only while no record is being entered: `learn` opens the job database): `APPRENTICE_LLM=auto uv run apprentice learn try_noex --trace skills/book_invoice/trace.json` twice, and the field names in `skills/try_noex/skill.json` are English and the same both times; `make test` green; `rm -r skills/try_noex` | Show the names taken from the screen (`liefnr`, `beldat`) and say that the model names them |
| 13:30 | D | Pitch, five sentences; the 1,000 characters of the form; what is said honestly about limits | Read aloud once to the team in under 40 seconds | Use the "Close" of the demo script |
| 13:45 | A, VM | Only if 10:30 showed a recorder fault, after D's run: the change, `make build`, `make guest-update`, `make selftest`, `make research`, one hand teaching as `hand_d` | `SELFTEST PASSED`; the compare prints `same` for `hand_d`; `rm -r skills/hand_d`; commit, `git tag green-1400` | `git checkout green-1330 -- guest`, `make build`, `make guest-update`; the presenter keeps to the keyboard |
| **14:30** | all, VM | **Checkpoint 2.** Decide point 8. Default `check_supplier`: B moves the `$before` line in `compiler.compile_script` to just before the last press, menu or command key, with a test; on the VM laptop `git pull`, restart `make serve`, `APPRENTICE_LLM=off uv run apprentice learn book_invoice`; A teaches `check_supplier` with `{"supplier_no": "4711", "supplier_name": "Holzbau Maier GmbH"}` | `uv run apprentice mcp --call check_supplier '{"supplier_no":"4711","supplier_name":"Holzbau Maier GmbH"}'` ends `ok` twice in a row; with `"supplier_no":"9999"` it ends `needs_review` (dismiss that record); `make mcp-check` shows two skill tools; `make selftest` passes | `git revert` the compiler change, `git pull` and restart `make serve` on the VM laptop, `rm -r skills/check_supplier`, `learn book_invoice` again; no stretch |
| **15:30** | all, VM | **Feature freeze. Only fixes after this.** A: `make selftest`, `make research`. D: the demo twice, end to end | `SELFTEST PASSED`; two clean runs in a row; commit, `git tag green-1530` | `git checkout --no-overlay <the last green tag> -- src guest skills tests`, `make build`, restart `make serve`, `make guest-update`, `make selftest`, `make research`, run again. What was built after that tag is not shown |
| 16:00 | D | Point 10: someone reads `git log --stat` and watches the video; the repository is made public if that was decided; the form is filled in | The form shows the repository and the generated questions are answered | Leave it private and answer the fallback questions |
| **16:30** | A, D, VM | **Video.** A: VM snapshot. D: one screen recording of the demo run, at most 2 minutes (teaching sped up, the battery cut), uploaded; its address in the form | The address opens in a private browser window and plays | Upload the best rehearsal recording as it is |
| **17:15** | all, VM | **Rehearsal with a timer**, from the "before starting" list, on the display that will be used | Within the time an organizer named (point 1), twice | Drop part 4 to one sentence, then part 2 (pre-taught skill), then the agent's second invoice |
| 17:45 | D, A, VM | Last edit of the form; the "before starting" list once more; then `git add skills/book_invoice`, commit, push; `make serve` running, pill green | Form saved; `git status` clean; `ls skills/` shows what is shown and nothing else; record list as `make research` left it | The form keeps its last saved state |
| **18:00** | | **Build ends. Hands off.** | | |

The compare command for a skill taught by hand:

```bash
uv run python - hand_a <<'EOF'      # then the same with hand_b
import json, sys
def view(name):
    s = json.load(open(f"skills/{name}/skill.json"))
    return (sorted([(f["name"], f.get("role"), f["control"]["automation_id"], f["transform"], f.get("source")) for f in s["inputs"]], key=str),
            s["ignored_inputs"], (s.get("success") or {}).get("regex"))
a, b = view("book_invoice"), view(sys.argv[1])
print("same" if a == b else [x for x in a[0] + b[0] if x not in a[0] or x not in b[0]] or (a[1:], b[1:]))
EOF
```

The order of steps may differ in ways that are fine: `key F2` instead of a press on `Neu`,
the cross-check on `Brutto` one place later.

## Cut lines (drop from the bottom when behind)

1. **Must**: teach one task, send one record by API, send the CSV, show a rejection in the
   application's own words, show one record going to a person and being resolved.
2. **Must for the three-agent story**: the rules table on the page, with a click that opens
   the record behind a rule; an agent in Grok Build books one invoice through the MCP tool
   and hands the next one to a person.
3. **Should**: each role runs in Grok Build from one sentence; Grok names and describes
   fields; the script and contract are shown on the page; "always answer this way" is
   remembered.
4. **Could**: teach without an example record; per-skill OpenAPI shown in a client.
5. **Stretch**: one choice of point 8, only if 1 to 3 are green at 14:30; or the voice agent
   (area E): one expert call about one case is its minimum (VOICE.md, cut order).

## The demo (about 3.5 minutes as written, to be measured)

The seconds beside each part are estimates and add up to 3 minutes 25 seconds; nobody has
run it against a stopwatch. D measures each part at 10:45 and writes the numbers in. The
battery run live takes 100 seconds by itself, and the full sample CSV about 75, which is why
part 4 shows the table and part 5 uses the short CSV. If the slot is shorter, drop part 4
to one sentence, then replace part 2 by the pre-taught skill, then leave out the agent's
second invoice. The video for the form is at most 2 minutes: parts 1, 2 sped up, 3 and 5.

Layout: the VM with FIBU-EINGANG on the left, the Apprentice page on the right.

**Before starting, in this order:**

1. `ls skills/` shows `book_invoice` and nothing that is not shown. `git status --short
   skills/` shows nothing a role left uncommitted (that is committed in the role's row,
   never here, where it is mixed with what a rehearsal left).
2. `git checkout -- skills/book_invoice`: it discards every uncommitted change in the skill.
   A rehearsal leaves "Yes, always" and the `NET14` choice there, and then nothing in part
   5 goes to a person.
3. **Clear list**, then `make research` (100 seconds; it fills the evidence behind the rules
   table, which **Clear list** and `make selftest` both empty).
4. **Reset app data**. Reload the page and choose `book_invoice` in the skill list (the page
   opens on the alphabetically last skill). The example record is visible in the Teach box.

Do **not** delete the skill. Teaching again on stage replaces the bindings and the script and
keeps what the researcher and the connector left: the rules, their meanings and the
descriptions. Deleting the skill throws those away.

**1. The problem (20 s).** "This is the kind of program half of industry still runs on. It
books supplier invoices. It has a screen, labels like `LiefNr` and `ZlgBed`, and no API.
Somebody retypes every invoice."

**2. Teach it once (50 s).** Point at the example record on the page: "This is what our web
shop sends." **Start watching.** In the application: `Neu`, then key the record in: `4711`,
`RE-2026-1187`, `03.12.2026`, `1234,50`, `20 % Normalsatz`, `30 Tage netto`, `3100`, the
IBAN, the text. `Buchen`, answer `Yes`. **Stop.** Type every value; choose both drop-downs with the keyboard.
"It did not record a video or what I typed key by key. It recorded which control got which
value and what the program answered."

**3. What it understood (40 s).** Point at the table:

- `invoice_date` goes to `BelDat`, and it learned the date has to be turned around.
- `net_amount` goes to `Netto` with a decimal comma.
- `vat_rate: 20` means the option `20 % Normalsatz`; it worked out the other three rates
  without being shown them.
- `gross_amount` is never typed: the program computes `Brutto` itself, so it became a
  cross-check. Same for the supplier name.
- Done means the status bar says `Beleg ... gebucht`, and the number is captured.

Open the **Script** tab: "This is what runs from now on. PowerShell that ships with Windows.
No model. Read it, diff it, put it in version control."

**4. The researcher: what does the program refuse? (20 s).** Point at the table "What the
application was seen to do", filled by `make research` before the start. "One demonstration
only shows the good case. So a second agent plays with it: an unknown supplier, a wrong IBAN
check digit, the same invoice twice, a huge amount. It keeps the program's own sentence and
the record that proves it. Nobody wrote these rules down; the program told us." Click one
line: the record and the screenshot open. (With time to spare, press **Research the app**
instead: the program fills itself in fifteen times, one value changed each time, and the
lines are marked "seen in this run" one after the other. It empties the program's data when
it ends.)

**5. Now it is a service, for people and for agents (60 s).**

1. In Grok Build, pasted from D's file, because the tool needs every field and an agent that
   is missing one either asks back or takes it from the examples in the tool's schema:
   "Book this invoice: supplier 4711, Holzbau Maier GmbH, invoice RE-2026-1201 of 10 December
   2026, 480 euros net, 20 % VAT, payment terms NET30, cost centre 3100, IBAN
   AT611904300234573201, text Kanthölzer." The agent calls the `book_invoice` tool; the
   program types; "Beleg ... gebucht." Then: "And the next one from the same supplier,
   RE-2026-1202, same data, 15,000 euros net." The program asks its
   question; the agent reports that a person has to decide and does not answer it itself.
   Without an agent: **Reset app data** (the record keyed in while teaching is still in the
   program and the same one would be refused), then
   `uv run apprentice mcp --call book_invoice data/example_record.json`.
2. **Send batch** with `data/demo_short.csv`, loaded with the file button beside it: six
   rows of the sample CSV (one booked, bad IBAN, duplicate, ambiguous date, `NET14`, 12,500
   euros), four of which reach the screen. The application fills itself in; a row turns
   green. (The full `data/invoices.csv` has 16 rows and takes about 75 seconds.)
3. Rows turn red: "Bad IBAN checksum. We never taught it IBAN rules. The program's own check
   caught it and we report the program's own words." Duplicate invoice: same.
4. Rows turn amber, open three of them:
   - date `03/12/2026`: "March or December? It does not guess. It never touched the program."
   - `NET14`: "A code it has not seen. I pick `14 Tage netto` once. It remembers."
   - 12,500 euros: "The program asked a question it was never shown. It answered No, booked
     nothing and asks me. I say Yes, always." Send another large one: goes straight through.

**6. Close (15 s).** "One demonstration, fifteen experiments, one readable script, an
endpoint and an MCP tool. Three agents built that; none of them is needed to run it. The old
program keeps all its rules, and a person sees only what is actually unclear. Same approach
for any program with a screen: the recorder and the script runtime are the only parts that
know about Windows."

### What each part needs (state at 15:10)

For #16: what has to work for each part, and what has already run. Measured so far: a
scripted person keys the example in 10 seconds and a replay books in 7 (#15, on the VM); the
battery takes 100 seconds. A person teaching on stage takes about 40 seconds. The other
seconds above are still estimates; #16 measures them.

| Part | A (guest) | B (analysis) | C (service, page) | State |
| --- | --- | --- | --- | --- |
| 1. Problem | FIBU-EINGANG (#12) | | | Ready |
| 2. Teach | Recorder and worker (#13, #14) | `understand.py` (#2); Grok names fields only with a key in `.env` | Start watching, Stop, the example in the Teach box (#7) | Scripted people taught it on the VM in the tab style; mouse, keys, hasty and typos are still running (#15). A hand teaching live: point 6 |
| 3. What it understood | | `understand.py`, `compiler.py` (#2, #3) | Field table, steps, Script tab (#7) | Ready once part 2 has run |
| 4. Researcher | The VM run, `make research` | `research.py` (#4) | Rules table, click to the record, Research the app (#8) | Ran on the simulated application only; the real run is #4, after #15 |
| 5.1 Agent | The screen | | MCP tool and descriptions (#8); the MCP server set up in Grok Build | Code on `main`; not yet called against the VM (the 13:00 connector row) |
| 5.2 to 5.4 Batch and review | Replay | `transforms.py` (`Unclear`) (#1) | Send batch, review queue, chosen code and "Yes, always" (#6, #7) | Covered by the selftest's bulk and review steps; full `make selftest` pending (#15) |
| 6. Close | | | | Ready |

Area E (voice) adds nothing to this script. If E6 (#28) is green before the rehearsal, the
review in part 5.4 is done by call instead, as in `docs/knowledge/VOICE.md`, "Demo";
otherwise the page does it.

### Pitch (five sentences, about 38 seconds)

Half of industry still runs on old programs with a screen and no API, so people retype
every invoice. Apprentice watches a person do the task once and turns it into a contract and
a plain PowerShell script. A second agent tests it on a copy to learn what the program
refuses, in its own words; a third offers it as an API and an MCP tool. No model runs when a
record is booked, and whatever is unclear goes to a person, never a guess. Three Grok agents
built it; none of them is needed to run it.

### Form text

One-line pitch (133 of 140 characters):

> Teach an old Windows program once by doing the task; get a readable script, an API and an MCP tool, and a person for what is unclear.

"What does it do, and how does it work?" (989 of 1,000 characters):

> Apprentice turns an old Windows program that has a screen but no API into a service. A person does one task once, for example booking a supplier invoice. A recorder notes which control got which value and what the program answered. The analysis accepts a field mapping only if it reproduces what was typed, and writes a contract and a plain PowerShell script. A researcher agent experiments on a test copy and keeps what the program refuses or asks, quoting its own message with the record that shows it. A connector agent offers the task as an HTTP endpoint, an OpenAPI document and an MCP tool. Records go one at a time through a queue; the script types like a person and reads each field back. A record that does not fit, or a question the program was never seen to ask, goes to a person on the review page instead of being guessed. Grok reads the screen once while teaching, and the three agents run in Grok Build. No model runs when a record is booked, so every result can be audited.

### What we say plainly

- No model at run time is the design, not a gap: a script is the same every time, costs
  nothing per record and can be read and diffed.
- The code was written today, from 12:00. What existed before is knowledge: the design, five
  recorded demonstrations used as test input, and this demo script.
- Teaching has been tested on the VM by scripted people, in five ways of working; by a real
  hand only if point 6 says so.
- One application, one window per task, no grids as input, no pasting while teaching
  (`docs/ARCHITECTURE.md`, "Limits known today").

### If something breaks on the day

This table is complete for the stage on purpose; pairing and the network between the
machines are in `README.md`, "When something is wrong".

| Sign | Move |
| --- | --- |
| Pill red | In Windows: double-click `C:\apprentice\start-worker.cmd` (5 seconds). Still red: `make guest-pair` |
| Teaching produced a wrong mapping | Teach again (40 s): **Reset app data**, Start watching, key it in, Stop |
| Live teaching keeps going wrong | `git checkout -- skills/book_invoice`, reload the page: the committed skill with its rules is back (a click on a rule opens its record only if **Clear list** was not pressed since that commit; otherwise show the table and do not click). If git cannot help: `APPRENTICE_LLM=off uv run apprentice learn book_invoice --trace tests/traces/real_tab.json --example data/example_record.json` rebuilds bindings and script only; rules and descriptions come back with them only while `skill.json` is still there |
| Duplicate-invoice rejections on rows that should be booked | Data left over from a rehearsal. **Reset app data** before each run |
| A field reads back different from what was typed | Something took the focus in the VM; the record stopped as `needs_review` and nothing wrong was saved. Do not touch the VM during a batch; notifications off |
| The application is stuck on a dialog | Close it by hand, **Resume** |
| Every record fails | Windows locked the screen. Unlock, then **Enter again** on each failed record (**Resume** is there only while the page says `Queue paused`) |
| A click on a rule opens nothing | Its evidence record was cleared. `make research` |
| "Research the app" answers that the screen is in use | Wait for the queue to drain, or **Clear list**, then press again |
| Teaching hangs at "Working out what the screen means" | The model is slow or the network blocks it. It gives up after `XAI_TIMEOUT` seconds (45; 5 if nothing answers at all) and uses the demonstration alone. Phone hotspot, or `APPRENTICE_LLM=off` in `.env` and restart `make serve` |
| A row that should go to a person is booked | A remembered answer or a taught code is left in the skill from a rehearsal, or the model proposed the code (point 5). `git checkout -- skills/book_invoice`, `make research` |
| The agent does not see the tool | `make mcp-check` shows the same tools; in Grok Build `grok mcp doctor`. The service must be running |
| The projector changes the display scaling | Replay does not depend on coordinates. Teach again on the final display setup if teaching is shown live |
| Total failure | Play the 16:30 video and walk through `skills/book_invoice/run.ps1` |

### Questions to expect

- *Why not let the model drive the screen every time?* Cost and speed per record, and it may
  act differently tomorrow. A script is the same every time and can be audited.
- *What if the screen changes?* Controls are found by identity. If one is gone the script
  stops at that step with "Control not found" and a screenshot. In this task nothing has
  been booked by then, because `Buchen` is the last step. Teach again.
- *Only Windows forms?* The contract, queue and review flow are technology-neutral. A
  recorder and a runtime are needed per screen technology (UI Automation here; a 3270
  terminal would use screen text and keystrokes).
- *How do you know the rules are right?* Each one is the program's own message with the
  record and screenshot that produced it. An agent may add what it means, not what it says.
  What was measured beyond the battery, and what was not tested, is listed in
  `skills/book_invoice/RESEARCH.md`.
- *Can the agent do damage?* It can only send records through the same queue, and the
  program's checks apply to each. It cannot answer the program's questions on its own:
  that tool relays a person's decision. Experiments run only on a test copy.
- *Is the data safe?* Nothing leaves the machine at run time. At teaching time the model
  sees what the screen showed during the one demonstration (captions, list options, dialog
  and status texts) and the one example record.
- *Where is Grok in this?* It reads the screen once, while teaching, and the three roles
  run in Grok Build. Nothing calls a model when a record is booked: that is what makes the
  result auditable.
- *Was this built before today?* The code was not: the repository starts at 12:00 today.
  The design, five recorded demonstrations used as test input and this demo script were
  prepared before; everything that runs was written here.
- *What does not work yet?* A real hand has not taught it, only scripted ones. One window
  per task, no grids as input, no pasting while teaching. One application so far. The list
  is in `docs/ARCHITECTURE.md`, "Limits known today".
