# Architecture

## Two machines, one direction of calls

```
 host (macOS)                                   guest (Windows 11, VMware Fusion)
 ┌──────────────────────────────┐               ┌───────────────────────────────────┐
 │ apprentice serve  :8765      │  long-poll    │ worker.ps1  (on the user's desktop)│
 │  web page, /api, queue       │◄──────────────│   LegacyUI.psm1  -> legacy app     │
 │  skills/<name>/skill.json    │  results,     │   ApprenticeRecorder.exe (teaching)│
 │  skills/<name>/run.ps1       │  screenshots  │   C:\apprentice\skills\...\run.ps1 │
 └──────────────────────────────┘               └───────────────────────────────────┘
```

The worker only makes outbound HTTP calls to the host (`GET /guest/poll`, `POST /guest/result`,
`POST /guest/blob/<name>`), so the guest needs no open port. It must run **on the logged-in
desktop**: a process started as a service or over SSH lands in a session without a desktop,
where UI Automation finds no windows.

It gets there by **pairing**: `apprentice guest pair` opens the address `/p` for ten minutes
and prints one line per VM network (`irm http://<host>:8765/p | iex`) for a person to run in
PowerShell on the Windows desktop. The address answers once with a script that installs `C:\apprentice`,
writes `start-worker.cmd` (host address and token inside) and starts the worker. No Windows
password, no VMware credentials, no remote-execution service. The paired worker is the only
way into Windows: an earlier route through `vmrun` was removed before `mvp-demo`, because its
guest operations need a Windows password and a PIN-only account has none. `VMX_PATH`,
`VM_PASSWORD`, `GUEST_USER` and `GUEST_PASSWORD` in an old `.env` are no longer read.

The worker accepts a fixed set of commands: `ping`, `put_file`, `launch_app`, `close_app`,
`inspect`, `record_start`, `record_stop`, `run_script`, `screenshot`, `update`, `shutdown`.
`launch_app` takes `{exe, process, reset, args}`: `exe` under `guest\` (default
`dist\FibuEingang.exe`), `args` a list of `/switch` arguments; without `args` a reset starts
FibuEingang with `/reset` as before. The host fills them from `apprentice/apps.py`.
`put_file` cannot write outside `C:\apprentice`, and `run_script` runs only files under it.
Together these two run whatever script the host sends: that is how a learned `run.ps1`
gets executed, and `apprentice guest exec` (development only; like every command it waits its
turn on the link to the worker, so it waits while a record is running) uses the same pair. The guard
is therefore the token and `api.only_local`, not the command list: whoever holds
`var/guest_token` and sits on the host or the VM network controls the Windows desktop.
`update` stops the application and the recorder, downloads `/guest/bundle.zip`, unpacks it
and ends the worker with exit code 42, which `start-worker.cmd` answers by starting it again.

## Teaching

1. `record_start` launches `ApprenticeRecorder.exe record --process <name>`.
2. The recorder installs low-level mouse and keyboard hooks (it injects nothing into the
   target) and re-reads the target's controls through UI Automation at every click and
   command key, plus shortly after, to catch the application's reaction. What an input was
   aimed at (window under the pointer, window with the focus) is noted inside the hook, at
   the instant it happens; reading the screen takes a few hundred milliseconds, and by then
   a clicked dialog can be gone. Text changes count as the person's only where keys went in;
   everything else that changes is the application's doing.
3. `record_stop` returns the **trace**.

### Trace format (`skills/<name>/trace.json`)

```jsonc
{
  "app": {"process": "FibuEingang", "exe": "C:\\...", "window_title": "FIBU-EINGANG 2.3 - Mandant 001"},
  "initial": {"windows": [{"key": "main", "title": "...", "main": true,
     "controls": [{"key": "main/Text4", "automation_id": "Text4", "name": "BelDat:",
                   "control_type": "Edit", "rect": [x, y, w, h], "enabled": false, "value": "",
                   "options": ["..."]}]}]},
  "events": [
    {"type": "click",  "target": {"key": "main/Command1", "control_type": "Button", "name": "Neu   F2", "window": {"main": true}}},
    {"type": "change", "target": {"key": "main/Text1", ...}, "old": "", "new": "4711", "by": "user"},
    {"type": "key",    "key": "TAB", "mods": [], "target": {...}},
    {"type": "change", "target": {"key": "main/Text2", ...}, "old": "", "new": "Holzbau Maier GmbH", "by": "app"},
    {"type": "window_opened", "window": {"key": "#32770|FIBU-EINGANG", "title": "FIBU-EINGANG",
                                         "text": "Beleg buchen?", "buttons": [{"name": "Yes", "automation_id": "6"}]}},
    {"type": "click",  "target": {"automation_id": "6", "control_type": "Button", "window": {"main": false}}},
    {"type": "change", "target": {"key": "main/StatusBar1", ...}, "new": "Beleg 2026-000001 gebucht.", "by": "app"}
  ]
}
```

`by` separates what the person did from what the application did in response. That
distinction is what makes cross-checks and the success signal learnable. Plain typing is not
logged key by key; the resulting value is, once the person moves on.

## Understanding (`understand.py`, deterministic)

| Question | How it is answered |
| --- | --- |
| Which incoming field feeds which screen field? | For every field the person filled and every value in the example record, try every chain in the transform vocabulary; keep chains that reproduce the typed text exactly. Assign greedily by score. |
| How is the value written? | The chain that matched: `date YYYY-MM-DD -> DD.MM.YYYY`, `decimal ","`, `map`, `bool`, ... |
| What about drop-downs? | The incoming code is bound to the option label it shares a number with (`20` with `20 % Normalsatz`). If each option carries its own unique number the whole table is inferred; otherwise only the demonstrated pair is known. |
| What does the app compute itself? | A control changed `by: app` whose value matches an unused incoming field becomes an `expect` step: a cross-check, not an input. |
| How does the app say "done"? | The last `by: app` change of a status bar after the person's final action; digits become a capture group for the reference. |
| What is the label of a control? | Its UI Automation name, else the nearest caption to the left or above. |

Then `llm.enrich` asks Grok for the meaning: title, description per field, English names when
no example record was given, and lookup entries nobody demonstrated. `apply_reading` keeps a
proposal only if it points at an option the screen really offers and does not contradict the
demonstration; such entries are stored under `proposed_by_model`.

## Contract (`skills/<name>/skill.json`)

```jsonc
{
  "name": "book_invoice",
  "app": {"process": "FibuEingang", "exe": "C:\\apprentice\\guest\\dist\\FibuEingang.exe"},
  "inputs": [
    {"name": "invoice_date", "label": "BelDat", "type": "date", "required": true, "role": "input",
     "control": {"automation_id": "Text4", "control_type": "Edit", "index": 1},
     "transform": [{"op": "date", "in": "%Y-%m-%d", "out": "%d.%m.%Y"}]},
    {"name": "gross_amount", "label": "Brutto", "role": "check", "required": false, ...}
  ],
  "ignored_inputs": ["currency"],
  "steps": [
    {"do": "press",  "target": {"automation_id": "Command1"}, "label": "Neu F2"},
    {"do": "type",   "target": {"automation_id": "Text4"}, "input": "invoice_date"},
    {"do": "select", "target": {"automation_id": "Combo1"}, "input": "vat_rate"},
    {"do": "key",    "key": "TAB", "why": "leave the field"},   // only before an expect, see below
    {"do": "expect", "target": {"automation_id": "Text6"}, "input": "gross_amount"},
    {"do": "dialog", "title": "FIBU-EINGANG", "text": "Beleg buchen?", "press": {"automation_id": "6", "name": "Yes"}}
  ],
  "success": {"target": {"automation_id": "StatusBar1"}, "regex": "^Beleg ([\\d\\-./]+) gebucht\\.$"},
  "answers": [{"match": "W*: Betrag über Freigabegrenze (*).\nTrotzdem buchen`?", "press": "Yes",
               "question": "W101: ...", "taught": "2026-12-18T..."}]
}
```

Step kinds: `press`, `type`, `select`, `check`, `expect`, `key`, `menu`, `dialog`, `tab`.
A `tab` step is a click on a tab page's tab (`{"do": "tab", "target": {"name": "Billing",
"control_type": "TabItem"}}`): the fields of a page exist on screen only while it is selected,
so replay clicks the tab and confirms it is selected before the next field.
Pressing Tab between fields is not a step (the next `type` focuses its own control). The exception is
the Tab or click with which the person left a field just before the application filled in
another one that is cross-checked: many programs compute on leaving, so that leave is
replayed as a `key` step in front of the `expect`.
`compiler.py` turns the contract into `run.ps1`; the same contract always gives the same
script, apart from the `# Compiled` time stamp in its header.

## Running one record

1. `prepare(spec, record)` applies the transform chains. Any problem (unknown field, missing
   required field, value that does not fit, unknown code) makes the record `needs_review`
   **before the application is touched**.
2. The queue sends `run_script` with `{"values": {...screen-ready...}, "answers": [...]}`.
3. `run.ps1` runs inside the worker process. For each step it focuses the control, sends real
   keystrokes, and reads the control back. Before each step it checks for a window nobody
   taught it about.
4. It ends in exactly one of:

| Status | Meaning | Decided by |
| --- | --- | --- |
| `ok` | The application showed its taught confirmation | `Wait-UiSuccess` |
| `rejected` | The application showed a one-button message that was not part of the task | `Resolve-UiUnknownDialog`; the message is the app's own text |
| `needs_review` | A question with several buttons nobody answered, a cross-check mismatch, a field that reads back differently, or no confirmation | several; a screenshot is attached |
| `error` | The script could not operate the app (control gone, app missing) | `Invoke-UiRun` |

An untaught question is declined with the dialog's negative button (No, Nein, Cancel, ...) so
nothing is saved; if there is no such button the dialog is left open and the queue pauses.

## Learning from the review queue

`POST /api/jobs/<id>/retry` accepts any of:

- `{"record": {...}}` corrected data,
- `{"mapping": {"field", "code", "option"}}` adds a lookup entry to the contract,
- `{"answer": {"question", "press", "always"}}` answers the application's question for this
  record, or for all future records when `always` is true (stored in `answers`).

## Researching the application (`research.py`)

A demonstration shows one record that worked. `POST /api/skills/<name>/research` (page:
**Research the app**; command line: `apprentice lab research <name>`) sends the demonstrated
record through the learned script again, with one typed value changed per experiment:

| Field looks like | Tried |
| --- | --- |
| any | the record as demonstrated (must be accepted, or nothing else is tried); the same record a second time |
| a number in text (`4711`) | a number of the same length that was never seen |
| a date | 25 years back, 9 years ahead |
| an amount | zero, negative, a hundred times larger |
| a lookup | every other code the contract knows (codes nobody taught are not invented) |
| an IBAN | the same account with wrong check digits |
| free text | the same text repeated to over 120 characters |
| a check box | the other state |

Experiments go through the same queue as every other record, one at a time. The demo
application's data is emptied before each one (except the repeat of the same record, which
is how a duplicate rule is found) and at the end. An experiment that ends with
a question is dismissed, so the review queue holds only real cases. Progress is under
`research` in `/api/state`.

Whatever the application answered that was not a plain confirmation becomes a rule in the
contract:

```json
"rules": [{
  "id": "E012", "field": "iban", "outcome": "rejected",
  "tried": {"iban": "AT001904300234573201"},
  "what": "the same account number with wrong check digits",
  "app_says": "Fehler E012: IBAN ungültig (Prüfziffer).",
  "meaning": "",
  "evidence": {"record": "90de6964c6", "screenshot": "shot-....png"},
  "source": "observed"
}]
```

`outcome` is `rejected` (the application refused), `asks` (it asked a question, `buttons`
lists the choices), `differs` (it showed another value than the record said) or `stopped`.
`app_says` is never written by a model. `meaning` may be (`POST /api/skills/<name>/rules`,
`apprentice lab rule`), and that call is refused unless it names a record that reached the
application and quotes it (`check_evidence`). Rules survive `apprentice learn`; they are
about the application, not about one reading of the demonstration.

Experiments save test records, so they run only against an application that is known to be
a test copy: the demo application, or a process named in `APPRENTICE_SANDBOX_APPS`. The
service refuses the battery on anything else and `apprentice lab try` refuses its own runs;
the ordinary run endpoint is not an experiment and is not checked.

Other lab calls: `GET /api/lab/screen` (controls with identity, label and value),
`POST /api/lab/screenshot`, `POST /api/skills/<name>/describe` (title, description and field
meanings; nothing a script uses). What `describe` was given is also kept under `words` in the
contract, so that teaching again or `apprentice learn` can put it back, as they do for `rules`.

## Connector (`mcp_server.py`)

`apprentice mcp` is an MCP server on stdio (official Python SDK, low-level `Server`). It is a
proxy over the HTTP service and calls no model. Tools are recomputed on every `tools/list`,
so a newly taught skill appears without a restart:

| Tool | Does |
| --- | --- |
| `<skill name>` | one per skill; `inputSchema` is the contract's record schema; the description is built from the title, the outcomes and the observed rules |
| `apprentice_review_queue` | records waiting for a person |
| `apprentice_record` | one record's state |
| `apprentice_answer` | relays a person's answer to the application's question; refuses a button that was not offered |

A result is one JSON text: `status`, `message`, `reference`, `record_id`, and when present
`problems`, `question`, `buttons`, `mismatch`, plus `next`, one sentence on what the calling
agent should do. `rejected` and `needs_review` are results, not errors.

`apprentice mcp --list` and `apprentice mcp --call TOOL '{...}'` start the same server as a
child process and talk to it with the SDK's client: the check that the protocol path works.

## Voice gateway

Area E (owner tdmerci) is a voice agent on Mazed, built as a **separate small service**.
It does not change `service.py`, `api.py` or `only_local`. Nothing in area E is reachable
from the internet. The agent and the person's phone both connect out to LiveKit; the
agent's tools call the gateway on 127.0.0.1. The gateway listens at `VOICE_PORT` (default
8770) and talks to the main service only through its public HTTP API on
`127.0.0.1:APPRENTICE_PORT`, the same way `mcp_server.py` does.

Every gateway request needs the header `X-Voice-Key` equal to `APPRENTICE_VOICE_KEY`. The
gateway is not meant for every local process; loopback is not exempt. Without that
variable set, the gateway refuses to start.

The agent is used in two ways, for records that need a person. An **expert** (an
accountant, an approver) joins a room to clear up what the service could not decide, and a
**submitter** (whoever has the invoice) joins to supply a missing value, or one the
application refused. The conversation is in English, and Percept-1 speaks English only.
The application's own words stay unchanged, and the English rendering is used only for
speaking. A relayed decision always names the application's original option or button.
The person decides; the agent relays. That is the same principle as `apprentice_answer`.

How a person joins a room, how the agent speaks, and the demo are in
`docs/knowledge/VOICE.md`. This section is the contract: the case, the decision, and the
routes.

### A case

One record waiting for a person, as the gateway gives it to the agent. The full record is
not in the case. The agent gets the summary only.

```json
{
  "id": "<job id>",
  "skill": "book_invoice",
  "kind": "format",
  "route": "submitter",
  "summary": "Papier & Druck Wien, invoice PD-2026-0431, 75.50",
  "app_language": "de",
  "text": "'invoice_date' (BelDat): date '03/12/2026' is not in the taught format YYYY-MM-DD.",
  "text_source": "service",
  "text_en": null,
  "field": "invoice_date",
  "label": "BelDat",
  "value": "03/12/2026",
  "answer": "option",
  "options": [
    {"say": "2026-12-03", "say_en": null, "send": "2026-12-03"},
    {"say": "2026-03-12", "say_en": null, "send": "2026-03-12"}
  ],
  "may_always": false,
  "since": "<when the record started waiting>"
}
```

- `id` is the job id. `since` is when that record started waiting.
- `kind` is one of `format`, `missing`, `unmapped`, `question`, `mismatch`, `refused_fixable`.
- `route` is `expert` or `submitter`.
- `text_source` is `application` when `text` is the application's own words, never rewritten,
  and `service` when `text` is the service's own sentence.
- `text_en`, and each option's `say_en`, are English renderings used only for speaking.
  They are present only when `text_source` is `application` and `app_language` is not
  `"en"`; otherwise they are null. The gateway makes them with Grok when `XAI_API_KEY` is
  set, cached per text, and they are marked as translations. They are never stored, relayed
  or logged as the application's words.
- `answer` is `option` or `value`. For `option` the person picks one of `options`: `say` is
  what is read out, in the application's words for its own options, and `send` is what is
  relayed. For `value` the person gives a new value and `options` is empty.
- `summary` is built from the skill's `summary_fields` (below). `app_language` is the
  application's language.

### A decision

What the agent relays after the person answered and confirmed. One of these two objects:

```json
{
  "option": "<one send value>",
  "always": false,
  "call_id": "<the call>",
  "heard": "<what the person said, at most 200 characters>"
}
```

```json
{
  "value": "<text>",
  "always": false,
  "call_id": "<the call>",
  "heard": "<what the person said, at most 200 characters>"
}
```

`option` is used when the case's `answer` is `option`, and it is one `send` value from that
case. `value` is used when the case's `answer` is `value`. `heard` is at most 200 characters.
`always` is true only when the case's `may_always` is true.

### From a job to a case

These rules are the whole mapping.

| Kind | The job | Route | Answer |
| --- | --- | --- | --- |
| `format` | `needs_review` at intake, problem kind `format` | submitter | `option` for an ambiguous date: both readings, in ISO form. `value` for every other format problem |
| `missing` | `needs_review` at intake, problem kind `missing` | submitter | `value` |
| `unmapped` | `needs_review` at intake, problem kind `unmapped` | expert | `option`. The options are the problem's `options`: the control's options, in the application's words |
| `question` | `needs_review`, with `question` and `buttons` | expert | `option`. `text` is the question, `text_source` is `application`, and the options are the buttons |
| `mismatch` | `needs_review`, with `data.field` and `data.app_value` | expert | `option`. `use_application` only when that value can be turned back into the record's form without guessing; otherwise only `hold` |
| `refused_fixable` | `rejected`, and its message matches one of the skill's `rules` whose `outcome` is `rejected` and which names a `field` | submitter | `value`. `text` is the application's message. On the demo skill this is E012 (`iban`) and E002 (`supplier_no`) |

`text_source` is `service` for `format`, `missing` and `unmapped` (the service's problem
sentence) and for `mismatch` (the service's comparison). It is `application` for `question`
and `refused_fixable`.

For a mismatch, `use_application` is offered only when the application's value can be turned
back into the record's form without guessing: text as it is, or a decimal field by undoing
its `decimal` op's separators. Otherwise only `hold` is offered. The application's value
comes from the job's `data.app_value`, and the field from `data.field`. These are the names
the read-back writes (`docs/knowledge/GUEST.md`, `Assert-UiValue`).

Anything else stays on the review page and is never offered in a room: a problem of kind
`incomplete`, `unknown_field` or `option`, a job in `error`, and a job that was `dismissed`.

`may_always` is true for `question`, unless the question matches one of the skill's
`never_always` patterns. The default patterns are `*Freigabe*`, `*approval*` and `*limit*`
(`*` matches any text). Every other kind has `may_always` false. An `unmapped` answer
becomes a lookup entry, which is remembered anyway. A `format`, `missing`, `mismatch` or
`refused_fixable` answer is about this record only.

### From a decision to the service

These are the only calls the gateway makes for a decision. `{id}` is the case id, which is
the job id.

| Kind | What the gateway posts |
| --- | --- |
| `format`, `missing`, `refused_fixable` | `POST /api/jobs/{id}/retry` with `{"record": <the job's record with the field set to the relayed value>}` |
| `unmapped` | retry `{"mapping": {"field", "code": <the record's value>, "option": <send>}}` |
| `question` | retry `{"answer": {"question": <text>, "press": <send>, "always": <always>}}` |
| `mismatch`, send `use_application` | retry `{"record": <the record with the field set to the application's value>}` |
| `mismatch`, send `hold` | `POST /api/jobs/{id}/dismiss` |

`POST /voice/cases/{id}/decide` then waits for the outcome for at most 35 seconds. If the
record is still queued or running, the answer is `{"ok": true, "status": "running", "say":
"It is being entered now; I will check again in a moment."}`. Two refusals, both with `ok`
false:

- **422**, with a `say` the agent can read aloud: the `option` was not one that was offered,
  or `always` is true when `may_always` is false.
- **409**, `say` "This record was already decided.": the job is no longer waiting.

### Per-skill voice settings

They live in area E's own file, `voice/settings.json`, keyed by skill name, so the contract
format (`skill.json`, area B) stays unchanged.

```json
{
  "book_invoice": {
    "app_language": "de",
    "summary_fields": ["supplier_name", "invoice_no", "net_amount"],
    "never_always": ["*Freigabe*"]
  }
}
```

When a skill has no entry: `app_language` is `"unknown"`, the summary is the first three
required inputs, and `never_always` is the default patterns above.

### Gateway routes

Every answer is JSON and carries `ok` and `say`. `say` is one plain-English sentence the
agent can read aloud. Every answer comes within 40 seconds. Nothing else exists.

- `GET /voice/cases?route=expert|submitter` — the open cases for that route.
- `GET /voice/cases/{id}` — one case.
- `POST /voice/cases/{id}/decide` — the decision. The result after the record ran again,
  waiting at most 35 seconds. If the record is still queued or running, the answer is
  `{"ok": true, "status": "running", "say": "It is being entered now; I will check again in a moment."}`.
- `GET /voice/records/{id}` — the status and outcome of a record after a running decide or run.
- `GET /voice/skills/{name}/schema` — that skill's record schema.
- `POST /voice/skills/{name}/check` — runs `prepare` from `understand.py` on a record and
  returns the problems. Nothing is queued and the screen is not touched. This is not a call
  to the service: the gateway reads the skill with `GET /api/skills/{name}` and runs
  `prepare` itself.
- `POST /voice/skills/{name}/run` — proxies `POST /api/skills/{name}/run?wait=true&timeout=35`.
  A record that is still queued or running gets the same `status: running` answer as decide.
- `POST /voice/calls` — the agent's call log,
  `{"event": "start" | "end", "session", "route", "cases", "reason"}`.
- `GET /voice/health` — the gateway is up.

The join page and room links are not gateway routes: they belong to `voice/agent/`, which
reads cases from the gateway.

The only calls the gateway makes to the service:

- `GET /api/jobs`, `GET /api/jobs/{id}`, `GET /api/skills/{name}`
- `POST /api/jobs/{id}/retry`, `POST /api/jobs/{id}/dismiss`
- `POST /api/skills/{name}/run?wait=true`

It never calls teach, lab, research, describe, rules, app launch, jobs/clear, deleting a
skill, queue resume, or anything under `/guest`.

## Limits known today

- One target window per skill; no multi-window flows, no scrolling lists or grids as inputs.
- Controls must be visible to UI Automation. Applications that draw their own controls need a
  different recorder and runtime (screen text plus keystrokes, as for 3270 terminals).
- The Windows session must stay unlocked and nothing else may take the keyboard focus while
  a record is being typed. A lost focus shows up as a read-back mismatch, never as bad data.
- The record is typed field by field with real keystrokes and each control is read back
  after it is written: about 5.5 seconds per record on the ARM guest.
- While teaching, type every value. Text pasted from the right-click menu or dragged in is
  taken for the application's doing: the field becomes a cross-check and the menu click a
  step, and the replay fails. Ctrl+V is recorded as a command key and replayed after the
  field was typed. Both are seen in the analysis of edited traces, not yet fixed.
- The confirmation must differ from what the status line showed before the run (a number, a
  time). A task whose confirmation is always the same text ends `needs_review` on the second
  run in a row.
- A binding found by elimination (the last free field, such as a check box the person never
  touched) is used by the script and marked `source: by elimination` for a person to confirm.
- Field names of the example record are written into the script as `$v.<name>`: plain
  words only. Skill names are lower-case letters, digits and underscores; the worker answers
  `Refusing path` to anything that would leave `C:\apprentice`.
- A program that formats numbers by the machine's culture shows different text on different
  machines (Windows 11 `de-AT` groups thousands with a no-break space: `1 481,40`). The
  analysis handles that case; teach on the machine that runs.
- A contract edited by hand is not validated beyond compiling: an unknown conversion in it
  stops the queue at the first record that needs it.
- A task taught without any button, menu, dialog or command key is refused at run time
  (`incomplete`): it would type fields and save nothing.
- The researcher changes one value at a time. Rules that need two fields together (a
  discount only with certain payment terms) or a history (a second invoice in a closed
  period) are found only by further experiments (`apprentice lab try`).
- The MCP server and the HTTP API have no authentication of their own; the service answers
  loopback and VM networks only. That includes the Windows guest itself and any page open in
  the host's browser. Anything wider (a second laptop, a tunnel) needs authentication first,
  and then loopback must not be exempt.
- Screenshots pass through `%TEMP%\apprentice-shots` in Windows; the folder stays.
- The order of steps follows the time stamps of what the recorder saw. The same
  demonstration can come out with a cross-check one step earlier or later; both replay.
