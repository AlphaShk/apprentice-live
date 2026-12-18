# The Windows side: what the prototype learned, in words

This is the knowledge from the prototype's Windows-side code (worker, UI runtime, recorder,
scripted person), written down so it can be rebuilt from scratch. No code from the prototype
is carried over. Read it with `docs/ARCHITECTURE.md` (protocol overview, trace and contract
formats, run outcomes) and `.grok/skills/legacy-ui-powershell/SKILL.md` (symptom table, the
two big UI Automation traps, PowerShell 5.1 gotchas, "act like a person" table). What those
two files already say is referred to, not repeated.

Rebuild order that worked: UI runtime module first (it is needed by the worker and the
scripted person), then the worker, then the recorder, then the scripted person.

---

## 1. The worker (`guest/worker.ps1`)

### Why it is shaped this way

- It must run **inside the logged-in interactive desktop session**. A process started by a
  service, over SSH, or by a scheduled task "whether the user is logged on or not" lands in a
  session without a desktop: UI Automation sees no windows and `SendInput` goes nowhere.
- It makes **outbound HTTP calls only** (long-poll for a command, post the result, upload
  blobs). The guest needs no open port and no firewall rule.
- It runs a **fixed set of commands**. Files are written only under the root folder, and
  only scripts under the root are run. Since `put_file` + `run_script` together run anything,
  the real guard is the token and the host's local-network check, not the command list.
- ASCII-only source (PowerShell 5.1 reads BOM-less files as ANSI).

### Start-up

Parameters: `-HostUrl` (mandatory, trailing slash trimmed), `-Token`, `-Root` (default
`C:\apprentice`). `$ErrorActionPreference = 'Stop'`. It sets its console window title, creates
`<root>\var\jobs`, imports `<root>\guest\LegacyUI.psm1` once (so every record afterwards costs
no module start-up), and makes a **boot id** (a new GUID per process). The boot id goes on
every poll; when the host sees a new one it knows the worker restarted (and can, for example,
forget in-flight state).

HTTP is done with `System.Net.WebClient`, never `Invoke-RestMethod` (encoding guessing, proxy
lookup of seconds per call). Each request gets a fresh client with:

    $wc.Encoding = [System.Text.Encoding]::UTF8
    $wc.Proxy = $null
    $wc.Headers['X-Apprentice-Token'] = $Token

### The loop

1. `GET <host>/guest/poll?wait=20&boot=<bootid>` with `DownloadString`. The host holds the
   request open up to `wait` seconds (clamped 1..25) and answers either **204 with no body**
   (DownloadString returns an empty string: just poll again) or one command as JSON.
2. If the request throws (host down, network gone): print "host unreachable" once (not on
   every retry), sleep 2 s, retry. Print "connected to host" once when it comes back.
3. Parse the command (`ConvertFrom-Json`): shape `{ "id": "...", "type": "...", "args": {...} }`.
   The host sends **ASCII-only JSON** (`ensure_ascii`), because 5.1 guesses encodings badly.
4. `shutdown` is handled in the loop itself: post `{id, ok:true, result:{bye:true}}` (errors
   ignored), then leave the loop (process ends with code 0, so the launcher does not restart it).
5. Every other command runs inside `try/catch`:
   success body `{ id, ok: true, result: <hashtable> }`,
   failure body `{ id, ok: false, error: <exception message>, detail: <script stack trace> }`.
   The worker never dies from a failing command.
6. `POST <host>/guest/result` with `Content-Type: application/json; charset=utf-8`, body from
   `ConvertTo-Json -Depth 12 -Compress` (always pass `-Depth`). If the post fails, log it and
   carry on. The host decodes with `utf-8-sig` to tolerate a BOM.
7. If the command set the restart flag (only `update` does), print a line and `exit 42`.

Host side, for the rebuild: commands are queued, one in flight at a time; a command whose
caller already gave up (timed out) is skipped rather than handed out; the worker counts as
connected if it polled within ~35 s or a command is in flight (a long `run_script` does not
poll). The host checks the token header on every `/guest/*` path (401 otherwise) and refuses
any client that is not loopback or a VM network (403).

### Blobs

Binary results are uploaded separately: `POST <host>/guest/blob/<name>` with
`Content-Type: application/octet-stream`, body via `UploadData` of the file bytes. The JSON
result then only carries the blob name. Names used: `inspect-<cmdid>.json`,
`trace-<cmdid>.json`, `shot-<cmdid>.png`. The host validates names against a strict pattern.

### Commands

| type | args | does | result |
| --- | --- | --- | --- |
| `ping` | none | identity and session check | `pong, user, computer, powershell (version), arch (PROCESSOR_ARCHITECTURE), session (SessionId), interactive (Environment.UserInteractive), os (Win32_OperatingSystem caption)` |
| `put_file` | `path` (relative to root), `content`, `bom` (bool) | creates the folder, writes the text; UTF-8 **with BOM** when `bom` is true (generated scripts), without otherwise; if the path is the UI module itself it re-imports it | `{}` |
| `launch_app` | `reset` (bool; a missing flag is false) | always FIBU-EINGANG (`guest\dist\FibuEingang.exe`). With `reset`: kill every `FibuEingang` process, wait 400 ms, start the exe with `/reset`. Without: if a window is already up, only bring it to the front, else start it. Wait up to 15 s (200 ms steps) for a main window (`App 'FibuEingang' did not show a window.` otherwise), then activate it | `pid, title` |
| `close_app` | `process` | `Stop-Process -Force` on all of that name | `closed: true` |
| `inspect` | `process` (default `FibuEingang`) | runs `ApprenticeRecorder inspect` hidden into `var\inspect.json` and uploads it as `inspect-<cmdid>.json`. Exit code 3 becomes "The application ... is not running or shows no window." | `blob` |
| `record_start` | `process` (default `FibuEingang`), `max_seconds` (default 900) | stops any older recorder, deletes `var\trace.json`, its `.ready` and `var\stop.flag`, starts `ApprenticeRecorder record` hidden and waits up to 20 s for the `.ready` file (the person may start only then). A recorder that exits first is an error with its exit code in words | `recording, pid` |
| `record_stop` | `cancelled` (bool) | writes `var\stop.flag`, waits up to 30 s for the recorder to exit (it takes a final look first; the host waits 40 s), uploads `var\trace.json` as `trace-<cmdid>.json`. With `cancelled` the trace is deleted instead. No recorder and no trace: "No recording is running." | `blob` (or `cancelled`) |
| `run_script` | `script` (relative path), `record_json` (string) | writes the record to `var\jobs\<cmdid>.record.json` (UTF-8, no BOM), deletes any old result file, runs the script **in the worker's own process** with `-RecordPath` and `-ResultPath` (`var\jobs\<cmdid>.result.json`), output to `Out-Null`. No result file is an error. If the result names a screenshot file that exists, uploads it as `shot-<cmdid>.png` and deletes it | `json` (the result file's raw text), `screenshot_blob` (name or empty) |
| `screenshot` | none | full primary screen to PNG (`Save-UiScreenshot`), upload, delete | `blob` |
| `update` | none | `Invoke-WorkerUpdate`: kill `FibuEingang` and `ApprenticeRecorder`, wait 600 ms, download `<host>/guest/bundle.zip` to `<root>\bundle.zip`, `Expand-Archive -Force` over the root, set the restart flag. The flag is honoured only after the result is posted | `updated, bytes` |
| `exec` | `command` (PowerShell text), optional `timeout` (the host's wait; the worker does not enforce it) | runs the text **in this process** (the module and `Invoke-WorkerCommand` are visible), merges every stream with `*>&1`, formats with `Out-String -Width 250`. An exception is still success: the text is `ERROR: <message>` and the stack trace | `output` |
| `shutdown` | none | see the loop | `bye` |
| anything else | | `Unknown command '<kind>'.` | `ok: false` |

Path rule for every relative path from the host (`Resolve-GuestPath`): refuse empty, refuse
anything containing `..`, refuse rooted paths (`[IO.Path]::IsPathRooted`); otherwise
`Join-Path $Root $relative`.

"Running app" means a process of that name whose `MainWindowHandle` is not zero (a starting or
hidden instance does not count).

`exec` is a worker command. `POST /guest/dev/exec` with `{command, timeout}` queues kind
`exec` and expects `{output}`. The worker runs `command` in-process, so a caller can reach
`Invoke-WorkerCommand <kind> <args>` (the same dispatcher the poll loop uses) and every UI
function. Every stream is collected and formatted with `Out-String -Width 250`. On an
exception the worker still answers `ok: true`; the text is `ERROR: <message>` followed by
the stack trace. `run_script` is unchanged and is what a generated `run.ps1` uses.
`apprentice guest exec "<powershell>"` posts `{command}` to that route (optional
`--timeout`, otherwise the host waits 120 s). `apprentice guest update` (`make guest-update`)
POSTs to `/guest/dev/update`, which sends the `update` command and waits until the boot id
changes. That command runs `Invoke-WorkerUpdate`. The same function can be called from
`exec`. `exit` inside an `exec` script block ends the worker; a file run with `&`
(`run_script`) ends only the file.

### Why update ends with exit code 42

A module's compiled helper class (`Add-Type`) cannot be replaced inside a running process,
so new files only take effect in a new process. The worker exits with 42 *after* posting the
result; the launcher loops on that code.

### Pairing and bootstrap (first install)

1. On the host, pairing is opened for N minutes (default 10, clamped 1..30). It prints one
   line per VM network for a person to type into PowerShell on the Windows desktop:
   `irm http://<host-address>:<port>/p | iex`.
2. `/p` answers **once** (then closes) and only while pairing is open, because the script it
   returns carries the token. Otherwise 403 with a sentence saying how to reopen it.
3. The returned bootstrap script:
   - `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force` (this window only;
     Windows refuses script files by default);
   - creates the root folder;
   - stops any older worker: `Get-CimInstance Win32_Process -Filter "Name='powershell.exe'"`
     filtered on `CommandLine -like '*guest\worker.ps1*'`, then `Stop-Process`;
   - stops the recorder and the demo app, waits 500 ms;
   - downloads `/guest/bundle.zip` with the token header (WebClient, no proxy) and expands it
     over the root;
   - writes `start-worker.cmd` (ASCII, CRLF line ends) and starts it minimized.
4. No Windows password, no VMware credentials, no remote-execution service. A PIN-only Windows
   account has no password, which is why an earlier `vmrun` route was abandoned.

`start-worker.cmd` contents, in words: `@echo off`, window title, a label `:again`, then
`powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<root>\guest\worker.ps1" -HostUrl
<base> -Token <token> -Root <root>`, then `if %ERRORLEVEL%==42 goto again`; any other exit
prints "The worker has stopped..." and `pause >nul` so the window stays readable. **The file
contains the token**: it is a secret, never copy it out of the VM. After the first pairing a
person double-clicks it to start the worker after a reboot.

The bundle contains: `guest/LegacyUI.psm1`, `guest/worker.ps1`, `guest/dist/*.exe` and
`*.exe.config`, `guest/tests/*.ps1`.

### Files on the guest (`C:\apprentice`)

| Path | What |
| --- | --- |
| `start-worker.cmd` | launcher with host address and token (secret) |
| `bundle.zip` | last downloaded bundle |
| `guest\worker.ps1`, `guest\LegacyUI.psm1` | worker and UI runtime |
| `guest\dist\ApprenticeRecorder.exe(.config)`, `guest\dist\FibuEingang.exe(.config)` | recorder and demo app |
| `guest\tests\demo_human.ps1` | scripted person |
| `skills\<name>\run.ps1` | generated scripts (put there with `put_file`, BOM) |
| `var\trace.json`, `var\trace.json.ready`, `var\stop.flag` | recording hand-shake files |
| `var\inspect.json` | last inspect output |
| `var\jobs\<cmdid>.record.json`, `.result.json` | per-run input and output (they accumulate) |
| `%TEMP%\apprentice-shots\shot-<yyyyMMdd-HHmmss-fff>.png` | screenshots before upload; the folder stays |

Generated scripts live two levels under the root, so they import the module with
`Join-Path $PSScriptRoot '..\..\guest\LegacyUI.psm1'`.

---

## 2. The UI runtime (`guest/LegacyUI.psm1`)

Stock Windows PowerShell 5.1 and .NET Framework 4.8 only; nothing installed on the legacy
machine. ASCII-only. Every write goes through the screen like a person (focus, keys, read
back); controls are found by identity, never by position.

### What importing the module does (order matters)

1. `Add-Type -AssemblyName` for `UIAutomationClient`, `UIAutomationTypes`,
   `System.Windows.Forms`, `System.Drawing`.
2. Compiles a static C# helper class `ApprenticeNative` with `Add-Type -TypeDefinition`
   (referencing `UIAutomationClient` and `UIAutomationTypes`), guarded so a re-import does not
   fail: `if (-not ('ApprenticeNative' -as [type])) { Add-Type ... }`. The class is global to
   the process, so scripts that import the module can call it directly.
3. `[ApprenticeNative]::SetProcessDPIAware()` in a try. UI Automation reports physical
   pixels; without this, screenshots and the few coordinate clicks are off on scaled displays.
4. `[ApprenticeNative]::LoadUiaProviders()` before any `AutomationElement` call (trap 1 in the
   skill file: must be compiled code, marked `NoInlining`).
5. Module state: a run log list, the stored answers, the key-name table, the list of
   transient window classes and the list of negative button captions.

Exports: every function matching `*-Ui*`, plus `Connect-LegacyApp`.

### `ApprenticeNative` (the C# helper), member by member

| Member | Does | Technique / why |
| --- | --- | --- |
| `TopWindows(pid)` | visible top-level window handles of a process | `EnumWindows` + `GetWindowThreadProcessId` + `IsWindowVisible`. UI Automation hangs owned dialogs under their owner, so its tree cannot answer this (trap 2) |
| `SetProcessDPIAware()` | public P/Invoke | see above |
| `LoadUiaProviders()` | `ClientSettings.RegisterClientSideProviders(new ClientSideProviderDescription[0])` | trap 1; `[MethodImpl(MethodImplOptions.NoInlining)]` is required |
| `Chord(mods[], vk)` | press and release one key with modifiers held | one `SendInput` batch: modifiers down, key down, key up, modifiers up in reverse. Keys `0x21..0x28` (PgUp, PgDn, End, Home, arrows), `0x2D` (Ins), `0x2E` (Del) get `KEYEVENTF_EXTENDEDKEY` (0x0001), otherwise they are taken as the numeric keypad keys |
| `TypeText(text, perKeyDelayMs)` | types characters | per char: `wVk = 0`, `wScan = char`, flags `KEYEVENTF_UNICODE` (0x0004), then the same with `KEYEVENTF_KEYUP` (0x0002); independent of the keyboard layout (umlauts, `@`, `\` all work). Optional sleep per char (the runtime uses 4 ms) |
| `Click(x, y)` | left click at a screen point | `SetCursorPos`, 40 ms, `SendInput` mouse `LEFTDOWN` (0x0002), 40 ms, `LEFTUP` (0x0004) as two separate calls |
| `IsForeground(h)` | `GetForegroundWindow() == h` | |
| `Activate(h)` | bring a window to the front like a taskbar click | if minimized (`IsIconic`), `ShowWindow(h, 9)` (SW_RESTORE). Then `AttachThreadInput` of our thread to the foreground window's thread and to the target's thread, `BringWindowToTop`, `SetForegroundWindow`, detach both, poll up to 10 x 30 ms. If still not in front: send a harmless key (`Chord` with VK `0xFC`, VK_NONAME) so this process becomes "the one that produced the last input", which Windows requires before it allows a foreground change, then `SetForegroundWindow` again and poll |
| `ComboSelected(h)` | selected text of a classic combo box | `SendMessage` `CB_GETCOUNT` (0x0146); count <= 0 means "not a classic combo, ask UIA" (returns null); `CB_GETCURSEL` (0x0147) < 0 returns empty string; `CB_GETLBTEXTLEN` (0x0149), then `CB_GETLBTEXT` (0x0148) into a `StringBuilder(len + 2)` |
| `ComboItems(h)` | all items of a classic combo box | same messages, at most 1000 items |

The `INPUT` structure is declared as `type` + a union (`LayoutKind.Explicit`, both members at
`FieldOffset(0)`) of `MOUSEINPUT {dx, dy, mouseData, dwFlags, time, dwExtraInfo}` and
`KEYBDINPUT {wVk, wScan, dwFlags, time, dwExtraInfo}`; `type` is 0 for mouse, 1 for keyboard;
the size argument is `Marshal.SizeOf(typeof(INPUT))`. The union must include `MOUSEINPUT`
(the largest member) or the size is wrong on 64-bit and `SendInput` silently does nothing.

Two `SendMessage` overloads are needed: one with `StringBuilder lParam` and
`CharSet.Unicode` (for `CB_GETLBTEXT`), one with `IntPtr lParam`.

### Key names (`Send-UiKey`, steps of kind `key`)

`ENTER 0x0D, TAB 0x09, ESC 0x1B, SPACE 0x20, BACKSPACE 0x08, DELETE 0x2E, HOME 0x24, END 0x23,
UP 0x26, DOWN 0x28, LEFT 0x25, RIGHT 0x27, PGUP 0x21, PGDN 0x22, CTRL 0x11, ALT 0x12,
SHIFT 0x10, F1..F24 = 0x70..0x87`. Any other single character is sent as its upper-cased
character code as VK (works for A-Z and 0-9). Names are matched upper-cased; anything else
stops the run with `error`. These names match what the recorder writes (section 3).

### Outcome plumbing

A run ends in exactly one of `ok | rejected | needs_review | error` (meanings in
ARCHITECTURE.md). The mechanism: **every outcome, success included, is a thrown exception.**

| Function | Purpose |
| --- | --- |
| `New-UiStop -Status -Message -Data` | builds a `System.Exception` with `Data['apprentice_status']` and `Data['apprentice_data']` |
| `Stop-UiRun status [message] [data]` | throws it; status is validated against the four values |
| `Invoke-UiRun -Body {scriptblock} -ResultPath` | resets the log, runs the body (`| Out-Null`), catches. Walks `InnerException` until it finds one carrying `apprentice_status` (PowerShell wraps exceptions thrown inside script blocks and method calls). If found: status, message, data from it. If not: `error`, message `<ExceptionType>: <message>`, data `{ at = InvocationInfo.PositionMessage }`. A body that ends without throwing is `error` "Script ended without reporting an outcome". A `screenshot` key in data is moved to the top level; a non-ok result without one gets a fresh screenshot. Always writes the result |
| `Write-UiResult` | ordered object `status, message, data, log, screenshot, finished` (UTC ISO 8601), `ConvertTo-Json -Depth 8`, written UTF-8 without BOM, also returned as text |
| `Reset-UiLog`, `Write-UiLog text`, `Get-UiLog` | per-run log lines `HH:mm:ss.fff text`; `Get-UiLog` returns `, $list.ToArray()` |

The result's `screenshot` is a path on the guest; the worker uploads and deletes it.

Generated script prologue, in words: `param([Parameter(Mandatory)]$RecordPath, $ResultPath)`,
`$ErrorActionPreference='Stop'`, import the module, read the record with
`Get-Content -Raw -Encoding UTF8 | ConvertFrom-Json`, `$v = $record.values`,
`Set-UiAnswers $record.answers`, then `Invoke-UiRun -ResultPath $ResultPath -Body { ... }`
whose body starts with `Connect-LegacyApp` (with `-ExePath` if known), `Clear-UiDialogs`, and
reads the success control's current text into `$before` before any step.

### Finding the app, windows and controls

**`Connect-LegacyApp -ProcessName [-ExePath] [-TimeoutMs 15000]`** Polls every 250 ms for a
process of that name with a main window; starts `ExePath` once if given and present; gives up
with `error`. Returns an object `{ ProcessName, Id, Handle (main window), Main (AutomationElement
FromHandle) }` and activates the main window. This `$app` object is passed to everything.

**`Get-UiDialogs $App`** Every extra visible top-level window of the process, right now. For
each handle from `TopWindows` except the main window: `AutomationElement.FromHandle`; skip
transient classes (`ComboLBox` = an opened drop-down list, `#32768` = a popup menu,
`SysShadow`, `IME`, `MSCTFIME UI`, anything like `*tooltips_class32*`). Walk all descendants:
`Text` elements with a name go into the text (joined with LF, every CR removed, because stored
patterns use LF only); `Button` elements with a name go into buttons, except the title-bar
buttons (`AutomationId` `Close`, `Minimize`, `Maximize`, `Restore`). Returns objects
`{ Element, Handle, Title, ClassName, Text, Buttons = [{ Name, Id, Element }] }`. Catches
`ElementNotAvailableException` and `ArgumentException` per window (the window vanished between
listing and reading). Returns with `return , $found` so an empty or one-element result stays
an array (5.1 unrolls arrays on return otherwise).

**`Resolve-UiRoot $App $Window`** (internal helper, exported by the pattern) `'main'` or empty
gives the main element; an `AutomationElement` is used as is; a dialog object gives its
`Element`.

**`Find-UiControl $App -Id | -Name [-Type] [-Window main|dialog] [-Index 1] [-TimeoutMs 4000] [-Optional]`**
Builds a `PropertyCondition` on `AutomationIdProperty` (or on `NameProperty` when there is no
id) plus one on `ControlTypeProperty`. The control type comes from its programmatic name by
reflection: `[System.Windows.Automation.ControlType].GetField($Type).GetValue($null)`. Two
conditions are combined into an `AndCondition`, which needs the one-array-argument form:

    New-Object System.Windows.Automation.AndCondition -ArgumentList (, [System.Windows.Automation.Condition[]]$conds)

Searches `TreeScope.Descendants` of the root, every 120 ms until the timeout, and returns the
`Index`-th match (1-based: the same id or name can occur more than once). Not found:
`-Optional` returns null, otherwise `error` "Control not found ... The screen may have
changed since it was taught."

**`Get-UiValue $Element`** What the control shows, by control type (type taken from
`ProgrammaticName` minus the `ControlType.` prefix):

| Type | Read as |
| --- | --- |
| CheckBox | `TogglePattern` state: `on` / `off` |
| RadioButton | `SelectionItemPattern.IsSelected`: `on` / `off` |
| ComboBox with a native handle | `ComboSelected` (a drop-down list that cannot be typed into often has no Value pattern); falls through if null |
| StatusBar | its `Name`; if empty, the names of all descendants joined with ` | ` (some status bars keep text in parts) |
| Text, Button | `Name` |
| anything with `ValuePattern` | `Value` |
| otherwise | `Name` |

Use `TryGetCurrentPattern(<Pattern>::Pattern, [ref]$p)`. PowerShell 5.1 has no ternary: the
code uses `return $(if (...) { 'on' } else { 'off' })`.

**`Get-UiOptions $Element`** `ListItem` descendants' names; if none (a closed classic combo has
no list items) and the element has a native handle, `ComboItems`. Returned with `, $names`.

### Writing like a person

**`Set-UiFocus $App $Element [-WindowHandle]`** Activates the main window (or the given dialog
window) if it is not in front. A disabled control stops the run with `error` (the app is not in
the state the script expects). `SetFocus()`, retried once after 150 ms. Then waits up to
20 x 25 ms for `HasKeyboardFocus`; it does not fail if focus never shows (the read-back will).

**`Send-UiKey $App KEY [-Mods CTRL,ALT,...] [-WindowHandle]`** Runs the surprise guard first
unless a window handle is given (then the key is meant for that dialog). Activates, sends one
`Chord`, logs, sleeps 60 ms.

**`Wait-UiValue $Element expected [-TimeoutMs 1500]`** Polls `Get-UiValue` every 40 ms until
it equals the expected text **case-sensitively** (`-ceq`), returns what it last read either way.

**`Set-UiText $App -Id -Name [-Type Edit] [-Index] -Value -Label`** Guard, find, focus, then
Home, Shift+End (select the content; old controls do not know Ctrl+A), then Delete if the value
is empty, otherwise `TypeText` at 4 ms per character. Read back with `Wait-UiValue`; any
difference (`-cne`) is `needs_review` "Field ... shows ... after typing ... The app changed or
refused the input." Declare `-Value` with `[AllowEmptyString()]` or a mandatory empty string
is refused by 5.1.

**`Select-UiOption $App -Id ... -Value -Label`** Guard, find, read the options; if the value is
not among them, `needs_review` listing what is offered (`[Array]::IndexOf([string[]]$options,
$value)`). Otherwise focus, Home, then Down as many times as the option's position, without
opening the list, so the app's own change handlers run. Read back as above.

**`Set-UiCheck $App -Id ... -Value $bool`** Reads `on`/`off`; only if it differs, focus and
Space; read back; mismatch is `needs_review`.

**`Invoke-UiButton $App -Id ... [-Window main|dialog]`** Guard only for the main window (a
button inside a dialog is pressed while that dialog is open, by design). Focus (with the
dialog's handle when the window is a dialog), Space, 80 ms. Never `InvokePattern.Invoke`: it
blocks until a modal dialog opened by the button is closed.

**`Invoke-UiMenu $App 'Top','Sub*'`** The one place that clicks by coordinates. Level 0 looks
for `MenuItem` descendants of the main window; deeper levels look in top-level windows of the
process with class `#32768` (open popup menus), found as `RootElement` children with a
`ProcessIdProperty` condition. Names match with `-like` (wildcards allowed). Up to 2.5 s per
level, then click the centre of the item's `BoundingRectangle`, wait 150 ms. Relies on the
process being DPI-aware.

### Dialogs, the surprise guard and outcomes

**`Set-UiAnswers $answers`** Stores a person's answers for this record (objects with `match`, a
`-like` pattern of the question text, and `press`, the button caption), dropping nulls.

**`Assert-UiNoSurprise $App`** Called before every action on the main window. Up to 4 times: if
any dialog is showing, hand the first to `Resolve-UiUnknownDialog` (which either answers it
from the stored answers and returns, or stops the run).

**`Resolve-UiUnknownDialog $App $Dialog $Answers`** A dialog nobody taught.
Takes a screenshot first (evidence). If a stored answer's pattern matches the text, press that
button and return `answered`. Otherwise:
- one button (or none): the app is telling, not asking. Press the one button, then stop with
  `rejected`, message = the app's own text, data `dialog_title`, `screenshot`;
- several buttons: the app is asking. Press the first button whose caption is in the negative
  list `No, Nein, Cancel, Abbrechen, Abbruch, Non, Annuler` so nothing is saved, then stop with
  `needs_review`, data `question, buttons, declined_with, note, dialog_title, screenshot,
  blocked`. With no negative caption the dialog is left open and `blocked` is true (the queue
  must pause). Captions follow the Windows display language: on other languages extend the list.

**`Wait-UiDialog $App [-TimeoutMs 2500]`** First dialog that appears, polling every 80 ms, or null.

**`Close-UiDialog $App $Dialog -ButtonId | -ButtonName`** Find the button by id or caption
(none: `needs_review`), activate the dialog's window, `SetFocus` the button (errors ignored),
60 ms, Space. Then wait up to 3 s (60 ms steps) until no dialog with that handle remains;
otherwise `error`.

**`Test-UiDialogMatch $Dialog -TextLike -Title`** Title must be equal if given; text must match
the `-like` pattern if given. The patterns are produced on the host with digits turned into
`*` and the `-like` wildcard characters escaped with a backtick (`?` becomes `` `? ``).

**`Confirm-UiDialog $App -Title -TextLike -ButtonId -ButtonName -Key [-TimeoutMs 5000]`** For a
dialog that is part of the taught task. Wait for a dialog; none in time is `needs_review`
"Expected the app to ask ... but it did not" (`expected_dialog`). If it matches: press the taught
key (`Send-UiKey` with the dialog's handle, then wait up to 3 s for it to close, else `error`) or
the taught button (`Close-UiDialog`). If it does not match, it is the app's own rejection or a
question: `Resolve-UiUnknownDialog`, and if that returns (answered), wait again with a fresh
deadline.

**`Assert-UiValue $App -Id ... -Expected -Label -Field`** Cross-check of a field the app fills in
itself. Waits up to 2 s for the expected text; mismatch is `needs_review` "The app shows ... but
the record says ... Nothing was saved." with data `field, label, app_value, sent_value`.

**`Wait-UiSuccess $App -Id ... -Pattern regex -Before text [-TimeoutMs 6000]`** The task is done
only when the app says so where it said so while being taught. Polls every 80 ms: any dialog
goes through `Resolve-UiUnknownDialog` (and re-arms the deadline); otherwise read the control,
and if the text differs from `$Before` **and** matches the regex, stop with `ok`, message = the
text, data `reference` (`$Matches[1]` if the regex has a group) and `confirmation`. Timeout:
`needs_review` with `status_text`. The `$Before` rule exists because a status line that already
shows last record's confirmation must not count; consequence: a confirmation that is always the
same text fails on the second run in a row.

**`Wait-UiQuiet $App [-Ms 1200]`** For tasks taught without a confirmation: run the guard every
100 ms for the period, then `ok` with an empty reference.

**`Clear-UiDialogs $App`** Before a run. Up to 3 rounds: a one-button dialog is pressed; a
dialog with a negative caption is declined; anything else stops the loop. If a dialog remains,
`needs_review` "a dialog from earlier that the script cannot dismiss safely", `blocked`.

**`Save-UiScreenshot [$App] [-Path]`** Primary screen bounds from
`System.Windows.Forms.Screen.PrimaryScreen.Bounds`, `System.Drawing.Bitmap` +
`Graphics.FromImage(...).CopyFromScreen(...)`, saved as PNG; default folder
`%TEMP%\apprentice-shots`. Returns the path, or empty string on any failure (a screenshot must
never be the reason a run fails). Only the primary screen.

### Pitfalls collected while building it (with the reason)

- Comparisons of screen text are case-sensitive (`-ceq`, `-cne`); PowerShell's `-eq` is not.
- Every wait is a polling loop with a deadline from `(Get-Date).AddMilliseconds(...)`; no UI
  Automation event subscriptions are used anywhere, in the runtime or the recorder.
- Typed text is read back, never trusted: a lost focus, an input mask, or the app reformatting
  shows up there before anything is saved.
- Search controls under the right root: dialog buttons under the dialog's element, not the
  main window (a dialog is not a descendant of the main window in the tree used here, it is
  found by handle).
- The `$app` object's `Handle` is the main window; dialogs need their own handle for
  activation, which is why focus and key functions take `-WindowHandle`.
- Return arrays with the unary comma (`return , $x`); otherwise empty arrays become `$null` and
  one-element arrays become the element. The caller then assigns without `@()`:
  `$d = Get-UiDialogs $app`. `@(Get-UiDialogs $app)` wraps the array in another one, so the
  count is always 1 and "is a dialog open" is always true.
- Calls into `Chord` cast explicitly: `[ApprenticeNative]::Chord([uint16[]]@(), [uint16]0x24)`
  (an empty modifier list is a typed empty array; key codes are `[uint16]`).
- Text from `Get-Content` carries `PSPath` note properties, and `ConvertTo-Json` then writes
  an object instead of a string. Read text with `[IO.File]::ReadAllText`.
- `exit` inside an in-process script block (`exec`) ends the worker. A script file run with
  `&` (`run_script`) ends only that script.
- `Expand-Archive` in 5.1 accepts only paths whose names end in `.zip`, and it cannot
  overwrite an executable that is still running. Kill the app and the recorder first.
- `ConvertFrom-Json` turns `args: {}` into an empty object. A missing flag is `$null`; treat
  that as false.
- `[ApprenticeNative]::LoadUiaProviders()` runs before any UI Automation call (importing the
  module does it). Without it every control is a nameless `Pane`. The `Add-Type` guard keeps
  the class already loaded, so a re-import does not replace C#; restart the worker for that.

---

## 3. The recorder (`guest/recorder`, `ApprenticeRecorder.exe`)

Teaching only; replay needs nothing but PowerShell. Nothing is injected into the target.

### Command line

- `ApprenticeRecorder inspect --process <name> [--out file]` one snapshot (with drop-down
  options) as `{ version: 1, app: {...}, snapshot: { windows: [...] } }`, to stdout without `--out`.
- `ApprenticeRecorder record --process <name> --out trace.json --stop stop.flag [--max-seconds 900]`.

The process name may carry `.exe` (stripped); the first process of that name with a main
window is used. Exit codes: 0 done, 2 usage error, 3 process not found or without window.
`SetProcessDPIAware` first, so UI Automation rectangles and hook coordinates agree.
`app` info: `process, pid, exe (MainModule.FileName, may fail silently), window_title,
window_class, screen [GetSystemMetrics(0), GetSystemMetrics(1)]`.

### Record lifecycle

1. Delete stale stop and `.ready` files. Take the **initial snapshot** (with options); every
   window in it is "known", every control value in it is "already reported".
2. Start a **hook thread** (STA, background): install `WH_MOUSE_LL` (14) and `WH_KEYBOARD_LL`
   (13) with `SetWindowsHookEx(id, proc, GetModuleHandle(null), 0)`, then run a message loop
   (`Application.Run()`); low-level hooks are called on the installing thread and need its
   message loop. A WinForms `Timer` (150 ms) ends the loop with `Application.ExitThread()` when
   stopping; afterwards `UnhookWindowsHookEx`. The hook delegates are kept in static fields so
   the garbage collector cannot collect them while Windows still calls them.
3. Write `<out>.ready` and print `READY` (the worker waits for that file).
4. **Main loop** (main thread, 12 ms sleep per turn): if an input is queued, handle it and
   schedule a snapshot 250 ms later (when the app reacts: dialog, status text); otherwise poll
   the focus every 60 ms, take a routine snapshot (`Flush` without boundary) every 400 ms,
   check for the stop file or `max-seconds` every 200 ms.
5. On stop: a final boundary `Flush`, a final snapshot (without options), then write
   `{ version, app, recorded_at (UTC ISO), duration_s, initial, events, final, warnings }`.
   Events are **stably sorted by `t`** (insertion sort; the list is nearly sorted), because a
   routine snapshot can log the app's reaction before the input that caused it was handled.
   Warnings are `where: ExceptionType: message`, at most 50; handling errors never stop a
   recording. Delete `.ready` and the stop file.

Time `t` everywhere is seconds since the recorder started (a `Stopwatch`), not wall clock.

### Hooks and `Aim`

Hook callbacks must return at once or Windows silently removes the hook
(`LowLevelHooksTimeout`): they only build a small `RawInput` record and put it in a
`ConcurrentQueue`, then `CallNextHookEx`.

`RawInput`: kind (1 mouse down, 2 mouse up, 3 key down, 4 key up), button (1 left, 2 right),
x, y, vk, tick (ms), hwnd, root window class, in-target flag.

- Mouse: `WM_LBUTTONDOWN/UP` (0x201/0x202), `WM_RBUTTONDOWN/UP` (0x204/0x205) from
  `MSLLHOOKSTRUCT`. On button **down**, `Aim` with `WindowFromPoint(x, y)`.
- Keys: `WM_KEYDOWN/WM_SYSKEYDOWN` (0x100/0x104) and `WM_KEYUP/WM_SYSKEYUP` (0x101/0x105) from
  `KBDLLHOOKSTRUCT` (Alt combinations arrive as SYS messages). On key **down**, `Aim` with the
  focused window of the foreground thread: `GetGUIThreadInfo(0, ...)` (thread 0 = the
  foreground thread; set `cbSize` first), its `hwndFocus`, else `hwndActive`.

**`Aim`** records, *inside the hook*, the window handle, whether it belongs to the target
process (`GetWindowThreadProcessId`), and the class of its top-level window
(`GetAncestor(hwnd, GA_ROOT = 2)` + `GetClassName`). Only calls that read Windows' own tables
and return at once are allowed there (no UI Automation: it is cross-process and slow). Why it
must happen in the hook: reading the screen takes a few hundred milliseconds; by the time the
input is processed the app has reacted, the focus has moved, and a clicked dialog may be gone.

### `Handle` (one queued input, on the main thread)

Keys:
- Track modifiers from both the left/right and the generic VKs (Ctrl, Alt = Menu, Shift, Win)
  on down and up, then return. Other key-ups are ignored.
- Ignore keys not aimed at the target (typing in another window).
- The control the key was meant for is the one owning the aimed handle in the **newest of the
  last 8 snapshots** that knows that handle (`ByHandle`), else the current focus. Then poll
  the focus; mark both as touched.
- `CommandKeyName` decides key versus typing: F1..F24, ENTER, TAB, ESC; SPACE only when the
  focused control is a Button, CheckBox or RadioButton (in a text field it is a character);
  Ctrl+letter/digit or Alt+letter/digit, **but not Ctrl+Alt together** (that is AltGr on
  German layouts, i.e. typing `@`, `\`, `{`). Everything else is typing.
- Typing (and Ctrl+V) marks the aimed control as `typed` and remembers the tick of its last
  value key. Typing produces no event; only the resulting value does, later.
- A command key produces `{ t, type: key, key, mods: [CTRL, ALT, SHIFT, WIN], target }` and a
  boundary `Flush` with it as the action.

Clicks (button down only; ups are ignored):
- Ignore clicks outside the target.
- If the aimed handle is a control from a recent snapshot, its root window is not transient,
  and the control is a "leaf" type (Button, CheckBox, RadioButton, Edit, ComboBox, Text,
  Hyperlink, Document, Spinner, Slider), describe it from the snapshot (safe even if the click
  has since closed its window), with an empty `chain`.
- Otherwise ask live: `AutomationElement.FromPoint`, ignore other processes, describe it plus
  its **parent chain** (`TreeWalker.ControlViewWalker`, at most 16 levels), stopping at the
  element's own top-level window (`GA_ROOT`), because UI Automation would continue from a
  dialog into the window that owns it and file the click under the wrong window. The window is
  the known one from the snapshot, or a synthetic ref `{ key: "<class>|<title>", title,
  class_name, main: false, transient }`. Match it to a snapshot control if possible (`key`).
- Event `{ t, type: click, button: left|right, x, y, target }` and a boundary `Flush`.
  Coordinates are recorded for diagnosis only; nothing replays them.

`Match` (live element to snapshot control): by native window handle first; else same control
type and same AutomationId, or, when it has no id, same name.

`PollFocus`: `AutomationElement.FocusedElement`; if it belongs to the target, match it to a
snapshot control and remember it as `focusKey`; if that happens within 450 ms of the last input,
mark it touched (whatever holds the focus right after an input is what the person acted on).

### `Flush(boundary, action)`: what changed, and whose doing it was

Take a fresh snapshot, then:

1. **Windows**: a window key not seen before gives `window_opened` with the window summary
   (`key, title, class_name, main, text, buttons`); a known key now missing gives
   `window_closed` with its ref from the previous snapshot.
2. **Pending controls**: enumerate the input queue; every key-down still waiting there that is
   aimed at a control in this snapshot marks that control pending. Those keys were pressed
   before this look at the screen, so their effect may already be visible though nobody has
   yet noted where they went. A pending control is left alone until the look after them.
   Without this, a person who presses Tab and types on at once has their text put down as the
   application's doing (the `hasty` scripted person exists to catch this).
3. **Controls with a value**: first sighting is stored silently; unchanged is skipped; pending
   is skipped; between boundaries the focused **text** control is skipped (half-typed;
   drop-downs and check boxes change in one go, so they are reported at once).
4. **Whose change**: a text control (Edit, Document, Spinner) is the person's only if keys
   went into it (`typed`). Having had the focus is not enough: an app that clears its form
   after saving empties the field the cursor was left in. Any other control is the person's
   if it was `touched`. Everything else is `by: app`.
5. **When**: a person's change is dated by the last key that went into the control, else by
   the action that follows it; never by this look, which comes later and may already show the
   app's reaction. An effect must not sort in front of its cause. The app's changes and window
   events are dated when the look began, unless an input that can make the app react (a
   click, Tab, Enter, Esc, Delete, an F-key or a navigation key) was made while the screen was
   being read: then just after the last such input. Characters typed meanwhile do not count,
   or a hasty person's next field would sort in front of what the app did on leaving the last
   one. Dating by the start alone put "LiefNr filled in" before the Tab that caused it;
   dating by the end alone put it after the next field the hasty person typed.
6. **Order**: person's changes, then the action, then window events and app changes.
   Event: `{ t, type: change, target, old, new, by: user|app }`. Clear the control's marks.
7. At a boundary: drop all touched/typed/last-key marks except for pending controls (they stay
   on the books), poll the focus again (the action usually moved it), mark it touched.

Change `Aim` or `Flush` only with all five scripted people passing afterwards.

### Snapshot format (`Snapshot.cs`)

`Take(pid, mainHwnd, withOptions)`:
- Top-level windows from `EnumWindows` (visible, same process), **main window first**, so its
  key and its controls' keys never depend on dialogs.
- One `CacheRequest` built once: `TreeFilter = Automation.ControlViewCondition`, properties
  AutomationId, Name, ControlType, ClassName, BoundingRectangle, IsEnabled,
  IsKeyboardFocusable, IsOffscreen, NativeWindowHandle, `ValuePattern.ValueProperty`,
  `TogglePattern.ToggleStateProperty`, `SelectionItemPattern.IsSelectedProperty`. Every
  `FromHandle` / `FindAll` runs inside `using (Cache.Activate())` and reads `.Cached`: one
  cross-process round trip per call instead of one per property, which is what makes a
  snapshot fit in a few hundred milliseconds.
- Transient windows are skipped (same class list as the runtime).
- Window key: `main` for the main window, else `<class>|<title>`, with `#2`, `#3` for
  duplicates.
- Walk children recursively, depth at most 12, at most **800 nodes in total** per snapshot.
  Skip `TitleBar` and `ScrollBar`. Skip a child whose handle is itself a top-level window (an
  owned dialog appears under its owner in UI Automation; it is listed as its own window).
  Recurse only into containers: Window, Pane, Group, Tab, TabItem, ToolBar, MenuBar, Custom
  (not StatusBar: it is read as one value).
- Control key `<windowKey>/<id>` where id is: the AutomationId (`#n` for repeats); else, for a
  control with a value, `<Type>[n]` by order of appearance (its name may be its content, so the
  name cannot identify it); else `<Type>:<Name>` (`#n` for repeats).
- Indexes: by key, window by key, control by native handle (first wins).
- Values by type: Edit, Document, Spinner the Value pattern; ComboBox via `CB_*` messages
  first, Value pattern as fallback, options (only `withOptions`) from `ListItem` descendants
  else `CB_*` messages (at most 500); CheckBox `on/off/mixed`; RadioButton `on/off`; Text its
  name; StatusBar its name or its parts joined with ` | `; List, DataGrid, Table, Tree a
  summary `rows=N; last=<name of last row>` (enough to notice that the app appended a record).
- Per-window and per-element exceptions swallowed: `ElementNotAvailableException`,
  `COMException`, `InvalidOperationException`, `ArgumentException` (a window that went away).

JSON shapes: control `{ key, automation_id, name, control_type, class_name, rect: [x, y, w, h],
enabled, focusable, offscreen, depth, value?, options? }`; window `{ key, title, class_name,
main, rect, controls }`; selector used in events `{ key, window: {key, title, class_name,
main}, automation_id, name, control_type, class_name }`. Control type names are the
`ProgrammaticName` without the `ControlType.` prefix. Trace layout: ARCHITECTURE.md.

### The JSON writer (`Json.cs`)

Hand-written because .NET Framework 4.8 has no built-in JSON writer and the project takes no
NuGet packages. Decisions:
- **Output is pure ASCII**: every character outside 0x20..0x7E is written as `\uXXXX` (plus the
  usual `\" \\ \n \r \t`), so nothing downstream has to guess an encoding. Files are written
  UTF-8 without BOM.
- Numbers with `CultureInfo.InvariantCulture` (a German Windows would otherwise write `1,5`);
  doubles as `0.###`; NaN and infinity as `null`.
- An insertion-ordered dictionary type (`Obj`, implementing `IDictionary<string, object>`, with
  a chaining `Set(key, value)`) so the JSON reads top to bottom in a fixed order.
- Dispatch: null, string, bool, int/long/uint, double, any `IDictionary<string, object>` as an
  object, any other `IEnumerable` as an array, anything else as its invariant string.

### Build settings (recorder and demo app alike)

SDK-style `.csproj`, built **on macOS** with `dotnet build -c Release` in each project folder
(the SDK downloads the .NET Framework reference assemblies by itself; no Windows needed):

| Property | Value | Why |
| --- | --- | --- |
| `TargetFramework` | `net48` | .NET Framework 4.8 ships with Windows 10/11: nothing to install on the guest |
| `OutputType` | `Exe` (recorder, console; the worker starts it hidden), `WinExe` (demo app) | |
| `LangVersion` | `7.3` | the C# default for .NET Framework projects, pinned; also `Nullable disable` |
| `AppendTargetFrameworkToOutputPath` | `false` | output lands directly in the folder |
| `OutputPath` | `..\dist\` | both exes and their `.exe.config` in `guest/dist/` |
| `DebugType` | `none` | no pdb in the bundle |
| `SatelliteResourceLanguages` | `en` | no localized resource folders |
| references | `System.Windows.Forms`, `System.Drawing`, `WindowsBase` (for `System.Windows.Point`/`Rect`), `UIAutomationClient`, `UIAutomationTypes` | demo app: only Forms and Drawing |

No RuntimeIdentifier, no single-file publish, no self-contained runtime: a plain AnyCPU
framework exe plus its `.config` is what ships. On an ARM64 Windows guest, an AnyCPU .NET
Framework program built for a version before 4.8.1 runs as **emulated x64**; UI Automation and
the low-level hooks work across that boundary (the prototype ran this way on an ARM Windows 11
guest in VMware Fusion).

---

## 4. The scripted person (`guest/tests/demo_human.ps1`)

Plays the person during teaching so the recorder can be tested end to end with nobody at the
keyboard. It produces **real input** (`SendInput` through the runtime's `Chord`, `TypeText`,
`Click`), the same events a person's hands make, so it goes through the low-level hooks like
real typing. It is run inside the worker (via `guest exec`) while a recording is active.

It imports the runtime, connects to the app, and keys one example record through the screen:
open a new entry, fill each text field, pick two drop-down options by index, fill the rest,
save, answer the confirmation dialog, print the status bar. Parameters: one per field value,
the two option indexes, `-Style tab|mouse|keys`, `-KeyDelayMs` (between characters, default 25),
`-PauseMs` (after a field and after Tab, default 250), `-Typos`.

| Way of working | How |
| --- | --- |
| `tab` | click the New button, type, Tab to the next field, drop-downs with Home + Down x n + Tab, click Save, click Yes in the dialog |
| `mouse` | click into every field, never Tab; drop-downs: click the combo (opens it), find the opened list as a top-level window of class `ComboLBox` among `TopWindows` (not a child of the combo), click the n-th `ListItem`; click buttons |
| `keys` | no mouse at all: F2 for new, Tab, arrow keys, F10 to save, Enter in the dialog |

Tempers used by the selftest: `hasty` = `tab` with `-KeyDelayMs 5 -PauseMs 0` (types on the
instant after Tab, before the recorder has looked; catches the pending-key logic in `Flush`);
`typos` = `tab` with `-KeyDelayMs 180 -PauseMs 500 -Typos` (types half the value plus a wrong
`x`, pauses, Backspace, types the rest; catches attributing a corrected value). Slow human:
`-KeyDelayMs 300 -PauseMs 800`.

Helpers, in words: click a control = find it by id and type, click the centre of its
`BoundingRectangle`, wait 350 ms; after every key (Tab, Home, Down, F2, ...) wait `PauseMs`
clamped to 40..120 ms; after opening the dialog, wait up to 4 s with `Wait-UiDialog` and fail
loudly if it does not appear. The 40 ms floor matters: the recorder aims a key at the control
that has the focus when it is pressed, so Tab, Home, Tab within 2 ms (no hand does that) files
the Home under the field before and loses the drop-down's binding. 40 ms is still far inside
the recorder's 250..400 ms between looks, which is what `hasty` has to beat. Clicks by coordinates are fine here (it imitates a hand) and only here.

---

## 5. Reference lists

### Win32 APIs (P/Invoke)

| DLL | Function | Used in |
| --- | --- | --- |
| user32 | `SendInput` | runtime (keys, mouse) |
| user32 | `SetCursorPos` | runtime (`Click`) |
| user32 | `SetForegroundWindow`, `GetForegroundWindow`, `BringWindowToTop`, `ShowWindow`, `IsIconic` | runtime (`Activate`); recorder uses `GetForegroundWindow` |
| user32 | `AttachThreadInput` | runtime (`Activate`) |
| kernel32 | `GetCurrentThreadId` | runtime (`Activate`) |
| user32 | `GetWindowThreadProcessId` | runtime, recorder |
| user32 | `EnumWindows` (with an `EnumWindowsProc` delegate), `IsWindowVisible` | runtime and recorder (`TopWindows`) |
| user32 | `SetProcessDPIAware` | runtime, recorder |
| user32 | `SendMessage` (two overloads: `StringBuilder` with `CharSet.Unicode`, and `IntPtr`) | runtime and recorder (combo boxes) |
| user32 | `SetWindowsHookEx`, `UnhookWindowsHookEx`, `CallNextHookEx` | recorder |
| kernel32 | `GetModuleHandle(null)` (`CharSet.Unicode`) | recorder (hook module) |
| user32 | `WindowFromPoint(POINT)` | recorder (`Aim` for clicks) |
| user32 | `GetGUIThreadInfo(0, ref GUITHREADINFO)` | recorder (`Aim` for keys) |
| user32 | `GetAncestor(hwnd, GA_ROOT=2)`, `GetClassName` | recorder |
| user32 | `GetSystemMetrics(0/1)` | recorder (screen size) |

Structures: `INPUT` (type + explicit union of `MOUSEINPUT`, `KEYBDINPUT`), `MSLLHOOKSTRUCT`
`{x, y, mouseData, flags, time, extra}`, `KBDLLHOOKSTRUCT` `{vk, scan, flags, time, extra}`,
`POINT`, `RECT`, `GUITHREADINFO` `{cbSize, flags, hwndActive, hwndFocus, hwndCapture,
hwndMenuOwner, hwndMoveSize, hwndCaret, rcCaret}`.

Constants: `WH_KEYBOARD_LL 13`, `WH_MOUSE_LL 14`, `WM_KEYDOWN 0x100`, `WM_KEYUP 0x101`,
`WM_SYSKEYDOWN 0x104`, `WM_SYSKEYUP 0x105`, `WM_LBUTTONDOWN 0x201`, `WM_LBUTTONUP 0x202`,
`WM_RBUTTONDOWN 0x204`, `WM_RBUTTONUP 0x205`, `KEYEVENTF_EXTENDEDKEY 0x1`,
`KEYEVENTF_KEYUP 0x2`, `KEYEVENTF_UNICODE 0x4`, `MOUSEEVENTF_LEFTDOWN 0x2`,
`MOUSEEVENTF_LEFTUP 0x4`, `SW_RESTORE 9`, `GA_ROOT 2`, `CB_GETCOUNT 0x146`,
`CB_GETCURSEL 0x147`, `CB_GETLBTEXT 0x148`, `CB_GETLBTEXTLEN 0x149`, VK_NONAME `0xFC`.

### .NET types

- UI Automation (`System.Windows.Automation`): `AutomationElement` (`FromHandle`,
  `FromPoint`, `FocusedElement`, `RootElement`, `FindAll`, `Current`, `Cached`,
  `GetCachedPropertyValue`, `TryGetCurrentPattern`, `SetFocus`, `NotSupported`),
  `AutomationElementCollection`, `TreeScope`, `TreeWalker.ControlViewWalker`, `Automation`
  (`ControlViewCondition`, `Compare`), `CacheRequest`, `Condition.TrueCondition`,
  `PropertyCondition`, `AndCondition`, `OrCondition`, `ControlType`, `ValuePattern`,
  `TogglePattern` / `ToggleState`, `SelectionItemPattern`, `ClientSettings`,
  `ClientSideProviderDescription`, `ElementNotAvailableException`.
- `System.Windows.Point`, `System.Windows.Rect` (WindowsBase).
- `System.Windows.Forms`: `Application.Run` / `ExitThread`, `Timer`, `Keys` (recorder);
  `Screen` (runtime screenshot).
- `System.Drawing`: `Bitmap`, `Graphics.CopyFromScreen`, `Point`, `Imaging.ImageFormat.Png`.
- `System.Runtime.InteropServices`: `DllImport`, `StructLayout`, `FieldOffset`, `Marshal`
  (`SizeOf`, `PtrToStructure`), `COMException`; `System.Runtime.CompilerServices.MethodImpl`.
- Others: `System.Collections.Concurrent.ConcurrentQueue`, `System.Diagnostics.Stopwatch`,
  `Process`, `System.Threading.Thread` (STA), `System.Text.StringBuilder`, `UTF8Encoding(false/true)`,
  `System.Net.WebClient` (worker), `System.Exception.Data` (outcome plumbing).

### PowerShell incantations that matter (5.1)

- `Add-Type -AssemblyName UIAutomationClient` (and `UIAutomationTypes`, `System.Windows.Forms`,
  `System.Drawing`) before using those types.
- `Add-Type -ReferencedAssemblies UIAutomationClient, UIAutomationTypes -TypeDefinition @'...'@`
  guarded by `-as [type]`.
- UTF-8 with BOM for generated scripts: `[IO.File]::WriteAllText($p, $text, (New-Object System.Text.UTF8Encoding($true)))`.
- `ConvertTo-Json -Depth N` always; `ConvertFrom-Json` gives `PSCustomObject` (use
  `.PSObject.Properties[...]` to test for a member).
- Single-array constructor argument: `New-Object T -ArgumentList (, $array)`.
- Keep arrays on return: `return , $list`.
