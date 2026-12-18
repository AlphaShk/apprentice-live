# Teammate setup: install, connect to the VM laptop, use the board

This file is meant to be handed to a coding agent (Grok Build or another) on a
teammate's laptop: "Follow docs/TEAMMATE_SETUP.md". A person can follow it just as well.
It takes about 20 minutes, most of it waiting for the owner of the VM laptop.

## For the agent following this file

- Do the steps in order. After each step, run its **Check** and go on only if it passes.
- Steps marked **PERSON** need the human: a sign-in in a browser, a message to the owner, a
  password. Stop there, say exactly what the person has to do, and wait for them.
- Never type a password, PIN, passphrase or token yourself, and never print or send a
  private key (`id_ed25519` without `.pub`). The **public** key (`.pub`) is not a secret.
- Never run anything that changes the shared screen through the tunnel (list in step 8).
- At the end, give the person the report of step 10.

## What this sets up

```
 your laptop                         Tailscale (private network of the three laptops)
 ───────────                         ────────────────────────────────────────────────
 browser  ──> 127.0.0.1:8766 ─┐
 apprentice CLI / MCP ────────┤  SSH tunnel  ──>  VM laptop: service on 127.0.0.1:8765
 your agent (MCP tools) ──────┘  (key only)        └─> Windows VM: the one screen
```

One laptop (the **VM laptop**, owned by the team's owner) runs the Windows VM and the
service. You reach that service through an SSH tunnel inside Tailscale. Your key may do
exactly one thing on the VM laptop: forward to the service. Work that changes the screen or
the code goes through GitHub issues (step 9).

## 0. PERSON: what you need from the owner

Ask the owner for these four things (a chat message is fine):

1. The GitHub invitation to the repository, accepted by you.
2. The Tailscale invitation to the owner's network (an e-mail or a link).
3. The VM laptop's Tailscale name, which the owner gets with `make share-line`. It looks like
   `<machine>.<tailnet>.ts.net`. Below it is called `SHARE_HOST`.
4. Later (step 5): a "your key is added" from the owner.

## 1. Install the tools

| Tool | macOS | Linux | Windows |
| --- | --- | --- | --- |
| git, make | `xcode-select --install` | `sudo apt install git make` (or your distribution's) | git: `winget install Git.Git`; no make needed (use the commands in the Windows column below) |
| uv (Python and packages) | `curl -LsSf https://astral.sh/uv/install.sh \| sh` | the same | `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` |
| GitHub CLI (for the board) | `brew install gh` | see `https://cli.github.com` | `winget install GitHub.cli` |
| Tailscale | `brew install --cask tailscale-app`, or the Mac App Store | `curl -fsSL https://tailscale.com/install.sh \| sh` | `winget install Tailscale.Tailscale` |
| OpenSSH client | built in | built in (`openssh-client`) | built in on Windows 10 and 11 |

Installers that need an administrator password: **PERSON** types it.

**Check:** `git --version`, `uv --version`, `gh --version`, `tailscale version` (on macOS the
command may be `/Applications/Tailscale.app/Contents/MacOS/Tailscale version`), `ssh -V`
each print a version.

## 2. Clone and test (no VM needed)

```bash
git clone https://github.com/<owner>/<repo>.git && cd <repo>    # the owner sends the address
make setup            # Windows: uv sync
make test             # Windows: uv run pytest -q
```

If the clone asks for access: **PERSON** accepts the GitHub invitation, then
`gh auth login` (**PERSON** signs in in the browser), then clone again.

**Check:** the test run ends with `passed` and no `failed`. A simulated Windows worker stands
in for the VM, so everything on the host side (analysis, compiler, queue, page, connector)
can be changed and tested here without the tunnel.

Read `AGENTS.md` now: it holds the rules of this repository, including who owns which files.

## 3. Join the owner's Tailscale network

**PERSON:** open the owner's Tailscale invitation and sign in. Then start Tailscale (menu bar
or tray icon on macOS and Windows; `sudo tailscale up` on Linux) with the account that was
invited.

**Check:** `tailscale status` lists the VM laptop, and

```bash
tailscale ping <SHARE_HOST>
```

answers `pong`. If the VM laptop is not listed, you are in a network of your own: ask the
owner to invite the account you signed in with.

## 4. Your SSH key

```bash
ls ~/.ssh/id_ed25519.pub        # Windows PowerShell: Test-Path $HOME\.ssh\id_ed25519.pub
```

If it exists, use it. If not, make one:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -C "<your-name>"
```

`ssh-keygen` asks for a passphrase: **PERSON** chooses and types it (or presses Enter twice
for none). Then print the public key:

```bash
cat ~/.ssh/id_ed25519.pub       # Windows PowerShell: Get-Content $HOME\.ssh\id_ed25519.pub
```

**PERSON:** send that one line to the owner with the name you want to appear under (letters,
digits and dashes, no spaces). Only the `.pub` line, never the file without `.pub`.

The owner adds it on the VM laptop with
`sudo scripts/share-add-key.sh '<your .pub line>' <your-name>`.

## 5. Wait for the owner

Go on when the owner says the key is added and the service is running.

## 6. Open the tunnel

Leave this running in a terminal of its own (or as a background task of the agent):

```bash
make tunnel SHARE_HOST=<SHARE_HOST>
```

Without make (Windows, or no make installed):

```bash
ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o StrictHostKeyChecking=accept-new \
    -L 8766:127.0.0.1:8765 apprentice-share@<SHARE_HOST>
```

It prints nothing while it works; that is right (the account has no shell). Use `127.0.0.1`
exactly as written, not `localhost`: the key allows only that address. The first connection
records the VM laptop's host key; if your key has a passphrase, **PERSON** types it.

## 7. Check that you reach the VM laptop

In every other terminal, point the command line at the tunnel:

```bash
export APPRENTICE_PORT=8766          # Windows PowerShell: $env:APPRENTICE_PORT = "8766"
uv run apprentice guest status
uv run apprentice mcp --list
```

**Check:**

- `guest status` prints `worker : connected` and a `screen :` line (`free`, or what is using
  the screen right now). Do not paste this output anywhere: it shows the Windows account and
  addresses.
- `mcp --list` lists `book_invoice`, `apprentice_record`, `apprentice_review_queue`,
  `apprentice_answer`.
- **PERSON:** open `http://127.0.0.1:8766` in a browser: the Apprentice page of the VM laptop,
  with a green pill.

Your own `make serve` (port 8765, for work without the VM) must run in a terminal **without**
that export, or it tries to take 8766.

### Your agent and the shared tools

This repository already configures the MCP server for agents (`.grok/config.toml` for Grok Build). The server follows `APPRENTICE_PORT`, so start the agent
host **from a terminal where `APPRENTICE_PORT=8766` is exported**:

```bash
export APPRENTICE_PORT=8766
grok
```

In Grok Build check with `grok mcp doctor`. **Check:** ask the agent to call `apprentice_review_queue`; it answers with
the VM laptop's records. A record sent with the `book_invoice` tool is typed into the real
application on the VM laptop's screen, one at a time behind everyone else's.

## 8. What you may do through the tunnel

| Through the tunnel: yes | On the VM laptop only: never through the tunnel |
| --- | --- |
| The page: watch, review, answer a question, enter a record again | **Reset app data**, **Clear list**, teaching (**Start watching**, `lab watch`) |
| `mcp --call`, the MCP tools in your agent (records go through the queue) | **Research the app**, `make research`, `lab try`, `lab open` |
| `lab look` (what the application shows), `lab rules` | `make selftest`, `make guest-update`, `make deploy`, `make restart`, `guest exec`, `lab person` |
| `guest status` | The three roles (observer, researcher, connector) |

The service refuses some of the right-hand column while the screen is busy (with a sentence
that says why), but not all of it: the rest is the team's agreement. One screen, one record
at a time: a reset during someone's run wrecks it. If you need something from the right-hand
column, ask for it on the board.

## 9. The board: GitHub issues

The board is the project **Hackathon board**: `https://github.com/users/<owner>/projects/<n>` (the owner sends the address)
(the owner adds you to it). Its columns are Todo, In progress, Waiting for VM, Done; each card
is an issue of this repository. **PERSON:** open it once in the browser and, if it shows a
table, choose the Board layout (top left of the view) to see the columns.

```bash
gh auth login                                   # PERSON, once
gh auth refresh -h github.com -s project        # PERSON, once: lets scripts/board.sh move cards
gh issue list                    # what is open
gh issue list --label C          # your area (A, B, C or D, see AGENTS.md and docs/PLAN.md point 2)
```

Labels: `A`, `B`, `C`, `D` = whose files; `needs-vm` = needs the one screen; `blocked` =
waiting (say on what in a comment).

How an agent works an issue:

1. Take **one** issue and assign yourself: `gh issue edit <n> --add-assignee @me`, then
   `scripts/board.sh <n> "In progress"`.
2. Work only in that owner's files (`AGENTS.md`, "Workstream ownership"). `make test` green.
3. Commit, `git pull --rebase`, push.
4. If the change must be tried on the real screen: `gh issue edit <n> --add-label needs-vm`,
   `scripts/board.sh <n> "Waiting for VM"`, and say so in a comment. The owner (or the one agent on the VM laptop) runs
   `make deploy ISSUE=<n>`, which pulls, tests, restarts the service, runs the checks the
   change needs, and comments the result on the issue.
5. Comment the commit, the commands you ran and their verdict lines (passed or failed, record
   ids), then close it: `gh issue close <n>`. Issues become public with the repository:
   no addresses, account names, keys, tokens, or raw output of `guest status`, `guest exec`
   or the selftest. Closing moves the card to Done.
6. A new task you find: `gh issue create --title "..." --label <A|B|C|D>`, then
   `scripts/board.sh <n> Todo`.

## 10. Report to the person

When done, tell the person, in a few lines:

- tools installed and `make test` result;
- Tailscale: the VM laptop answers `tailscale ping`;
- tunnel open, `guest status` says `worker : connected`, `mcp --list` shows the four tools;
- whether the agent host was started with `APPRENTICE_PORT=8766` and sees the `apprentice`
  tools;
- `gh` signed in, and the open issues with their area's label.

## When something is wrong

| Sign | Cause | Fix |
| --- | --- | --- |
| `tailscale ping` times out, or the VM laptop is not in `tailscale status` | Not in the owner's network, or the VM laptop is asleep | Accept the owner's invitation with the same account; ask the owner to wake the laptop |
| `Permission denied (publickey)` | Your key is not added yet, or another key is used | Wait for the owner; `ssh -i ~/.ssh/id_ed25519 ...`; the owner checks `sudo scripts/share-add-key.sh --list` |
| `Connection refused` on port 22 | Remote Login is off on the VM laptop | The owner runs `sudo scripts/share-setup.sh --apply` |
| `bind [127.0.0.1]:8766: Address already in use` | A tunnel is already open, or something else uses 8766 | Close the old tunnel, or `make tunnel SHARE_PORT=8767` and `APPRENTICE_PORT=8767` |
| `channel ... open failed: administratively prohibited` | `localhost` was used instead of `127.0.0.1`, or another port | Use the command exactly as written |
| `The service is not running on port 8766` | The tunnel is not open in another terminal, or the service on the VM laptop is down | Start the tunnel; ask the owner to run `make restart` |
| `worker : NOT connected` | Windows in the VM is asleep or the worker stopped | Tell the owner (they wake Windows, sign in, start `C:\apprentice\start-worker.cmd`) |
| Your agent does not see the `apprentice` tools, or sees your own service | The agent host was started without `APPRENTICE_PORT=8766` | Quit it, `export APPRENTICE_PORT=8766`, start it again from that terminal |
| `409` with "The screen is in use..." | Someone else's run has the screen | Wait; `guest status` shows what has it |
