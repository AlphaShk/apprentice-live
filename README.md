# Apprentice

> **Fresh start, 18 December 2026.** Nothing below is built yet in this repository. This
> README describes the target, as the prototype before the event worked; `AGENTS.md`,
> "State", says what carries over and `docs/PLAN.md`, "Fresh start", in which order it is built.


**Show it a task once in an old screen-only application. It works out what the screen
means, writes a plain script that repeats the task, and serves that script as an API.**

Plenty of business software has a screen and nothing else: no API, no export, no
integration point. People retype data into it all day. Apprentice sits next to such an
application and:

1. **Watches** a person do the task once. It records which control got which value and what
   the application answered: control identity, not pixels.
2. **Understands** the screen: which incoming field belongs in which screen field
   (`invoice_date` goes to `BelDat`), how values must be written (`2026-12-03` becomes
   `03.12.2026`), which fields the application fills in itself and can serve as
   cross-checks, and how the application says "done".
3. **Writes a plain program**: a readable PowerShell 5.1 script plus a contract file. No
   model runs when the script runs. The same record always produces the same keystrokes.
4. **Serves it** over HTTP and as an MCP tool. Records are typed through the application's
   own screen, so every check it has still applies.
5. **Sends anything unclear to a person**: an ambiguous date, an unknown code, a question
   the application asks that nobody taught it. The person's answer can be remembered.

```mermaid
flowchart LR
  subgraph Teach["Teach (once, model used here)"]
    H[Person does the task once] --> R[Recorder: trace of controls, values, dialogs]
    R --> U[Understand: bind fields, learn formats, find cross-checks]
    U --> G[Grok: what the fields mean, names, descriptions]
    G --> C[Contract skill.json + script run.ps1]
  end
  subgraph Run["Run (every record, no model)"]
    A[HTTP, CSV or MCP tool] --> Q[Serial queue]
    Q --> P{Contract: is the record clear?}
    P -- no --> HR[Person]
    P -- yes --> S[run.ps1 types into the app's own screen]
    S --> O{What did the app say?}
    O -- confirmed --> OK[done + reference]
    O -- its own error --> REJ[rejected, in the app's words]
    O -- a question nobody taught --> HR
  end
  C --> Q
  HR -- answer, remembered --> C
```

The work of turning an application into a service is split into three roles. Each is a file
an agent reads plus a set of commands; a person can do any of them with the same commands.

| Role | Does | Leaves behind |
| --- | --- | --- |
| **Observer** | Watches one demonstration and checks that every binding is proven | `skill.json`, `run.ps1` |
| **Researcher** | Sends the demonstrated record again with one value changed at a time and keeps what the application answered | `rules` in `skill.json`, each with the record and screenshot that show it; `RESEARCH.md` |
| **Connector** | Makes the skill usable by callers and proves it by calling it like one | HTTP endpoint, OpenAPI document, MCP tool with the observed rules in its description |

What the agents leave is checked by code: a binding must reproduce what the person typed, a
rule must quote a record that reached the application, and a description can change words
but nothing the script does. Two steps from `skills/book_invoice/run.ps1`:

```powershell
# 6. BelDat <- invoice_date (date YYYY-MM-DD -> DD.MM.YYYY)
Set-UiText $app -Id 'Text4' -Type Edit -Value $v.invoice_date -Label 'BelDat'
# 10. cross-check: what the app shows in Brutto must equal gross_amount
if ($null -ne $v.gross_amount) { Assert-UiValue $app -Id 'Text6' -Type Edit -Expected $v.gross_amount -Label 'Brutto' -Field 'gross_amount' }
```

Where to read on: `AGENTS.md` (commands and rules for anyone changing the code),
`docs/ARCHITECTURE.md` (formats, how the two machines talk, known limits), `docs/knowledge/`
(how each part worked, and in `PROTOTYPE_STATUS.md` what the prototype verified and what not), `docs/PLAN.md` (the hackathon day and the demo).

## Reproduce it

Two machines are involved. The **host** (macOS, Python) runs the service. The **guest**
(Windows 11 in a VM) runs the old application, the recorder and a worker that takes commands
from the host. Only one laptop needs the VM.

### Without the VM (every teammate, 2 minutes)

Needs [`uv`](https://docs.astral.sh/uv/) and nothing else.

```bash
git clone https://github.com/AlphaShk/apprentice-live.git && cd apprentice-live
make setup                              # uv sync
make test                               # the whole suite; a simulated worker stands in for Windows
APPRENTICE_LLM=off uv run apprentice learn book_invoice    # rebuild the skill from its saved demonstration
git diff skills/                        # what your change to the analysis did to the skill
git checkout -- skills/                 # put the committed skill back
```

Three lines differ after every rebuild (`created` in `skill.json`, `# Taught` and
`# Compiled` in `run.ps1`); anything else is your change. Everything on the host (analysis,
compiler, queue, page, connector) can be changed and tested this way. Changes under `guest/`
are pushed and tried by whoever has the VM.

### With the VM (one laptop, 15 minutes the first time)

Needs: macOS, `uv`, the `dotnet` SDK (it compiles the Windows programs on the Mac;
`guest/dist/` is git-ignored, so `make build` is required after cloning), VMware Fusion or
UTM with a Windows 11 guest. In Windows: log in and stay logged in (a PIN-only account is
fine, no Windows password is used anywhere), screen lock off, sleep off, notifications off.
Nothing is installed in Windows: PowerShell 5.1 and .NET Framework 4.8 ship with it. On a
Windows you care about, take a VM snapshot first. Start the VM before `make serve`: the
service reads the VM networks once, when it starts, and refuses every other machine.

```bash
make setup         # Python dependencies
cp -n .env.example .env   # optional: XAI_API_KEY in it lets Grok read the screen while teaching; read once, when make serve starts
make build         # guest/dist/FibuEingang.exe (the demo application) and ApprenticeRecorder.exe
make serve         # terminal 1: service and page on http://127.0.0.1:8765, leave it running
make guest-pair    # terminal 2, once: prints the line to run in Windows
make selftest      # 6 minutes: scripted people teach, replay, run the sample CSV and review
```

**Pairing.** `make guest-pair` prints something like `irm http://<host-address-on-vm-network>:8765/p | iex`
(one line per VM network; if the first cannot connect, use the next) and keeps that address
open for 10 minutes. In Windows open PowerShell (Win+R, `powershell`,
Enter), paste the line, Enter. It downloads the Windows side to `C:\apprentice`, writes
`C:\apprentice\start-worker.cmd` (host address and the worker's token inside) and starts the
worker minimized. The pill in the page's header turns green within seconds. The address
answers once. Nothing else changes in Windows: that folder, the demo application's data in
`%LOCALAPPDATA%\FibuEingang`, screenshots on their way to the host in
`%TEMP%\apprentice-shots`, and one minimized window; no installation, no autostart. To
remove it, close the application and the worker window and delete the three folders.

| Later | Do |
| --- | --- |
| Worker window still open in Windows | Nothing. It retries every 2 seconds until `make serve` is up |
| Windows was restarted, or the window was closed | Double-click `C:\apprentice\start-worker.cmd` |
| You changed something under `guest/` | `make build` (C# only), then `make guest-update` |
| The host's address on the VM network changed | Restart `make serve` (it reads the VM networks once), then `make guest-pair` again |
| `var/guest_token` is gone | Restart `make serve` (it reads the token once), then `make guest-pair` |
| The worker should start with every Windows login | Put a shortcut to `start-worker.cmd` into the folder that `shell:startup` opens |

`make selftest` ends with `SELFTEST PASSED`. It clears the record list and the demo
application's data and leaves `skills/book_invoice` alone. Do not touch the VM while it runs.

### A booked invoice

`skills/book_invoice` comes with the repository, taught on the real guest. With the service
running and the pill green:

```bash
uv run apprentice lab open --reset                                   # the application, with empty data
uv run apprentice mcp --call book_invoice data/example_record.json   # "Beleg 2026-000001 gebucht."
```

The same call a second time is refused in the application's words (E013: already booked);
that is the application's rule, not an error. On the page: **Reset app data**, **Send
record** with the example record, then **Send batch** with the sample CSV
(`data/invoices.csv` produces every kind of outcome: booked, refused by the application,
handed to a person). Over HTTP (on data that already holds these invoices they are refused
with E013; `uv run apprentice lab open --reset` first for a clean run):

```bash
curl -X POST http://127.0.0.1:8765/api/skills/book_invoice/run -H 'Content-Type: application/json' -d @data/example_record.json
curl -X POST http://127.0.0.1:8765/api/skills/book_invoice/batch -H 'Content-Type: text/csv' --data-binary @data/invoices.csv
```

To teach it yourself instead: **Reset app data**, **Start watching** (it brings the
application up), key the example record into the application once (`Neu`, the fields,
`Buchen`, `Yes`), **Stop**. The record you keyed in is now booked: **Reset app data** before
**Send record**, or the example is refused with E013. Type every value and choose from the drop-downs with
the keyboard; pasting is not understood yet (`docs/ARCHITECTURE.md`, limits). Use another
skill name than `book_invoice` unless you mean to replace its saved demonstration.

### What the video shows

The prototype's video (3.5 minutes, not in this repository; the rebuild records its own as the
fallback for when the venue network is down) showed the three roles on the real VM and then a
small agent that books an invoice through the MCP tool. The same by hand, one role after the
other because there is one screen:

```bash
# observer: one demonstration becomes a contract
uv run apprentice lab open --reset
uv run apprentice lab watch start book_invoice --example data/example_record.json
uv run apprentice lab person            # a scripted person keys the record in; or do it by hand in the VM
uv run apprentice lab watch stop        # prints the binding table

# researcher: what does the application refuse?
make research                           # 15 experiments, about 100 seconds
uv run apprentice lab try book_invoice --set net_amount=9999.99 --reset
uv run apprentice lab rules book_invoice

# connector: the application as a tool
make mcp-check                          # the tools exactly as an agent sees them
uv run apprentice lab open --reset      # the experiment above left its record in the application
uv run apprentice mcp --call book_invoice data/example_record.json
uv run apprentice connect book_invoice  # endpoint, OpenAPI, MCP entry and rules on one screen
```

Teaching again keeps the rules and the descriptions and replaces bindings, script and the
saved demonstration. `git checkout -- skills/book_invoice` brings the committed skill back.

### The three roles as agents

The role files are `.grok/skills/<role>/SKILL.md`; each lists the commands the role may use
and what it must not do. Grok Build starts the connector with `uv run apprentice mcp`, which
needs `make serve` running. Never run two roles at once: there is one screen.

| | Grok Build |
| --- | --- |
| Project rules | `AGENTS.md` |
| Role files | `.grok/skills/<role>/SKILL.md` |
| Connector | `.grok/config.toml` |
| Check what was found | `grok inspect` (rules, skills, MCP servers), `grok mcp doctor` |
| Start a role | `/researcher book_invoice, the screen is yours`, or "act as the researcher for book_invoice, the screen is yours" |

Order: observer (a person demonstrates while it watches), researcher, connector. After
that any agent with the connector can be asked to "book this invoice: ...". Grok Build has
not been run on this repository yet, and no host has run a role from that one sentence
alone; `docs/knowledge/PROTOTYPE_STATUS.md` says exactly what was tried.

### When something is wrong

| Symptom | Cause | Fix |
| --- | --- | --- |
| Pill stays red | Worker window closed, or it shows `host unreachable` | Start `C:\apprentice\start-worker.cmd`; check `make serve` is running; `uv run apprentice guest status` |
| `Pairing is closed` in PowerShell | The 10 minutes passed, or the address was already used | `make guest-pair` again |
| `irm` cannot connect | Windows cannot reach that host address | Use the other line `guest-pair` printed; in Windows `Test-NetConnection <host-ip> -Port 8765` |
| `irm` is refused with 403 ("This service only answers the local machine and its virtual machines"), or the pill stays red although the worker window is open | The service read the VM networks when it started and this one was not there yet (VM started after `make serve`), or the network changed. `guest status` and `guest-pair` read the networks afresh, so they look right | Start the VM, restart `make serve`, then `make guest-pair` if the pill is still red |
| Another hypervisor, or a real Windows PC | The service answers loopback and the VM networks it recognises (Fusion, UTM) | Put this machine's address on that network into `.env`, e.g. `APPRENTICE_ALLOW_NETS="10.211.55.2/24"`, restart `make serve`, pair |
| Pasting the pairing line from automation fails | Fusion drops synthetic text events and some keys (`/`, `.`, Escape) | Put the line on the macOS clipboard and paste with Ctrl+V in the guest |
| Every record fails at once | Windows locked the screen, or something took the focus | Sign in and close what took the focus. The queue does not pause for this (**Resume** is on the page only while it says `Queue paused`): open each failed record and press **Enter again**, or send the records again |
| Worker window shows `Refusing path` | A skill name or path that would leave `C:\apprentice` | Skill names are lower-case letters, digits and underscores |
| A record stopped and the queue is paused | The application shows a dialog nobody taught | Close it by hand, **Resume** |
| A click on a rule opens nothing | Its evidence record is not in your record list. The list lives in `var/`, which is not in the repository, so this is the state after every clone, and after **Clear list**, `make clean` or `make selftest` | With the VM: `make research` (it runs the experiments again and writes the new record ids into `skill.json`). Without the VM nothing is wrong: the rules and what the application said are in `skill.json` |
| `make selftest` fails | The first failing line names the layer | Worker not connected: this table. Bindings or steps differ: `skills/selftest_*/trace.json` is kept after a failure, compare with `tests/traces/`. Replay not `ok`: open the record on the page, its script log and screenshot show the step. `Control not found`, or a CSV row differs: `.grok/skills/legacy-ui-powershell/SKILL.md` |
| Teaching hangs at "Working out what the screen means" | The model is slow or the network blocks it | It gives up after `XAI_TIMEOUT` seconds and uses the demonstration alone; `APPRENTICE_LLM=off` in `.env` and a restart of `make serve` take the model out |

To look inside Windows, `guest exec` runs PowerShell inside the worker, on the desktop
session. It is a development tool, gated by the worker's token, and no role may use it.

```bash
uv run apprentice guest exec "& C:\apprentice\guest\dist\ApprenticeRecorder.exe inspect --process FibuEingang"   # what UI Automation sees
uv run apprentice guest exec "Import-Module C:\apprentice\guest\LegacyUI.psm1; \$a = Connect-LegacyApp -ProcessName FibuEingang; Get-UiDialogs \$a"
```

### Working as a team (three laptops, one VM)

One laptop runs the VM, the service and the one screen: the **VM laptop**. The others reach
its service through an SSH tunnel inside a Tailscale network of the three laptops. The port
is for **using** the service; everything that **changes** the screen or the code goes
through an issue and runs on the VM laptop.

**Once, the owner of the VM laptop** (these change the Mac outside the repository; read
`scripts/share-setup.sh` before running it):

1. Install Tailscale on the three laptops (`https://tailscale.com/download`; an account is
   needed). The owner invites the two teammates into the owner's tailnet (admin console,
   Users, Invite), or shares the VM laptop with them; otherwise each lands in a network of
   their own and cannot see the VM laptop.
2. `sudo scripts/share-setup.sh` shows what it will do; `--apply` does it: a hidden account
   `apprentice-share` with no shell and no password anyone knows, SSH for that account only,
   by key only, allowed to forward to `127.0.0.1:8765` and nothing else, Remote Login on.
3. Each teammate sends the one line of their `~/.ssh/id_ed25519.pub` (a public key is not a
   secret; make one with `ssh-keygen -t ed25519` if there is none).
   `sudo scripts/share-add-key.sh '<that line>' <their-name>` adds it (`--list`,
   `--remove <their-name>`).
4. With `make serve` running: `sudo scripts/share-setup.sh --check` proves the tunnel works
   and that nothing else does (no other port, no command, no password login, no other
   account). `make share-line` prints the line for teammates.
5. After the event: `sudo scripts/share-setup.sh --remove` undoes all of it.

**Each teammate**: hand `docs/TEAMMATE_SETUP.md` to your coding agent ("Follow docs/TEAMMATE_SETUP.md"); it covers installing, Tailscale, the key, the tunnel and the board. In short, in your own clone (README, "Without the VM" first):

```bash
make tunnel SHARE_HOST=<the name make share-line printed>     # leave it running
export APPRENTICE_PORT=8766                                   # in every other terminal
uv run apprentice guest status                                # worker : connected
uv run apprentice mcp --list                                  # the tools, as an agent sees them
```

Then open `http://127.0.0.1:8766` in a browser: the page of the VM laptop. Without `make`
(Windows, for example): `ssh -N -L 8766:127.0.0.1:8765 apprentice-share@<name>`, and
`$env:APPRENTICE_PORT=8766` in PowerShell. Use `127.0.0.1`, not `localhost`: the key allows
exactly that address.

Your own `make serve` on 8765 stays free for work without the VM; start it in a terminal
**without** the export, or it tries to take 8766. An agent host (Grok Build)
reaches the shared service only if it was started from a terminal where
`APPRENTICE_PORT=8766` is exported, because it starts `uv run apprentice mcp` itself
(`.grok/config.toml`). `mcp --list` on the command line does not prove that;
the server writes `apprentice MCP server: proxying http://127.0.0.1:8766` to its log in the
agent host, and `apprentice_review_queue` then lists the VM laptop's records.

**Through the tunnel:** the page (watch, review, answer), the MCP tools and `mcp --call` (a
record goes through the queue, one at a time), `lab look`, `lab rules`. (`lab shot` saves
the picture on the VM laptop, not on yours: look at it on the page instead.)

**Not through the tunnel, on the VM laptop only:** **Reset app data**, teaching (`lab watch`),
the battery (`make research`, **Research the app**), `make selftest`, `make guest-update`,
`guest exec`, `lab open`, `lab try`, `lab person`, and the three roles. This is an agreement,
not a lock: the service refuses only to start or reset the application, update the worker
or run `lab person` while something has the screen (a demonstration, a record entered or
waiting, the battery), with a sentence that says what has it; `guest status` prints it as
`screen :`. Otherwise these commands go through the tunnel. Only the `/guest/dev/` commands (`guest exec`,
`guest-update`, `lab person`) answer 401 from another laptop, because the worker's token
stays on the VM laptop. The roles read and write `skills/` on the machine they run on, and
only the VM laptop commits `skills/`.

**The board** is this repository's GitHub issues, shown as columns (Todo, In progress,
Waiting for VM, Done) on the project "Hackathon board"
(`https://github.com/users/AlphaShk/projects/3`); `scripts/board.sh <n> "<column>"` moves a
card. Labels `A`, `B`, `C`, `D` say whose area an
issue is in (`docs/PLAN.md` point 2), `needs-vm` that it needs the one screen, `blocked` that
it waits on something. To get your change onto the VM: push, put `needs-vm` on the issue,
and the person (or the one agent) at the VM laptop runs

```bash
make deploy ISSUE=<number>
```

It refuses while the screen is in use or the working tree has uncommitted changes, then
pulls, runs the tests, restarts the service in the background (`var/serve.log`; a
`make serve` in a terminal has to be stopped there once), runs `build` and `guest-update`
after a change under `guest/`, `selftest` and `research` after a change to the Windows side
or the replay path (`CHECK=full` or `CHECK=none` to choose), and comments a short summary on
the issue: verdict lines only, with addresses and account names taken out; the full output
stays in `var/deploy.log`. Before the selftest it also refuses while records wait for a
person, because the selftest clears the record list. Never deploy from another laptop.

On the VM laptop the service then runs in the background (`var/serve.log`). After a change
to `.env`, `make restart` restarts it (refused while the screen is busy); do not start
`make serve` beside it.

What it does not protect: the service has no key of its own. Whoever is let in through
the tunnel can do everything the page can, including **Reset app data**. The tunnel is
the key, so keys are given only to the team, and the Tailscale address range is **not**
put into `APPRENTICE_ALLOW_NETS`.

## Extend it

**A second task in the same application** has not been tried yet (`docs/knowledge/PROTOTYPE_STATUS.md`). It
should need no code if it uses only kinds of control the replay knows and ends in a
confirmation that changes from run to run (a number, a time). A task whose confirmation is
always the same text (the planned `check_supplier`) first needs the change in
`compiler.compile_script` that `docs/PLAN.md` names.

1. `make serve`, pill green, nobody else on the screen. Write the record as a caller would
   send it: `data/<task>_example.json`.
2. `uv run apprentice lab watch start <name> --example data/<task>_example.json`, do the
   task once in the application, `uv run apprentice lab watch stop`. Or on the page: skill
   name, example record, **Start watching**, **Stop**.
3. Read the table `lab watch stop` prints: every field you typed says `demonstrated`;
   `by elimination` means the last free field was given to a control you did not touch, so
   confirm it; fields the application fills in say `cross-check, not typed`; and there is no
   note that the application showed no confirmation. The steps and the text for "done" are
   not in that table: read them on the page under **What it learned**, or in the numbered
   comments of `skills/<name>/run.ps1`. There must be no `key` or `menu` step you did not
   mean.
4. `uv run apprentice lab try <name> --reset`, then once more without `--reset` if the task
   may be repeated on the same data (`--reset` restarts the application, which hides a
   confirmation that never changes). Both must end `ok`.
5. `uv run apprentice lab research <name>`, then `lab describe`, `mcp --list` (the tool is
   there without a restart) and `connect <name>`. Commit `skills/<name>/`.

If something is not recorded or not replayed, the table "Where things go" in `AGENTS.md`
names the file for each kind of change, and the commands to run after it.

**A second application** is prepared for, not finished. Contract, queue, review and
connector do not know which application they serve. What works today: start the program in
Windows and teach with `POST /api/teach/start` and
`"app": {"process": "<name>"}` in the body next to `name` and `example`; the page, `lab
open` and `lab look` still address the demo application, and the worker only starts
executables under `C:\apprentice`. List the process in `APPRENTICE_SANDBOX_APPS` only if it
is a test copy the researcher may write test records into. First look at what UI Automation
shows (`inspect --process <name>`, above): WinForms and Win32 controls work; a program that
draws its own controls, or a terminal, needs its own recorder and runtime behind the same
trace and step formats (`docs/ARCHITECTURE.md`).

## What is in the repository

```
src/apprentice/          host service (Python, FastAPI)
  understand.py            trace -> contract: bindings, formats, cross-checks, success signal
  transforms.py            closed vocabulary of value conversions; raises Unclear instead of guessing
  compiler.py              contract -> run.ps1
  llm.py                   Grok: names, descriptions, lookup proposals (teaching time only)
  service.py               skills on disk, serial queue, review and "remember this" logic
  research.py              the researcher's experiments and the evidence check for rules
  mcp_server.py            MCP connector: one tool per skill, built from the contract
  api.py, web/index.html   HTTP surface and the single page
  cli.py, selftest.py      the `apprentice` command; the end-to-end check on the real guest
guest/                   everything that runs inside Windows
  legacy_app/              FIBU-EINGANG 2.3, the demo target: a screen and no API
  recorder/                ApprenticeRecorder.exe: watches one demonstration, writes a trace
  LegacyUI.psm1            PowerShell runtime the generated scripts call
  worker.ps1               runs on the Windows desktop, takes commands from the host
  tests/demo_human.ps1     the scripted person used by `make selftest` and `lab person`
skills/book_invoice/     what was learned: skill.json, run.ps1, trace.json, example.json, RESEARCH.md
.grok/skills/            role files: observer, researcher, connector; legacy-ui-powershell for replay failures
data/                    the example record, a CSV that produces every kind of outcome, and a short one for the demo
.env.example             settings to copy to .env: model key and address, APPRENTICE_LLM, APPRENTICE_ALLOW_NETS, APPRENTICE_SANDBOX_APPS
tests/                   run without Windows; tests/traces/ are recordings from the real guest
docs/                    ARCHITECTURE.md, PLAN.md, TEAMMATE_SETUP.md, knowledge/ (GUEST, ANALYSIS, SERVICE, DEMO_APP, PROTOTYPE_STATUS)
```

Not in the repository: the scripts that cut the video (they were written for one machine,
and their logs hold raw command output with the Windows account name and host addresses), and
everything under `var/` (queue database, screenshots, the worker's token).
