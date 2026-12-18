---
name: legacy-ui-powershell
description: Write or debug Windows PowerShell 5.1 that drives a legacy desktop application through UI Automation (guest/LegacyUI.psm1, guest/worker.ps1, generated run.ps1). Use when a replay script fails on a control, when adding support for a new kind of control or dialog, or when the recorder mislabels an action.
---

# When a replay fails: driving a legacy Windows application from PowerShell 5.1

The target machine has only what ships with Windows: Windows PowerShell 5.1 and .NET
Framework 4.8. The rules in `AGENTS.md` apply; this file is what they do not say.

## Start from the symptom

| What you see | Usual cause | Do |
| --- | --- | --- |
| `Control not found`, or every control is a `Pane` with a number as id | Trap 1 below, or the screen changed since teaching | Run the `inspect` line below and compare ids with `skill.json`; teach again if the screen changed |
| A dialog is on screen and the script does not see it | Trap 2 below | `Get-UiDialogs`, never a search under the desktop root |
| A field reads back different from what was typed | Something took the focus, or the field has an input mask | Close what took the focus (notifications off); read the script log of the record on the page |
| A cross-check fails right after its source field was typed | The program computes on **leaving** the field | The leave must be replayed as a `key` step before the `expect` (`understand._leaving_key`) |
| An amount shows as `1 481,40` where `1.481,40` was expected | Windows 11 `de-AT` groups thousands with a no-break space | Handled in the analysis; a program that formats by the machine's culture differs per machine, so teach on the machine that runs |
| Umlauts garbled in a generated script | A `.ps1` written without BOM is read as ANSI | Generated scripts go through `put_file` with `bom: true`; hand-written files stay ASCII |
| Typed text lands in another window; everything fails at once | Focus stolen; or the screen is locked, an RDP session was disconnected, or the process has no interactive desktop (a service, SSH, a scheduled task not set to run only when the user is logged on) | Unlock, sign in, start the worker from the desktop (`C:\apprentice\start-worker.cmd`), never from a service or SSH |

```bash
uv run apprentice guest exec "& C:\apprentice\guest\dist\ApprenticeRecorder.exe inspect --process FibuEingang"   # what UI Automation sees
uv run apprentice guest exec "<powershell>"    # try anything on the real desktop, inside the worker
make guest-update                              # after editing files under guest/ (make build first for C#)
```

These commands are for a developer working on `guest/`. If you are acting as the observer,
researcher or connector, do not run them: `guest exec` acts on the desktop outside the queue
and `make guest-update` restarts the worker. Report the failed replay with its record id.

## Two traps that cost hours (found on the real guest, fixed in `LegacyUI.psm1`)

**1. From PowerShell, every control is a nameless `Pane` whose AutomationId is a number.**
The UI Automation client loads the providers that understand Win32 and WinForms controls
lazily and walks the call stack while doing so. PowerShell script blocks are dynamic methods
without a declaring type: the walk fails, the exception is swallowed, the providers never
load. The same code in C# works, so it looks like a bitness or permission problem. It is
neither. Trigger the load once from compiled code, before the first `AutomationElement` call
in the process (importing `LegacyUI.psm1` does):

```csharp
[MethodImpl(MethodImplOptions.NoInlining)]     // without NoInlining it still fails
public static void LoadUiaProviders() {
    System.Windows.Automation.ClientSettings.RegisterClientSideProviders(
        new System.Windows.Automation.ClientSideProviderDescription[0]);
}
```

**2. A dialog is on screen but cannot be found under the desktop root.** UI Automation
parents an *owned* window (every modal dialog and message box) under its owner.
`RootElement.FindAll(Children, ProcessId = pid)` returns only the main window. Enumerate with
Win32 instead: `EnumWindows` + `GetWindowThreadProcessId` + `IsWindowVisible`, then
`AutomationElement.FromHandle` (`ApprenticeNative.TopWindows`, `Get-UiDialogs`). An opened
drop-down list is such a window too (class `ComboLBox`), with the `ListItem`s inside.

Smaller ones from the same night:

- Dialog text comes with `\r\n`; normalise to `\n` before comparing with stored patterns.
- `SetForegroundWindow` is refused unless the caller recently produced input. Use
  `ApprenticeNative.Activate`.
- Never pass coordinates between processes (`powershell.exe` is not DPI-aware until
  `LegacyUI.psm1` makes it so). Replay uses none except inside `Invoke-UiMenu`.
- A .NET Framework program built AnyCPU for a version before 4.8.1 runs as emulated x64 on
  ARM Windows; UI Automation
  across that boundary works.

## PowerShell 5.1, beyond the list in `AGENTS.md`

- No `&&`/`||` chains. `ConvertTo-Json` stops at depth 2: always pass `-Depth`.
  `ConvertFrom-Json` returns `PSCustomObject`, not hashtables.
- `Invoke-RestMethod` guesses encodings and looks for a proxy (seconds per call). Use
  `System.Net.WebClient` with `.Encoding = UTF8` and `.Proxy = $null`.
- `New-Object T($array)` spreads the array into separate arguments. For a constructor that
  takes one array: `New-Object T -ArgumentList (, $array)`.
- `Add-Type` cannot redefine a type in the same process: guard with
  `if (-not ('TypeName' -as [type]))` and restart the worker after changing the C#.
  A re-import keeps the class already loaded.
- `Get-Content` attaches `PSPath` note properties. `ConvertTo-Json` then emits an object,
  not the text. Read a record or a result with `[IO.File]::ReadAllText`.
- `exit` inside the in-process script block `guest exec` runs ends the worker. `run_script`
  calls the file with `&`, and that `exit` ends only the script.
- `Expand-Archive` on 5.1 only accepts a `.zip` file name, and it cannot replace an exe that
  is still running. `Invoke-WorkerUpdate` kills FIBU-EINGANG and the recorder before it
  unpacks `bundle.zip`.
- `ConvertFrom-Json` makes `args: {}` an empty object. A flag that was not sent is `$null`;
  treat `$null` as false.
- Call `[ApprenticeNative]::LoadUiaProviders()` before any UI Automation use. Importing
  `LegacyUI.psm1` does. Skip it and every control is a nameless `Pane`.

## Finding controls

- WinForms: `AutomationId` is the control's `Name` property, and a text box takes its UI
  Automation `Name` from the label before it in tab order. VB6 and Delphi programs often have
  no ids; fall back to control type plus name plus occurrence index.
- Message boxes are class `#32770`, top-level windows of the same process. Their buttons have
  `AutomationId` `1` OK, `2` Cancel, `6` Yes, `7` No. Captions follow the Windows display
  language. A taught dialog is pressed by id first, then by caption. The guard for a question
  nobody taught and the clean-up before a run decline by caption only, from a fixed list
  (No, Nein, Cancel, Abbrechen, Abbruch, Non, Annuler): on another display language the
  question stays open and the queue pauses. An answer a person taught is stored as the
  caption they pressed.
- A closed combo box has no `ListItem` descendants. Ask the control with `CB_GETCOUNT` /
  `CB_GETLBTEXT` (`ApprenticeNative.ComboItems`) and read the selection with `CB_GETCURSEL`
  (`ComboSelected`).

## Acting like a person, not like an API

| Do | Not | Why |
| --- | --- | --- |
| `SetFocus()` then real keystrokes (`SendInput`, `KEYEVENTF_UNICODE`) | `ValuePattern.SetValue` | SetValue skips key handlers, input masks and often the Leave/validate events |
| Home, Shift+End, then type | Ctrl+A | Old controls do not know Ctrl+A |
| Focus the combo, Home, Down x n | `SelectionItemPattern.Select` | Programmatic selection does not raise the change notification the program listens to |
| Focus the button, Space | `InvokePattern.Invoke` | Invoke blocks until a modal dialog the button opened is closed |
| Read the control back after every write | Trust the write | Lost focus and input masks show up here, before anything is saved |

## When the recorder mislabels an action (`guest/recorder/Program.cs`)

`AGENTS.md` has the rule about `Aim` and `Flush`. Two more things decide a label:

- A text change counts as the person's only if keys went into that field (`typed`). Focus
  alone is not enough: a program that clears its form after saving empties the field the
  cursor was left in.
- Events are sorted by time stamp before the trace is written, because a routine snapshot
  can log the program's reaction before the input that caused it has been handled.

Every change there is tested with all five scripted people: `make selftest`.

## Adding support for a new kind of control

1. Recorder: give it a value in `Snapshotter.Describe` (`guest/recorder/Snapshot.cs`) so
   changes are noticed.
2. `understand.VALUE_STEP`: map the control type to a step kind.
3. `LegacyUI.psm1`: a `Set-Ui...` function that calls `Assert-UiNoSurprise` first, focuses,
   acts with keys and reads back.
4. `compiler.py`: emit the call. Add a test in `tests/test_understand.py`.
