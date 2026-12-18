# Service knowledge (owner C)

What the first prototype's host service did, written down so it can be rebuilt from
scratch: `service.py`, `api.py`, `mcp_server.py`, `store.py`, `guestlink.py`, `config.py`,
`cli.py`, `selftest.py`, `web/index.html`. Prose, not code. `docs/ARCHITECTURE.md` already
covers the two machines, the outcome table of a run and the retry body; `AGENTS.md` covers
the rules. This file adds the detail. The analysis side (contract, compiler, research
battery) is in `ANALYSIS.md`.

Stack used: Python 3.11+, FastAPI + uvicorn, sqlite3 (stdlib), `openai` client for xAI,
`mcp` SDK for the connector, plain HTML/JS page with no build step.

---

## 1. Configuration (`config.py`)

The `.env` reader looks only at the file in the repository root. A line that starts with
`export ` is skipped, and so is a comment line. Matching single or double quotes are taken
off a value only when the same quote opens and closes it. An unquoted value is trimmed, and
a `#` after the value stays part of it. A variable in the real environment wins over the
same key in `.env`.

An empty `APPRENTICE_PORT`, `XAI_TIMEOUT` or `APPRENTICE_LLM` counts as unset (defaults
8765, 45 and `auto`). `APPRENTICE_LLM` is lower-cased. The model is on when `XAI_API_KEY`
is non-empty and the mode is anything other than `off`.

Then a frozen `Settings`:

| Variable | Default | Use |
| --- | --- | --- |
| `APPRENTICE_PORT` | 8765 | HTTP port (the page, the API, the guest link) |
| `APPRENTICE_VAR` | `<repo>/var` | job DB `apprentice.sqlite`, `blobs/` (traces, screenshots), `guest_token`, `selftest/`, `lab/` |
| `APPRENTICE_SKILLS` | `<repo>/skills` | one directory per skill |
| `APPRENTICE_LLM` | `auto` | `off` disables the model even with a key |
| `XAI_API_KEY` | empty | model enabled only if set (and not `off`) |
| `XAI_BASE_URL` | `https://api.x.ai/v1` | OpenAI-compatible endpoint |
| `XAI_MODEL` | `grok-4.7` | model used while teaching |
| `XAI_TIMEOUT` | 45 | seconds to wait for the model's answer |
| `APPRENTICE_SANDBOX_APPS` | empty | extra process names experiments may run on (research) |
| `APPRENTICE_ALLOW_NETS` | empty | extra trusted networks, written as the host's own address with prefix, comma or semicolon separated |

Fixed paths: the database is `var/apprentice.sqlite`, blobs are `var/blobs/`, the host copy
of the Windows files is always the repository's `guest/` folder, and the guest root on
Windows is `C:\apprentice`. Loading the settings creates the var, blobs and skills folders.
`guest_token()` writes a random 40-hex secret to `var/guest_token` on first use (mode 600)
and returns that same secret afterwards. Building the HTTP app reads the token, so the file
exists as soon as the service runs.

---

## 2. GuestLink: one command at a time (`guestlink.py`)

The Windows worker **long-polls** the host; the host never connects to the VM.

- `call(kind, args, timeout)`: refuses at once if not connected ("The Windows worker is not
  connected. Start C:\apprentice\start-worker.cmd (first time: apprentice guest pair).").
  The caller takes the lock first and can wait as long as it needs for its turn; the clock
  starts only once the command is queued. Only one command is ever out. The command is
  `{id (12 hex), type, args}`. On timeout the waiting entry is removed, so a command that
  is still queued is never handed out later, and the error is
  `GuestError("The Windows worker did not answer '<kind>' within N s.")`.
  The limit is 60 s unless the command has its own: ping 10 s, put_file 20 s, launch_app,
  record_start, inspect and screenshot 30 s, record_stop 40 s (30 s when the demonstration
  is cancelled), run_script 120 s, update 120 s. A developer exec uses the timeout in its
  body, or 120 s when the body does not give one.
- `poll(wait, boot)`: called by the worker's HTTP request. Marks the worker seen when the
  request arrives and again when the hold ends. Returns the next command, or nothing after
  `wait` seconds. A command whose caller already gave up is skipped. The command it returns
  is marked in flight.
- `resolve(body)`: `{id, ok, result | error}` completes the future and clears the in-flight
  marker. The HTTP route always answers `{"ok": true}`. A result nobody is waiting for
  (unknown id, or the caller already timed out) is dropped. `ok` true with no result gives
  the caller `{}`. `ok` false with no error text gives "guest command failed". The body may
  start with a UTF-8 BOM.
- `seen(boot)`: updates last-seen. An empty boot id changes nothing else. The first
  non-empty boot id after the service starts, and any later change of it, means the worker
  restarted: cached worker info is cleared and `on_boot` runs (the service then forgets
  which scripts the guest has).
- `connected`: seen within 35 s, **or** busy with an in-flight command (a worker in a long
  command does not poll but is still there). Not connected before the first poll, and not
  connected after 35 s of silence.

Commands the service sends: `ping` (worker info: user, computer, interactive...),
`put_file {path, content, bom}`, `run_script {script, record_json}` -> `{json,
screenshot_blob}`, `launch_app {process, exe, reset}`, `record_start {process}`,
`record_stop` -> `{blob}` (the trace, uploaded as a blob), `inspect {process}` -> `{blob}`,
`screenshot` -> `{blob}`, `update` (worker fetches new files and restarts with exit 42).

---

## 3. Job store (`store.py`, SQLite)

One table `jobs`:

| Column | Notes |
| --- | --- |
| `seq` | INTEGER PK AUTOINCREMENT: queue order |
| `id` | 10 hex, unique |
| `skill`, `batch` | batch id groups a CSV/array upload (8 hex) or a research run (`probe-xxxxxx`) |
| `status` | see below |
| `record` | JSON: the record as received |
| `screen_values` | JSON: what `prepare` produced (screen-ready) |
| `answers` | JSON list: one-off answers for this record `{match, press}` |
| `problems` | JSON list from `prepare` |
| `message` | the application's own words, or why a person must look |
| `reference` | captured from the success line |
| `data` | JSON from the script: `question`, `buttons`, `blocked`, `note`, `field`, `label`, `app_value`, `sent_value`, `reference` |
| `log` | JSON list: script log lines |
| `screenshot` | blob name |
| `stage` | `intake` (stopped by the contract), `run` (worker failed), `app` (the app answered) |
| `attempts`, `created`, `started`, `finished` | UTC ISO ms timestamps |

JSON columns decode to `[]` (answers, problems, log) or `{}` when empty, including a NULL
or blank cell. A lock wraps every statement (one connection shared across threads).
**On start-up any `running` job becomes `error`** with stage `run` and "Service restarted
while this record was being entered; check the app before retrying." `finished` stays
empty. `attempts` starts at 0 and goes up by one each time `next_queued` picks the job up,
including a run that is later stopped at intake. A retry does not put `attempts` back to 0.
Updating an unknown column raises. Operations: add, get, update (only known columns),
next_queued (lowest seq, and counts the pickup), list (filter by status/batch/skill, newest
first, default limit 300, never more than 1000), counts by status, clear.
`GET /api/jobs` uses that same default and caps a requested limit at 1000.

**Job states**: `queued -> running -> ok | rejected | needs_review | error`;
`needs_review/rejected/error -> queued` (retry) or `dismissed`. Terminal set: ok, rejected,
needs_review, error, dismissed.

---

## 4. The orchestrator (`service.py`, class `Apprentice`)

State held in memory: `teach` (current demonstration or None), `paused` (non-empty string =
why the queue is stopped; `job:<id> <reason>` when a job caused it), `current` (job id on the
screen), `_pushed` (skill -> script text the guest has), per-job `asyncio.Event`s for
waiting, `research` progress.

### Skills on disk

`skills/<name>/skill.json`, `run.ps1` (UTF-8 BOM), `trace.json`, `example.json`. Names must
match `^[a-z][a-z0-9_]{1,40}$` ("Skill names are lower-case letters, digits and
underscores"). `save_skill` compiles first (validates), then writes both files and forgets
the pushed copy. `_push(name)` compiles and sends `put_file skills\<name>\run.ps1` only if the
script changed, ignoring the `# Compiled` timestamp line.

### Teaching

`teach_start(name, example=None, title="", app=None)` refuses in this order. A bad name is
400, "Skill names are lower-case letters, digits and underscores, e.g. book_invoice." Already
teaching is 409, "A demonstration of '<n>' is being recorded already." `screen_user()` not
empty is 409, "The screen is in use. <sentence> Try again when it is free." The worker not
connected is 503, "The Windows worker is not connected. Start it on Windows
(start-worker.cmd), or pair it: apprentice guest pair". An example that was given and is not
a JSON object is 400, "The example is a JSON object of field names and values."

`app` defaults to the demo application, `{"exe": "dist\\FibuEingang.exe", "process":
"FibuEingang"}`. The exe must be a relative `dist\\Name.exe` under guest/dist, which is what
the worker bundle ships. Anything else is 400, "The application exe must be under guest/dist,
which is what the worker bundle ships." It then sends `launch_app` with `{exe, process,
reset: false}` and `record_start` with `{process, max_seconds: 900}`. The session `{name,
example, title, app, started}` is stored only after both succeed. If either command fails,
no session is stored and the worker error is 503.

`teach_stop()` with no session is 409, "Nothing is being recorded." Otherwise it sends
`record_stop` (40 s), which returns `{blob}`. It reads `var/blobs/<blob>` as UTF-8, a BOM
allowed, and parses JSON. A trace that cannot be read is 502, "The recorder's trace could
not be read: <error>." It then calls `learn` and returns the contract. The session is cleared
in a `finally`, so a failed stop does not leave the service believing it is still teaching.

`teach_cancel()` with no session returns `{"ok": true}`. Otherwise it sends `record_stop`
with a 30 s timeout, ignores every error, drops the session, and returns `{"ok": true}`.

`state()["teach"]` is `{name, started}` while teaching, and null otherwise. While teaching,
the queue loop takes no record.

`learn(name, trace, example=None, title="")` calls `understand.analyze`. A contract with no
steps is 422, "Nothing was recorded in the application. Was the task done in its window?"
It then calls `llm.enrich` when the model is on and that function exists. When the model is
off, or `enrich` does not exist, it skips the call and adds "Model reading skipped:
<reason>." If `skills/<name>/skill.json` already exists, its `rules` are kept, except a rule
whose `field` is no longer one of the inputs. A rule with no field is always kept. Its
`words` are kept as they are. `answers` and the codes in `taught_by_person` are not kept. It
compiles before it writes anything, so a contract that does not compile leaves the old skill
untouched and answers 400 with the compiler's message. It forgets the pushed copy of that
skill. It pushes the new script only when the worker is connected, and a failed push is a
note, not an error. It writes `trace.json`, then `example.json` only when an example was
given, then `skill.json` (UTF-8, indent 2, non-ASCII kept), then `run.ps1` (UTF-8 with a
BOM). It returns the contract with `notes`: the contract's own notes, then the model note.
`apprentice learn` calls this on a saved trace, with no worker connected.

### Screen guard: `screen_user()`

Returns a sentence when the one screen is taken, empty when free:

1. a demonstration is being recorded;
2. the researcher is running experiments;
3. a record is being entered;
4. records wait in the queue (only counted when the queue is **not** paused: a paused queue
   touches nothing, and the reset that clears a stuck app must stay possible).

It refuses with 409 "The screen is in use. <sentence> Try again when it is free.":
`teach_start`, `guest_update` (worker update), `lab person`. `POST /api/app/launch` uses
a longer sentence, because a reset must not happen while the sentence is true: "The screen
is in use. <sentence> The application was not started or reset; try again when the screen
is free." Otherwise launch sends `launch_app {reset}` and returns the worker's reply.
The sentences, in order, are "A demonstration of '<n>' is being recorded.", "The researcher
is running experiments on '<s>'.", "A record is being entered.", and "1 record waits in the
queue to be entered." or "<n> records wait in the queue to be entered." Research has its
own stricter check (teaching, current, or any queued record). The battery's own resets go
through the service, not the route, so they are not refused by it.

### Queue loop

`_queue_loop` runs forever: if not paused, not teaching and the worker connected, take the
next queued job, set `current`, `_run` it; else sleep 0.25 s. `current` is cleared after
every job. Any exception is printed as `queue: <Type>: <message>`, that job is marked
`error` with stage `run` and the exception text, and the loop sleeps 1 s and goes on. A
broken contract is therefore not picked up again forever. One record must never kill the loop.

`_run(job)`:

1. Load the contract. Missing -> `error`, stage `intake`, message "No skill named '<name>'.
   Teach it first." The queue is not paused.
2. `prepare`; any problem -> `needs_review`, stage `intake`, message = the first problem's
   message, `problems` stored, `screen_values` = what did convert. The guest is sent no
   command at all.
3. Mark `running` and store `screen_values`. The payload is JSON text with `ensure_ascii`
   (`{values, answers}`). Answers are the contract's answers first, then the job's own,
   each cut to `{match, press}`.
4. `_push` compiles and sends `put_file` with
   `{path: "skills\<name>\run.ps1", content, bom: true}` only when the script differs from
   what the guest already has. The line that starts with `# Compiled` is ignored in that
   comparison. The remembered copy is forgotten when the worker reports a new boot id, and
   when a skill is saved or deleted. `run_script` is then called with
   `{script: "skills\<name>\run.ps1", record_json: <payload>}` and a timeout of 120 s. The
   reply is `{json: "<result JSON text>", screenshot_blob}`. A `GuestError`, JSON that does
   not parse, a missing `json` field, or a compile error (`ValueError`): `error`, stage
   `run`, message = the exception text, and the queue pauses with
   `job:<id> The worker failed while entering a record; check the app, then resume.`
5. The stored status is the script's status. Anything outside `ok`, `rejected`,
   `needs_review` and `error` is stored as `error` with message
   "The script reported an unknown status '<s>'." Otherwise the message is
   `result.message` or empty. `reference` is `str(data.reference or "")`. `data` and `log`
   (default `[]`) are stored, and the screenshot name comes from `screenshot_blob`. Stage
   is `app`. A truthy `data.blocked` pauses with
   `job:<id> The app is showing a question nobody has answered yet.` A question comes back
   as `needs_review` with `data.question`, `data.buttons` and `data.declined_with`. The
   script decides those; the service does not.

`_finish` sets `finished` and fires the job's event. `wait(job_id, timeout=90)` waits for
that event. A timeout is not an error: the job is returned as it stands. A job that has no
event (the process was restarted) is returned at once. An unknown id is 404 "No such job."

### Review and answers

`retry(job_id, record?, answer?, mapping?)` applies to a terminal job (`ok`, `rejected`,
`needs_review`, `error`, `dismissed`, so a finished or dismissed record may be entered
again). An unknown job is 404 "No such job." A job that is still `queued` or `running` is
409 "This record is still in the queue." The order is answer, then mapping, then requeue.

- `answer {question, press, always}` becomes `{match: ps_like(question), press}`. `ps_like`
  removes CR, puts a backtick in front of `[`, `]`, `*` and `?`, and collapses every run
  of digits into one `*`. With `always`, the pair is appended only to the contract's
  `answers`, together with `question` and `taught` (the current UTC time), and `skill.json`
  is saved. Otherwise it is appended to this job's own answers.
- `mapping {field, code, option}`: 400 "The skill has no field '<f>'." when the field is
  absent. When the field has options and this option is not one of them: 400 "The screen
  offers no option '<o>'." If the field's chain already has a `map` step,
  `canon(code) -> option` is added to it. If it has none, the chain is replaced by an
  identity map of the field's options plus that entry. The code is listed once under
  `taught_by_person`. `skill.json` is saved.
- `record` replaces the record. Anything that is not an object is 400 "A record is a JSON
  object of field names and values."
- Requeue sets `queued` and clears problems, message, data, log, screenshot, stage,
  reference, `started` and `finished` (the two timestamps become `""`, never null).
  `screen_values`, `attempts` and the job's answers are kept. A new event is created. A
  pause is lifted only when `paused` starts with `job:<id>`.

`dismiss` uses the same 404 and 409 as retry for a queued or running job, then sets
`dismissed` and lifts a pause that starts with this job's id. `resume` clears `paused`
whatever it says.

### Other service operations

- `submit(skill, record, batch)`: a bad name is 400 "Skill names are lower-case letters,
  digits and underscores, e.g. book_invoice." A missing skill is 404 "No skill named
  '<name>'. Teach it first." A record that is not an object is 400 "A record is a JSON
  object of field names and values." A single record passes `batch` `""`, never null.
- `submit_batch`: every item is checked before any job is queued, so a bad item in the
  middle does not leave half a batch behind. Empty -> 400 "The batch is empty." The batch
  id is 8 hex characters. Returns `{batch, count, jobs}`.
- The batch route decodes the body as UTF-8 with an optional BOM. The body is JSON when
  the content type contains `json` or, after whitespace, it starts with `[`. Invalid JSON
  is 400 "The batch is not valid JSON: <error>". A JSON value that is not an array is 400
  "A JSON batch is an array of records." Anything else is CSV.
- `parse_csv(text)`: delimiter `;` only when the first 2000 characters contain more `;`
  than `,`; a tie stays `,`. Keys and values are trimmed and every value stays a string.
  Empty cells are dropped (not sent). Extra cells are dropped, and a short row (fewer
  cells than the header) is dropped. Blank lines are skipped. A header-only file is
  "The batch is empty."
- `research_start(name, only=None)` starts the battery (ANALYSIS.md section 11) as a
  background task and returns the progress at once. Refusals, in this order: no skill 404;
  not a test copy 403 "Experiments save test records, so they run only on a test copy of
  the application. '<process>' is not one (APPRENTICE_SANDBOX_APPS)."; no example.json 422
  "The skill has no example record to vary. Teach it with one."; a battery running 409
  "The researcher is running experiments on '<skill>' already."; teaching, a record being
  entered or any queued record (paused or not) 409 "The screen is in use. <sentence> Try
  again when it is free."; a paused queue 409 "The queue is paused, so no experiment would
  be entered. Resolve what stopped it, or resume it, first."; no worker 503; `only` that
  is not a typed field 400 "The skill has no typed field '<f>'."
- Progress is `state()["research"]` = `{skill, running, total, done, found, now, error,
  tried}`. `now` is the probe's `why`, `found` the rules found in this run, and `tried` one
  `{id, field, status, message, rule, record}` per finished probe (`rule` is the rule id or
  null). After the end `running` is false and the progress stays until the next battery.
  The researcher's sentence in `screen_user()` holds only while `running` is true.
- Each probe: `launch_app {reset: true}` first when the probe says so, then `submit` with
  batch `research-<8 hex>` and `wait` up to `research_timeout` (180 s). Not finished by
  then: a still-queued probe is set to dismissed and the battery stops with "Experiment
  '<id>' did not finish in 3 minutes; the battery stopped." `as_demonstrated` not `ok`
  stops it with "The record as demonstrated was not accepted (<status>: <message>), so the
  other experiments would mean nothing." Each rule `rule_from` gives is merged into the
  skill's `rules` and saved at once, so a stopped battery keeps what it found. A probe that
  ended `needs_review` or `error` is dismissed (which lifts its pause) and the app is reset
  before the next one. At the end, also after a stop or an exception, the app is reset once
  (errors ignored) and `running` is false. The task never raises; an exception becomes
  `error` "<Type>: <message>". On the fake application the 15 probes give 9 rules: E013,
  E002, E006, E008, E007, W101, E011, E012, E014.
- `add_rule(name, body)`, body `{record, app_says, meaning?, id?, field?, what?}`: an
  unknown field 400; a meaning over 300 characters 400. `research.check_evidence` refuses
  with 422 and its sentence. The rule is then rebuilt with `rule_from` from the record
  (outcome and the whole quote come from the job, never from the caller); a record that
  shows nothing (it was booked) is 422 "Record <id> ended '<status>', so it shows no
  refusal, question or difference." The given id and the meaning are set, then merged.
- `describe(name, body)`: words only. Title at most 80 characters, description 400, each
  field meaning 300; longer is 400 "A title is at most 80 characters." (and so on). An
  unknown field is 400 "The skill has no field '<f>'. Its fields are: <names>." Stored
  under `words` `{title, description, fields}`, merged with what is there, and applied to
  the contract's title, description and each input's `description` (which `json_schema`
  shows). Bindings, conversions and steps never change. Returns the words.
- `screen()`: worker command `inspect {process}` returns `{blob}`, a JSON file in the
  trace's snapshot form (`windows[].controls[]`). Returned as `{windows: [{key, title,
  main, controls: [{id, type, label, value, enabled, options}]}]}`: `id` is the automation
  id and `label` the control's name. Controls marked offscreen or with a zero-size rect are
  dropped. 409 while teaching, 503 without a worker. The real worker answers `inspect` only
  once the recorder exists (issue #14). `screenshot()`: worker command `screenshot` ->
  `{blob}` (a PNG in var/blobs).
- `openapi(name, base_url)`: a standalone OpenAPI 3.1.0 document for this skill's `/run`
  (query `wait` default true, `timeout` default 90, body the skill's `json_schema`) and
  `/batch` (an array of that schema, or `text/csv`). operationIds `run_<name>` and
  `batch_<name>`. `servers` is the request's base URL; schemas live under
  `components.schemas` (Record, Result, BatchResult) and every `$ref` is local.
- None of research, add_rule and describe calls a model.
- There is no `guest_exec` helper that wraps the text in `run.ps1`. `POST /guest/dev/exec`
  reads `{command, timeout}` and queues worker command `exec`. `command` is the PowerShell
  text. `timeout` is optional and otherwise 120 s. The worker runs that text in-process and
  returns `{output}`. An exception is still `ok: true`; the text is `ERROR:` plus the
  message and the stack.
- `guest_update()`: when `screen_user()` is not empty, or a demonstration is being recorded,
  409 "The screen is in use. <sentence> Try again when it is free." When the worker is not
  connected, 503 with the same sentence as `teach_start`. It sends `update` (120 s), then
  waits up to 60 s for a boot id different from the one before. Otherwise 504 "The worker
  took the new files but did not come back. Look at the worker window in Windows
  (start-worker.cmd)." It returns `{"ok": true, "boot": <new>}`. `apprentice guest update`
  POSTs `{}` to `/guest/dev/update`, which calls this.
- `list_skills` is sorted by folder name. Each entry is `{name, title, description, inputs,
  steps, created, engine}`. `inputs` counts fields whose role is not `check`. `engine`
  comes from `understanding.engine`. `skill_detail` is `{spec, script, schema, example}`.
  Deleting a skill that is not on disk is not an error. Queued jobs are left alone and
  later end "No skill named ...". There is no PUT of a skill; that request is 405.
- `state()`: `{guest: {connected, ...info}, teach: {name, started} | null, paused, current,
  screen, counts, skills, research, model: {enabled, name}}`. `info` is null until the
  worker has sent some, and again after a restart, so it is never spread into the guest
  object without a fallback. `GET /api/state` merges this with `addresses` and does not
  ping the worker: a ping behind a running record would wait on the one link.

---

## 5. HTTP routes (`api.py`)

Errors: `ServiceError` -> its status with `{"detail": "<sentence>"}`; `GuestError` -> 503.

### Public API (`/api`, shown in `/docs`)

| Method, path | Body / query | Returns |
| --- | --- | --- |
| GET `/api/state` | - | `state()` plus `addresses`. Does not ping the worker |
| POST `/api/app/launch` | `{"reset": bool}` | worker reply; 409 "The screen is in use. <sentence> The application was not started or reset; try again when the screen is free." |
| POST `/api/teach/start` | `{name, example?, title?, app?}` | the session |
| POST `/api/teach/stop` | - | the new contract |
| POST `/api/teach/cancel` | - | `{ok}` |
| GET `/api/skills` | - | list `{name, title, description, inputs (typed count), steps, created, engine}` |
| GET `/api/skills/{name}` | - | `{spec, script, schema, example}` |
| DELETE `/api/skills/{name}` | - | `{ok}` |
| GET `/api/skills/{name}/openapi.json` | - | standalone OpenAPI 3.1 for `/run` and `/batch` of this skill, server = request base URL, result schema `{id, status enum, message, reference}` |
| POST `/api/skills/{name}/research` | `{"only": field?}` | research progress (403 not sandbox, 422 no example, 409 busy, 503 no worker) |
| POST `/api/skills/{name}/rules` | `{record, app_says, meaning?, id?, field?, what?}` | the rule (422 if evidence fails) |
| POST `/api/skills/{name}/describe` | `{title?, description?, fields?: {name: text}}` | `{title, description, fields}` |
| GET `/api/lab/screen` | - | windows and controls now |
| POST `/api/lab/screenshot` | - | `{blob}` |
| POST `/api/skills/{name}/run` | record JSON; query `wait=true`, `timeout=90` | the job (after the outcome, or queued if `wait=false`) |
| POST `/api/skills/{name}/batch` | JSON array, or CSV with header (by content type or leading `[`) | `{batch, count, jobs}` |
| GET `/api/jobs` | `status`, `batch`, `skill`, `limit` (default 300, capped at 1000) | jobs, newest first |
| GET `/api/jobs/{id}` | - | one job (404) |
| POST `/api/jobs/{id}/retry` | `{record?, answer?, mapping?}` | the re-queued job |
| POST `/api/jobs/{id}/dismiss` | - | the job |
| POST `/api/queue/resume` | - | `{ok}` |
| POST `/api/jobs/clear` | - | `{ok}` (deletes all jobs) |
| GET `/api/blobs/{name}` | name `^[A-Za-z0-9._-]{1,80}$` | the file (screenshots). A bad or missing name is 404 `No such file.` |
| GET `/api/samples` | - | `{example, csv}` from `data/` |
| GET `/` | - | the page |

### Guest side (`/guest`, hidden, header `X-Apprentice-Token` required)

| Route | Purpose |
| --- | --- |
| GET `/guest/poll?wait=20&boot=<id>` | long poll (wait clamped 1..25 s); 204 when nothing; command JSON is **ASCII-only** (PowerShell 5.1 guesses encodings badly). Seen on arrival and again when the hold ends |
| POST `/guest/result` | `{id, ok, result, error}`; always answers `{"ok": true}`. Body decoded as UTF-8 with optional BOM. `ok` true without `result` is `{}` for the waiter; `ok` false without error text is "guest command failed". An id nobody is waiting for is dropped |
| POST `/guest/blob/{name}` | raw body, overwrites, answers `{"ok": true}`. The name is 1 to 80 letters, digits, dots, underscores or hyphens. A bad name is 400 `bad blob name` |
| GET `/guest/bundle.zip` | `LegacyUI.psm1`, `worker.ps1`, `dist/*.exe|*.config`, `tests/*.ps1` under `guest/` |
| POST `/guest/dev/pairing` | open pairing. Needs the token. `minutes` comes from the JSON body, default 10, fractions allowed, held between 1 and 30 (0 becomes 1, 99 becomes 30). The answer says the minutes granted. One deadline, kept in memory: a restart closes it, and opening again moves it |
| POST `/guest/dev/exec` | `{command, timeout}` -> `{output}` |
| POST `/guest/dev/update` | send current Windows files and restart the worker |

**Pairing `/p`** (no token, so typeable by hand, but it still goes through `only_local`):
answers **once** and only while pairing is open. The window closes before the reply is
written, so the address cannot be used twice. Open: 200, the PowerShell bootstrap as plain
text. The host address written into that script and into `start-worker.cmd` is the
request's own base URL with no trailing slash. The script sets the process execution policy
to Bypass, stops old workers, the recorder and the demo app, downloads the bundle with the
token header (no proxy), expands it under `C:\apprentice`, writes `start-worker.cmd` (loops
while the worker exits with code 42) and starts it minimized. Closed, or past the deadline:
403, plain text "Pairing is closed. On the host run: apprentice guest pair". The bootstrap
carries the token, hence the one-shot window.

### only_local middleware

The service binds `0.0.0.0` so the VM can reach it, and the middleware refuses every
client that is not on an allowed network (403 "This service only answers the local machine
and its virtual machines."). The decision is IPv4 on purpose: an IPv6 client, including
`::1`, and a missing or unreadable client address are refused. Allowed: `127.0.0.0/8`;
every network from `ifconfig` (5 s timeout) on an interface named `bridge1NN` or `vmnetN`
(VMware and UTM host networks), computed from the address and the hex netmask; plus
`APPRENTICE_ALLOW_NETS`, split on commas or semicolons, trimmed, a bad entry skipped
without a crash. Configured networks are added even when `ifconfig` fails. The list is
worked out once at start-up, so a new network needs a restart. It also tells `guest pair`
and `guest status` which host addresses Windows can dial (the host's own address on each
network, loopback left out, most recently found first). Then, for `/guest/*`, the token is
checked. Only the `X-Apprentice-Token` header counts; a token in the query string is 401
even when the header is right. The 401 body is JSON `{"detail": "Missing or wrong guest token."}`.

---

## 6. MCP connector (`mcp_server.py`)

A thin, deterministic stdio proxy over the running HTTP service (`127.0.0.1:<port>`). No
model, no second path to the guest. Nothing but protocol may go to stdout (log to stderr).

**Tools** (recomputed on every `tools/list`, so a new skill appears without restart):

- one tool per skill: name = skill name, `inputSchema` = the skill's `json_schema`,
  description = `describe_skill(spec)`;
- `apprentice_review_queue`: no arguments; read-only list of `needs_review` records;
  "do not try to resolve these yourself";
- `apprentice_record`: `{id}` required; current state of one record;
- `apprentice_answer`: `{id, press, always=false}`; relays a decision **a person** made
  about the app's question. Refuses (as a normal result with a message) if the record has
  no open question or `press` is not one of the offered buttons; otherwise POSTs
  `retry {answer}`, waits up to 90 s, returns the outcome.

All fixed tools have `additionalProperties: false`.

**describe_skill** principles: title + description (each ending with a full stop); then a
fixed sentence that the record is typed into the app's own screen so its own checks apply
and it takes several seconds; then the meaning of each outcome (ok = confirmed, see message
and reference; rejected = refused in the app's own words, do not retry unchanged;
needs_review = waits for a person, do not guess or retry, report it; error = technical);
then, if there are rules, "What the application was seen to do (each observed, with a
recorded example):" and up to **12** lines `- <id>, <refused|asks a person|shows something
else|stops>: <meaning, or the quoted app sentence>`. Kept under **1950 characters** (some
hosts cut at about 2000 and the rules are at the end): the longest rule line is shortened
by words with " ..." until it fits (lines are not cut below 80 chars).

**Calling a skill tool**: first ask the service for the skill list (so a down service is
reported as down; unknown tool -> error "Call tools/list ..."), then POST
`/api/skills/<n>/run?wait=true&timeout=90`. **Result** (`summarize`): `{status, message,
reference, record_id, [problems], [question, buttons], [mismatch {field,
application_shows, record_says}], next}`. `next` is a plain instruction per status (ok:
tell the reference; rejected: do not retry unchanged; needs_review: in the review queue, do
not guess, plus "relay with apprentice_answer" when there is a question; error: report,
do not retry blindly; queued/running: check later). `isError` is true **only** for
`error` (rejected and needs_review are normal results). On error, if the worker is not
connected, " The Windows worker is not connected ..." is appended. HTTP errors become "The
service refused the request (HTTP n): <detail>"; unreachable -> "start it with
`apprentice serve`"; timeouts (120 s client) -> "did not answer in time".

`ask(settings, tool?, args?)` starts the server as a subprocess and talks to it over the
real protocol with the SDK client: no tool -> the tool list; with a tool -> the parsed
result. Used by `apprentice mcp --list` / `--call` / `make mcp-check`.

Grok Build finds it through `.grok/config.toml`: `[mcp_servers.apprentice]` with
`command = "uv"`, `args = ["run", "apprentice", "mcp"]`.

As built:

- The MCP SDK is the version pinned in uv.lock (2.3), low-level `Server` with
  `on_list_tools` and `on_call_tool`, over `stdio_server()`. `python -m
  apprentice.mcp_server` and `apprentice mcp` start the same server.
- The service is reached at `127.0.0.1:APPRENTICE_PORT` with no proxy. The environment
  wins over .env, so a teammate's tunnel on 8766 works with `APPRENTICE_PORT=8766`.
- tools/list with the service down lists only the three fixed tools (it is logged to
  stderr). A skill called `apprentice_*` is not listed.
- `apprentice_review_queue` returns `{count, records: [summarize], next}` (at most 50).
  `apprentice_record` with an unknown id is an error result "There is no record '<id>'."
- `apprentice_answer` refuses as a normal result `{refused, record_id}`: "Record <id> has
  no open question from the application." or "'<press>' is not one of the offered
  buttons: Yes, No." Otherwise it POSTs retry with `{answer: {question, press, always}}`
  and polls the record every 0.5 s for up to 90 s.
- The result text is the summary as indented JSON (non-ASCII kept).
- `ask` starts `python -m apprentice.mcp_server` with `APPRENTICE_PORT` set and returns the
  tool list, or `{result, is_error}` for a call.

---

## 7. Command line (`apprentice ...`)

| Command | Purpose |
| --- | --- |
| `serve [--port]` | uvicorn on `0.0.0.0:<port>`, log level warning |
| `build` | `dotnet build -c Release -nologo -v q` in `guest/legacy_app` and `guest/recorder` when that folder has a `.csproj`. A folder without one prints "guest/<folder>: no project yet, skipped." The recorder has none until issue #14. The first failure prints the compiler output and exits 1. Without the `dotnet` command it prints "The dotnet SDK is not installed. macOS: brew install dotnet. Windows: winget install Microsoft.DotNet.SDK.8" and exits 1. Success prints "built:" and the sorted `.exe` names in `guest/dist` |
| `guest pair` | POST `{}` to `http://127.0.0.1:<port>/guest/dev/pairing` with the token header (300 s timeout). Prints "Pairing is open for N minutes, for one use.", then `irm http://<host>:<port>/p \| iex`, one line per allowed non-loopback network, most recently found first, with a hint to try the next line if one cannot connect, and a hint that the worker later starts from `start-worker.cmd`. The CLI adds the token header itself on every `/guest/` path. An HTTP error exits with `<status>: <body>` |
| `guest update` | POST `{}` to `/guest/dev/update`. Success prints "Worker updated and back (boot <first 8 chars>)." A refusal prints the detail sentence and exits 1 |
| `guest exec "<ps>" [--timeout S]` | POST to the existing `/guest/dev/exec` route and print the output exactly. An error prints the detail sentence and exits 1. The client waits for the given timeout plus 30 s, or 150 s when no timeout is given |
| `guest status` | whether the worker is connected, and the host addresses it can be reached on (do not paste its output publicly) |
| `learn SKILL [--trace FILE] [--example FILE] [--title TEXT]` | rebuild a skill on this machine, with no worker connected. The trace defaults to `skills/SKILL/trace.json`. The example defaults to `skills/SKILL/example.json` when that file exists. A missing trace prints "No saved trace for 'SKILL'. Give one with --trace FILE." and exits 1. It prints one line per input, `name -> <label> (<automation_id>): <chain>`, using `transforms.describe_chain` when that exists, otherwise the op names. Then `steps: N`, `engine: <understanding.engine>`, and each note as `note: ...`. If the service is up and a record is being entered, it refuses with "A record is being entered; run learn when the queue is idle." If the service is down, it goes on and does not print the start sentence |
| `selftest [--no-deploy] [--style mouse\|keys\|hasty\|typos]` | end-to-end on the real guest (section 8) |
| `mcp` | the stdio server; `--list` tools as an agent sees them (name, description, each property with required/optional and type or enum); `--call TOOL [json or file.json]` |
| `connect SKILL` | for a caller: curl for `/run` with the example, `/batch`, OpenAPI URL, the MCP config line and tool name, outcomes, known rules |
| `lab open [--reset]` | start the app (reset empties demo data) |
| `lab look` | controls now: identity, type, label, value, disabled, options |
| `lab shot` | screenshot saved under `var/lab/` |
| `lab watch start NAME [--example f] \| stop \| cancel` | record a demonstration and learn it |
| `lab person [--style tab\|mouse\|keys]` | a scripted person (`guest/tests/demo_human.ps1`) keys the example in; refused if the screen is in use and nobody is teaching |
| `lab try SKILL [--set f=v ...] [--without f ...] [--reset] [--keep]` | send the example with changes (sandbox only). With changes, check fields are dropped; `--set` keeps strings as strings, otherwise parses JSON. A needs_review/error result is dismissed unless `--keep`; if the app was left blocked or errored it is reset first |
| `lab research SKILL [--only FIELD]` | run the battery, stream each experiment's line, then print the rules |
| `lab rules SKILL` | the rules with tried values, evidence record and meaning |
| `lab rule SKILL --record ID --says "..." [--meaning] [--id] [--field]` | add or annotate a rule with evidence |
| `lab describe SKILL [--title] [--description] [--set f="meaning"]` | change words only |

`apprentice --help` lists serve, build, guest, learn, mcp, connect and lab, in that order.
With no command, the help is printed and the process exits 2.

As built for mcp, connect and lab:

- Every one of them that needs the service prints "The service is not running on port N.
  Start it: apprentice serve" when it is down, and a refusal's detail sentence, and exits 1.
- `mcp --list` checks the service first, then asks over the real protocol and prints per
  tool `== <name>`, the description, and `  <property> (required|optional): <type>` or
  `one of <enum>`. `mcp --call TOOL [ARGS]`: ARGS is JSON, `@file.json` or a file path
  (`data/example_record.json`). It prints the result and exits 1 when it is an error.
- `connect SKILL` prints only `http://127.0.0.1:<port>` addresses.
- `lab look` prints `  <id>  <type>  <label> = <value>`, then ` (disabled)` and
  `  options: a | b`.
- `lab shot` saves `var/lab/<blob>` and prints that path relative to the repository.
- `lab watch stop` prints the binding table as `learn` does.
- `lab person` refuses with the screen sentence when the screen is busy and nobody is
  teaching. While `guest/tests/demo_human.ps1` is still the placeholder it prints "The
  scripted person is not built yet (issue #15)." and exits 1. Otherwise it runs that
  script in the worker through `guest exec`, with `-Style`.
- `lab try` applies the same `is_sandbox` as the battery before sending anything. With
  `--set` or `--without` the check fields are left out. `--set f="text"` keeps a string,
  `--set f=4799` sends the number. `--reset` resets the app first. The result is printed
  as `summarize`. `needs_review` or `error` is dismissed unless `--keep`; after an error or
  a blocked app the app is reset.
- `lab research` prints `  [i/N] <id>: <status> - <message>  -> rule <id>` per finished
  experiment (polling every second), then the rules, and exits 1 if the battery stopped.
- `lab rules` prints per rule `<id> <outcome> (<field>): "<quote>"`, then `  meaning:`,
  `  tried: <field> = <value> (<what>)` and `  evidence: record <id>`.
- `lab rule` prints `Rule <id> kept: <outcome>: "<quote>"`. `lab describe` prints the
  words.

All lab and guest commands go through the HTTP service (they exit with "The service is not
running on port N. Start it: apprentice serve" if it is down). `guest update` and
`guest exec` print an HTTP error's detail sentence, not the raw JSON, and exit 1.
`guest pair` and `guest status` still print `<status>: <body>`. `learn` does not need the
service: when it is down, learn continues.

---

## 8. Selftest (`selftest.py`)

Needs the service and a paired worker. Steps:

1. **Worker**: connected? (else tells how to start/pair and exits 1); optionally sends the
   current Windows files (`--no-deploy` skips); checks the worker runs in an interactive
   session.
2. **Teach**: clear jobs, reset app (waits up to 120 s for the screen to be free), teach
   `selftest_invoice` with `data/example_record.json` while `demo_human.ps1` types it with
   real input. Checks the 12 bindings (supplier_no Text1, supplier_name Text2, invoice_no
   Text3, invoice_date Text4, net_amount Text5, gross_amount Text6, vat_rate Combo1,
   payment_terms Combo2, cost_center Text7, iban Text8, description Text9, payment_block
   Check1), success text contains "gebucht", first step `press`, last step `dialog`.
3. **Replay** the example through `/run`: must be `ok` (time printed).
4. **Bulk** `data/invoices.csv` via `/batch`, wait up to 300 s, compare each of 16 rows with
   the expected (status, needle in message or problems): 7 x ok; rejected E012 (IBAN
   checksum), E002 (unknown supplier), E013 (duplicate), E015 (supplier blocked);
   needs_review "format" (03/12/2026 ambiguous), "NET14" (untaught code), "Brutto" (gross
   mismatch), "W101" (approval-limit question), "Holzbau" (supplier number and name do not
   belong together).
5. **Review**: answer the first question with its first button and `always: true`; the
   retried record must become `ok`.
6. **Other ways of working**, each taught and replayed: `mouse` (clicks, picks from opened
   lists), `keys` (F2, Tab, arrows, F10, Enter), `hasty` (5 ms keys, no pauses: types before
   the recorder looked), `typos` (human speed, a typo per field corrected with Backspace).
   Each must bind all 12 fields and replay `ok`.
7. Pass: copy traces to `var/selftest/`, delete the test skills (host and guest copies),
   clear jobs, reset app. Fail: keep `skills/selftest_*` for a look. Exit 0/1, prints
   "SELFTEST PASSED" or "SELFTEST FAILED (n checks)".

`--style X` runs only step 1 and that one way. The selftest **clears the record list** and
the demo data; run the research battery afterwards to restore rule evidence.

---

## 9. The web page (`web/index.html`)

Plain HTML, CSS and JavaScript in one file. No build step, no framework, and no address
of another site: every URL is relative, so the page works on this machine and through the
tunnel. `GET /` serves the file with `Cache-Control: no-store`.

The page polls `GET /api/state` and `GET /api/jobs?limit=400` every second. It keeps the
last JSON text and changes the page only when that text changes. The detail panel is
rebuilt only when that record changed, and never while a field in it has focus, so typing
in the detail panel or in the record boxes is left as it is. If the service cannot be
reached, the last data stays and polling continues.

Text that comes from the service (record values, application messages, labels, rule text)
is set as text, never as HTML. A button that is refused shows the response's `detail`
sentence in a small red line under that button. The line goes away after 8 seconds. The
page does not use an alert box.

Header pills: the worker pill is green "worker connected", red "worker not connected", or
grey "service unreachable" when `/api/state` fails. The model pill says "reads screens with
<model>", or "no model key: offline matcher".

| Panel | Contents and buttons (route called) |
| --- | --- |
| 1 Teach | Open app / Reset app data (`POST /api/app/launch` with reset false or true). Reset asks "Empty the demo application's data?". Skill name, checked for lower case as it is typed. Example record, filled once from `GET /api/samples`. Start watching (`POST /api/teach/start`) is disabled while the worker is not connected. While `state.teach` is set: "Watching: do the task once in the application, then press Stop.", then Stop - I am done (`POST /api/teach/stop`) and Cancel (`POST /api/teach/cancel`). Stop shows "Learning..." until the answer, then selects that skill in panel 2 |
| 2 What it learned | The skill selector lists `state.skills`. When the page opens it selects the newest by `created`. `GET /api/skills/{name}` supplies the title, description and engine. The table is Incoming field, Screen field (label, automation id in small grey), Conversion (the chain in words; badges "optional", "cross-check", "not demonstrated"), Meaning. The steps are one line ("Neu > supplier_no > ... > Buchen > Yes"). Then "Done when the application says: <success text>", the taught answers with when and the question, and the notes. Rules: outcome, the application's words with the meaning under them, what was tried. A row opens its evidence record. With no rules: "No rules yet: Research the app finds them." Research the app posts `/api/skills/{name}/research`. A 404 or 405 shows "Research is not available yet." and nothing else. While `state.research` is running the banner is "experiment n of N ...". Tabs Script and Contract are monospace and read-only, each with a copy button. API shows a curl line for `/api/skills/{name}/run` with the example, a link to `/docs`, and the record schema |
| 3 Use it | One-record box, prefilled from the skill's example, then Send record (`POST /api/skills/{name}/run?wait=false`). Invalid JSON shows "That is not valid JSON: <error>" and sends nothing. Many records, or a file of `.csv` or `.json`, then Send batch (`POST /api/skills/{name}/batch`). The content type is `application/json` or `text/csv` from the first character. The page shows "<n> records queued" |
| Records | Status chips with counts. A click filters, and a second click clears the filter. Columns: status, the first 5 record fields, message, reference, time. Newest first. Clear list asks "Delete all records from the list?" and posts `/api/jobs/clear`. Labels: done (green), rejected by app (red), needs a person (amber), error (grey-red), entering (blue, pulsing), queued (grey), dismissed (light grey) |
| Detail side panel | Slides in from the right. Order: outcome, stage sentence (intake: "Stopped before the application: nothing was typed."; app: "Entered through the application's screen."), attempt, message, problems (one line each, with the field). Then, only for needs a person, rejected by app and error: the application's question with one button per offered answer and "Always answer this way", then retry `{answer: {question, press, always}}`; for each unmapped or option problem a drop-down and Remember and enter, then retry `{mapping: {field, code, option}}`; a cross-check "The application shows <X>; the record says <Y>."; the editable record with Enter again (retry `{record}`) and Dismiss. Then the typed values, the screenshot from `/api/blobs/<name>` (a click enlarges it), the script log (collapsed) and the record as received. After a retry the panel shows "Sent again: queued" and stays on that record |

Status labels shown: done, rejected by app, needs a person, error, entering, queued, dismissed.

---

## 10. What the test suite covered (re-test these)

No VM needed: `tests/fake_guest.py` imitates the worker over the real GuestLink (polls,
resolves) and the demo app's rules (IBAN mod-97, supplier master, duplicates, approval
question, gross mismatch) and counts commands in flight.

`uv run python tests/fake_guest.py --port 8765` connects to `apprentice serve` on this
laptop as if it were the Windows worker. It reads the guest token the service already
wrote, polls, and runs records with the same simulated application the tests use. Teaching
is answered with `tests/traces/real_tab.json`. It prints one line for each command it
answers. Ctrl+C ends it. This is how the page is clicked through without the VM.

`tests/fixture_trace.py` is a hand-built trace in the recorder format (Neu, fill form, Buchen, confirm dialog). The LLM
tests run a fake OpenAI-compatible HTTP server.

| Area | Tests |
| --- | --- |
| understand (fixture trace) | every typed field bound to the right incoming field; labels from the screen; formats learned; lookup generalised only where evident; app-filled fields become cross-checks; untouched check box still bound; steps follow the demonstration; success is the app's confirmation; prepare of a clean record; six unclear records go to a person before the app (date `03/12/2026`, code `NET14`, amount `1.234,50`, empty cost_center, unknown field, bool `maybe`); CSV strings work like JSON values; script plain and ordered; without example the schema comes from the screen; json_schema; helpers; amount grouped with a non-breaking space; half-taught task never reported done; words and traces cannot put code into the script |
| real traces (5 recordings: tab, mouse, keys, hasty, typos) | every field bound; steps follow the demonstration; confirmation dialog and its button learned; success is the status line; example passes its own contract and compiles |
| service (fake guest) | teaching writes contract and script; clean record entered and confirmed; app's rejection reported in its words; unclear record never reaches the app; a person teaches an unknown code once; app question goes to a person and the answer can be kept; bulk and API share one serial queue (never more than one command in flight); HTTP surface |
| llm | a good answer is merged under the rules; non-JSON answer changes nothing; wrong shape changes nothing; slow model is given up on; no network shows at once; without a key the model is not called |
| research | battery changes one typed value at a time; every experiment still fits the contract; a rule is the app's sentence with evidence; accepted or intake-stopped record is no rule; newer observation replaces old and keeps a written meaning; a proposed rule must quote a record that reached the app; experiments find refusals and leave nothing behind; rules survive a rebuild and get a meaning only with evidence; refused on a non-test copy; only a listed test copy may be experimented on |
| mcp | tool list has the skill with its schema plus the three fixed tools; description explains outcomes and lists rules; at most 12 rules; stays short enough; no rules section without rules; ok returns reference; rejected is a normal result; needs_review carries buttons; cross-check mismatch names both values; error marked as error; error mentions a disconnected worker; refused record reported with reason; unknown tool is an error; service down tells to start it; review queue lists only waiting records; record shows one and reports an unknown one; answer relays the choice and returns the outcome; answer refuses an unoffered button; answer refuses without an open question; end to end through the SDK over stdio |

The page's JavaScript was never tested automatically: click through the demo order in
`docs/PLAN.md` by hand after a change. The real-trace tests depend on recordings made with
the old recorder; they have to be recorded again with the new one.
