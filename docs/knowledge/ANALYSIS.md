# Analysis knowledge (owner B)

What the first prototype's host-side analysis did, written down so it can be rebuilt from
scratch: `understand.py`, `transforms.py`, `compiler.py`, `llm.py`, `research.py`.
This is prose about behaviour, not code. `docs/ARCHITECTURE.md` already has the trace format,
the overview table of "Understanding", the outcome table of a run, and the review-queue
retry body; this file goes one level deeper and does not repeat those.

Guiding idea for every part: **deterministic, provable, no guessing.** A binding is accepted
only if it reproduces what the person typed; a value that does not fit goes to a person
(`Unclear`); a rule quotes the application. The model only adds words.

---

## 1. Pipeline at a glance

```
trace.json (+ optional example record)
  -> all_controls        every control of the initial snapshot, keyed, with its window
  -> derive_steps        event stream -> ordered steps, list of app-made changes, last user event
  -> bind_inputs         example fields <-> value steps, proven by candidate_chains
  -> complete_map        widen a one-pair drop-down lookup when the pattern is evident
  -> unbound value steps become fixed values (with example) or inferred fields (without)
  -> untouched check box binding (by elimination)
  -> cross-checks        app-filled fields that match an unused example field -> expect steps
  -> find_success        the app's own confirmation line -> regex with a reference capture
  -> notes, ignored_inputs
  -> llm.enrich          (teaching only, optional) words, names, proposed lookups
  -> compile_script      skill.json -> run.ps1
```

`analyze(trace, example, name, title)` is the whole deterministic part; it returns the
contract dict. The service then calls `llm.enrich`, keeps `rules` and `words` from an older
contract of the same name (see section 10), writes `trace.json`, `example.json`,
`skill.json`, and `run.ps1` (UTF-8 with BOM).

---

## 2. Controls and labels

- **all_controls**: walks `trace.initial.windows[].controls[]`, copies each control and
  attaches `window = {key, title, class_name, main}`. Keyed by the control's `key`.
- **clean_label**: removes `&` (mnemonic), cuts at a tab (menu accelerators), collapses
  whitespace, strips a trailing colon. `"&LiefNr:"` -> `LiefNr`, `"Neu   F2"` -> `Neu F2`.
- **label_for** (the caption a person reads next to a control):
  1. Buttons, check boxes, radio buttons and menu items: their own cleaned name.
  2. Any other control: its own name if it has one and the name is not just its value.
  3. Otherwise the nearest `Text` control in the same window, by rectangle geometry:
     - *same row* (vertical centres within 0.75 of the taller height, caption left of the
       control): distance = gap to the left. A caption is skipped if another input control
       sits between it and this control on the row (the caption belongs to the first field
       after it).
     - *above* (caption ends at most 2 px above, horizontally overlaps, gap < 40 px):
       distance = 200 + vertical gap (so same-row always wins).
     - nearest wins.
- **target_of(selector)**: what a replay needs to find the control again:
  `{key, automation_id, name, control_type, index}`. Index comes from a `#n` suffix on the
  key; when there is no AutomationId and the key ends in `/Type[n]`, the control is found by
  type and position only (name is blanked, index = n).
- Main vs. dialog: a selector whose `window.main` is true (or that has no window) is the
  main window. Transient windows (`window.transient`, class `ComboLBox` = an open drop-down
  list, `#32768` = a popup menu) are ignored for clicks, except menu items.

---

## 3. derive_steps: event stream to steps

Walks `trace.events` once. Step kinds produced: `type`, `select`, `check`, `press`, `key`,
`menu`, `dialog` (`expect` is added later). Each step carries a temporary `event` index used
for ordering, removed before saving.

| Event | What happens |
| --- | --- |
| `window_opened` | remember the dialog (title, text, buttons) by key; push on an open-dialog stack |
| `window_closed` | pop from the stack |
| `change`, `by: user`, main window, control type in Edit/Document/Spinner (-> `type`), ComboBox (-> `select`), CheckBox/RadioButton (-> `check`) | one step per control; a later change of the same control **overwrites the value** of the first step (typos corrected later count once, at the first position). Label via `label_for`. Updates "last user event". |
| `change`, `by: app` | not a step; collected into `app_changes` (used for cross-checks and success) |
| `click` on a MenuItem | appended to a pending menu path |
| `click` on a Button, or on something whose parent chain contains a Button (picture or caption inside a button) | main window: `press` step; dialog window: `dialog` step with `press = {automation_id, name}` |
| `click` on anything else | ignored: clicking into a field only moves focus; the value change carries the meaning |
| `key` TAB | ignored (the next `type` focuses its own control) |
| `key` while a dialog is open (target in a non-main window, or no target and a dialog on the stack) | `dialog` step; ENTER/SPACE on a button -> `press` that button, else `key = <key>` |
| `key` SPACE on a check box / radio | ignored (the change event carries it) |
| `key` ENTER/SPACE on a main-window button | `press` step |
| any other key | `key` step with `key`, `mods`, label `"CTRL+S"` style |

Menu clicks accumulate until the next non-menu step, then flush as one
`{"do": "menu", "path": [...], "label": "Datei > Speichern"}`. A path element that had an
accelerator (a tab in its name) gets a trailing `*` so the replay can match it loosely.

A `dialog` step carries `title` and `text` of the dialog as recorded at `window_opened`.

Returns `(steps, app_changes, last_user_event)`.

---

## 4. The transform vocabulary (`transforms.py`)

`apply_chain(value, chain)` applies the ops left to right. The value comes first and the
chain second. The result is always a string (a non-string result goes through `canon`).
An empty chain returns a string unchanged and any other value through `canon`. A chain of
only `text` does the same. The vocabulary is **closed**: no op may guess.

**canon(value)**: canonical text of a scalar so that `20`, `20.0` and `"20"` are the same
key. `None` gives `""`. Booleans are checked before numbers, because a boolean is a kind of
integer: `True` gives `"true"` and `False` gives `"false"`. An integer is its decimal text.
A float is a plain decimal with no exponent and no trailing zeros (`20.0` gives `"20"`,
`1234.50` gives `"1234.5"`, `100.0` gives `"100"`, `0.0000001` gives `"0.0000001"`,
`-0.0` gives `"0"`). A string is stripped of every Unicode whitespace character, including
the no-break space U+00A0 and the narrow no-break space U+202F. Anything else raises
`Unclear`. The value is not stringified.

| Op | Parameters | Does | Raises `Unclear` when |
| --- | --- | --- | --- |
| `text` | - | a string left untouched, spaces included; any other value left unchanged | never |
| `trim` | - | a non-string goes through `canon`, then Unicode whitespace is stripped | never |
| `upper` / `lower` | - | a non-string goes through `canon`, then the case changes | never |
| `strip_spaces` | - | a non-string goes through `canon`, then every Unicode whitespace character is deleted | never |
| `group` | `size` (default 4) | a non-string goes through `canon`; whitespace is removed; a space is inserted every `size` characters from the left. The last group may be shorter. `size` below 1 is a `ValueError` | never |
| `date` | `in`, `out` (human labels) | `canon` the value, parse `in`, write `out` zero-padded | `in` or `out` is missing or blank; the text does not match; the date is impossible; leftover text remains; the output asks for a time the input format does not have. Message: "date '03/12/2026' is not in the taught format YYYY-MM-DD" |
| `decimal` | `decimal_sep` (default `,`), `thousands_sep` (default empty), `places` (default 2). A missing key keeps its default | format a number. Group the integer part in threes from the right. `places` 0 writes no decimal mark. Minus zero has no sign | a boolean ("expected a number, got True"); another non-number ("expected a number, got a list", or "expected a number, got None"); text that is not a plain machine number ("amount '1.234,50' is not a plain number like 1234.50"); more significant decimal places than `places` ("amount 12.345 has more than 2 decimal places"). Text is single-quoted. A number is bare. Never rounds |
| `bool` | - | `canon`, then lower case, to `"on"` or `"off"` | the value is not on (true, 1, yes, y, ja, j, on) or off (false, 0, no, n, nein, off, empty). A string is single-quoted as given ("'maybe' is not a yes/no value"). A number is bare ("2 is not a yes/no value") |
| `map` | `map` {code: screen text}. Optional `inferred`, `proposed_by_model` and `taught_by_person` are ignored for the lookup | `canon(value)` against `canon(key)` exactly, then one case-insensitive match. Return the screen text | the code is missing, or several keys differ only by case. Message: "'NET14' has no known equivalent on the screen (known: NET30, NET60)". Codes are sorted. An empty table says "(known: none)". A number is shown with no quotes |

An unknown op name is a programming error: `ValueError` with the message "unknown transform op 'foo'".
An unknown date label is a `ValueError` too. A missing or blank date label is `Unclear`.
The strftime spellings of the same labels (`%Y-%m-%d`, `%d.%m.%Y`, ... as in
`docs/ARCHITECTURE.md`) are accepted as exact synonyms.

`text` does not trim a string. `trim`, `upper`, `lower`, `strip_spaces` and `group` send a non-string through `canon` first, so `4711.0` through `trim` gives `"4711"`.

Whitespace means every Unicode space. `strip_spaces` then `upper` on "at61 1904" plus U+00A0 plus "300" gives "AT611904300".
`group` on "AT611904300234573201" gives "AT61 1904 3002 3457 3201".

`in` and `out` are these labels, in either direction: YYYY-MM-DD, YYYY-MM-DDTHH:MM:SS, DD.MM.YYYY, DD.MM.YY, YYYYMMDD, DD/MM/YYYY, MM/DD/YYYY, DDMMYYYY, DDMMYY.
A separated format accepts a missing leading zero, so "2026-1-5" read as YYYY-MM-DD and written as DD.MM.YYYY is "05.01.2026". Hour, minute and second may be one or two digits.
A format with no separators needs the exact digit width. YYYYMMDD and DDMMYYYY are 8 digits. DDMMYY is 6 digits.
The number 20261203 read as YYYYMMDD and written as DD.MM.YY is "03.12.26".
Output is always zero-padded. A two-digit year on output is the year modulo 100, zero-padded.
A two-digit year on input (DD.MM.YY and DDMMYY) is the year 2000-2099.
If the output has a time and the input format does not, raise `Unclear`. The time is written only when the input format has a time. If the input has a time and the output does not, the time is dropped.
An impossible date such as "2026-02-30", or leftover text such as "2026-12-03T10:00:00Z" read as YYYY-MM-DDTHH:MM:SS, is `Unclear`.

Decimal text is trimmed, then read as a plain machine number: an optional leading + or -, digits, and at most one dot, which may sit at either end.
"+5", ".5", "5." and " 12 " become "5,00", "0,50", "5,00" and "12,00" with the defaults.
Exponents and grouped text ("1e3", "1.234,50", "1,234.50", "12,50") are refused.
A float is read from its shortest text, so 86.4 becomes "86,40", and 0.1+0.2 is refused.
Decimal places are counted after trailing zeros are stripped. Extra zeros stay in range: "2750.000" becomes "2750,00", and "12.0" with `places` 0 becomes "12".
The sign is written in front. The absolute integer part is grouped from the right with `thousands_sep`. An empty thousands separator leaves the digits together.
`places` 0 writes no decimal separator. Minus zero with the default separators is "0,00".
1481.40 with U+00A0 as the thousands separator is "1" + U+00A0 + "481,40". "12500" in that style is "12" + U+00A0 + "500,00".
-1234.5 with a comma decimal mark and a dot thousands mark is "-1.234,50". 1481.40 in that style is "1.481,40".
1234567 with a dot decimal mark and an apostrophe thousands mark is "1'234'567.00".

" Yes " is on. 1.0 is on. None is off. True is on and False is off. "false" is off.

20, 20.0 and "20" find the same map key, whether that key is written as 20 or as "20".
A case-insensitive match is used only when no exact canon key matched. Several keys that differ only by case raise `Unclear`.

**describe_chain** is the one-line description shown in the UI, the script header and comments.
Text ops are skipped. The remaining parts are joined with ", ".
An empty chain, or only text ops, is "as is".
A date is "date YYYY-MM-DD -> DD.MM.YYYY". A missing side is "?" and describing it does not raise.
A bool is "yes/no -> check box".
One map entry is "lookup (1 value)". Any other count, including 0, is "lookup (N values)".
A group is "groups of 4", using its size. The default size is 4.
A decimal is "number -> SAMPLE style". SAMPLE is that op applied to 1234.5, and to the integer 1234 when `places` is 0, so a places-0 description does not raise.
With places 3, a U+00A0 thousands separator and a comma decimal mark, the line is "number -> 1" + U+00A0 + "234,500 style".
With a comma decimal mark and a dot thousands mark the line is "number -> 1.234,50 style".
Any other op is its name with underscores written as spaces, such as "strip spaces".

---

## 5. Binding: candidate_chains and bind_inputs

**candidate_chains(value, shown, do)** tries every chain from the vocabulary on the example
value and keeps those whose output equals the typed text **exactly**, each with a score
(higher = plainer, preferred):

| Chain | Score | Tried when |
| --- | --- | --- |
| `bool` | 90 | `do == check` and the value looks boolean (bool, or true/false/yes/no/0/1/ja/nein). Nothing else is tried for check boxes. |
| `text` | 100 | always (other kinds) |
| `trim` | 94 | value is a string |
| `upper`, `lower` | 92 | string |
| `strip_spaces`, `strip_spaces + upper` | 90 | string |
| `group size 4` | 88 | string |
| `date in -> out` (all pairs, in != out) | 88 if `in` is ISO `%Y-%m-%d`, else 84 | string |
| `decimal` for every (decimal mark, thousands mark) style x places in (2, 0, 3) | 86, minus 2 if a thousands mark, minus 3 if places != 2 | value is numeric (number, or text matching `-?\d+(\.\d+)?`) |

Decimal styles tried (decimal, thousands): `, .` / `, none` / `. ,` / `. none` / `, NBSP` /
`, narrow NBSP` / `, space` / `. NBSP` / `. space` / `. '` (Swiss). The non-breaking spaces
matter: some systems group with them.

**bind_inputs(steps, example, controls)**:

1. For every value step (`type`, `select`, `check`) and every scalar example field (dicts,
   lists and nulls are skipped), collect each proven chain as a proposal with score =
   chain score + `8 x similarity(field name, step label)`. Similarity is a difflib ratio on
   lowercase alphanumerics.
2. **Drop-down code -> label proposal.** For a `select` step whose shown text is one of the
   control's options and differs from the incoming value: evidence = 30 if the value and
   the option share a number token (also counting value x 100, so `0.2` matches
   `20 %`), plus `20 x name similarity`. If evidence >= 12, propose
   `map {canon(value): shown}` with score 40 + evidence. Source `demonstrated`.
3. **Greedy assignment**: sort proposals by score, descending; take one if neither the step
   nor the field is already bound.
4. **By elimination (drop-down)**: if exactly one `select` step is still unbound and exactly
   one scalar, non-boolean example field is still unused, bind them with a one-pair `map`,
   score 35, `source: by elimination`. A note asks a person to confirm the lookup.

**complete_map(chain, options)** widens a one-pair lookup to all options when the rule is
evident: the demonstrated code is numeric and equals the first number in its label (scale 1)
or that number / 100 (scale 100); every option has a first number and they are all
distinct. Then each option's code is its first number / scale. The non-demonstrated codes
are listed under `inferred`. Otherwise the chain is left as one pair. Example: `20 -> "20 %
Normalsatz"` gives `13 -> "13 % ermaessigt"`, `10`, `0`. `NET30 -> "30 Tage netto"` stays
one pair: the code `NET30` is not a number (and two options, "14 Tage netto" and "14 Tage 2 %
Skonto", share their first number).

### Bindings reached without proof (exactly two kinds; do not add a third)

- `source: by elimination`: the last free drop-down (above), and the **untouched check box**:
  after binding, if the example has exactly one boolean field not yet used, and there are
  main-window check boxes the person never touched, pick those whose current state equals
  the boolean; bind if there is exactly one boolean and one fitting box, and either only one
  untouched box exists or the name similarity is > 0.3. A `check` step is inserted after the
  last value step, the input is `required: false`, chain `bool`, with a note to confirm.
- `source: inferred from the screen`: every field of a task taught **without** an example
  record. `shape_of(shown, do)` guesses from what was typed: check -> boolean/`bool`;
  select -> enum/`text`; `DD.MM.YYYY` -> date with ISO input; `1.234,50` or `1234,5` ->
  number/`decimal ,` (thousands `.` if present, places = digits after the comma); anything
  else -> string/`text`. Field name = slug of the label (lowercase, non-alphanumerics to
  `_`, `field` if empty); duplicates get `_2`, `_3`.

With an example record, a value step that no example field reproduces becomes a **fixed
value** (`const: true` on the step, no input), with a note "kept as a fixed value".

Field type (`_type_of`): `boolean` if a bool op or bool value; `date` if a date op;
`number` if a decimal op or numeric value; `enum` if a map op; else `string`.

---

## 6. Cross-checks (computed fields)

After binding, look at `by: app` changes **before** the last user event, in the main window,
on Edit or ComboBox controls, with a non-empty value; keep the latest value per control. For
each such control, in event order, find the unused example field whose best proven chain
(type rules) reproduces the app's value. If found:

- an `expect` step `{do: expect, target, input, value, label}` is inserted right after the
  last step whose event came before that change;
- **leave-the-field key**: many programs compute when the person leaves the previous field.
  Look back from the change: a TAB or ENTER (no modifiers, main window) the person pressed,
  or a click (replayed as TAB). If that key is not already a step, insert
  `{do: key, key, mods, label, why: "leave the field"}` before the expect. A user change
  or any other key in between means no trigger.
- the input is added with `role: check`, `required: false`, source `demonstrated`.
- if its label collides with an existing input's label, append " (filled in by the app)" so
  the person at the review queue can tell them apart.

Fields of the example used nowhere end up in `ignored_inputs` and a note "Not used on this
screen, accepted and ignored: ...".

---

## 7. Success detection

**find_success(app_changes, last_user_event)**: among app changes **after** the person's last
action in the main window, prefer a `StatusBar`, then a `Text` control, with non-empty text;
take the last one. Result: `{target, example, regex}`.

**success_regex(text)**: escape the text; replace each number-like run (`\d[\d\-./]*\d` or a
single digit) with `([\d\-./]+)` for the first (the **reference**, captured) and
`[\d\-./]+` for later ones; anchor with `^...$`. `"Beleg 2026-000017 gebucht."` ->
`^Beleg ([\d\-./]+) gebucht\.$`.

No success found -> `success: null` and a note: a run counts as done when no dialog objects.
No `press`/`key`/`menu`/`dialog` step at all -> note "the task may be incomplete".

---

## 8. Runtime side of the contract (`prepare`, `json_schema`)

**completes_something(spec)**: true if any step is press/menu/dialog, or a key step without
`why`. If false, `prepare` returns a single problem of kind `incomplete` ("taught without
pressing a button ... running it would save nothing") and nothing runs.

**prepare(spec, record) -> (values, problems)**, before the app is touched. Problem shape
`{field, kind, message, [value], [options]}`:

| kind | When |
| --- | --- |
| `incomplete` | the taught task saves nothing |
| `unknown_field` | record key not among inputs or `ignored_inputs` (it would be silently dropped) |
| `missing` | required, non-check field is absent, null or blank string (CSV empty cell = not sent) |
| `unmapped` | a `map` chain raised `Unclear` on a non-check field; carries `value` and `options` (the control's options, or the map's values) so the review page can offer a choice |
| `format` | any other `Unclear` (date, decimal, bool) |
| `option` | the converted text is not among the control's options |

Values are screen-ready strings; booleans become Python `True`/`False` (from on/off). Check
fields that are absent are simply skipped. Messages are full sentences naming the field and
its screen label.

**json_schema(spec)**: JSON Schema of one record for OpenAPI and MCP. Types: string, number,
boolean, date -> string + `format: date`, enum -> string. Description = field description or
"Screen field 'X'."; check fields add "Not typed: compared with what the app computes; a
mismatch stops the record." A `map` gives `enum` of its codes (as numbers if all codes are
numeric and the type is not enum); an enum without a map gives the options. `example` from
the contract. `required` = required, non-check fields. Ignored inputs appear as properties
"Accepted and ignored". `additionalProperties: false`.

---

## 9. The compiler: contract -> run.ps1

Deterministic; the same contract always gives the same script except the `# Compiled`
timestamp line (the service strips that line when comparing what the guest already has).
Lines joined with CRLF; written with a UTF-8 BOM. Windows PowerShell 5.1 only.

**Header comment block** (every line a single comment line; titles/descriptions have
whitespace collapsed so a newline cannot escape the comment): name and title; a fixed
paragraph (written from one demonstration, no model at run time, same record same
keystrokes, values arrive already converted); description; application window title and
process; taught and compiled timestamps; a table "Incoming field / Screen field /
Conversion" (cross-check fields marked "(cross-check, not typed)"); the line
"Ends as: ok | rejected | needs_review | error".

**Body structure**:

```
param([Parameter(Mandatory)][string]$RecordPath, [string]$ResultPath = '')
Import-Module (Join-Path $PSScriptRoot '..\..\guest\LegacyUI.psm1')
$record = Get-Content -Raw -Encoding UTF8 $RecordPath | ConvertFrom-Json ; $v = $record.values
Set-UiAnswers $record.answers
Invoke-UiRun -ResultPath $ResultPath -Body { ...steps... }
```

Inside the body: `Connect-LegacyApp -ProcessName ... [-ExePath ...]`, `Clear-UiDialogs`, and
if a success signal exists, `$before = Get-UiValue (Find-UiControl ...)` on the success
control (the **status line before**: success is only accepted if the line changed from that
value, so an old "Beleg ... gebucht." left over from the previous record does not count).

**Selector**: `-Id '<AutomationId>'` if present, else `-Name '<name>'`; `-Type <ControlType>`
(written unquoted, so it must match `^[A-Za-z]+$` or compilation fails: a trace is input,
not code); `-Index n` when > 1. All strings are PowerShell single-quoted with `'` doubled.

**One commented line per step** (comment: number, label, `<- field (conversion)`):

| Step | Emitted call |
| --- | --- |
| type/select/check bound to a field | `Set-UiText` / `Select-UiOption` / `Set-UiCheck $app <sel> -Value $v.<field> -Label '<label>'`; optional fields wrapped in `if ($null -ne $v.<field>) { ... }` |
| type/select/check fixed value | same call with the literal value (`$true`/`$false` for check) |
| expect | `if ($null -ne $v.<f>) { Assert-UiValue $app <sel> -Expected $v.<f> -Label .. -Field .. }` |
| press | `Invoke-UiButton $app <sel> -Label ..` |
| key | `Send-UiKey $app '<KEY>' [-Mods 'CTRL', ..]`; comment explains a "leave the field" key |
| menu | `Invoke-UiMenu $app 'Datei', 'Speichern*'` |
| dialog | `Confirm-UiDialog $app -Title '..' -TextLike '<pattern>'` plus `-ButtonId`/`-ButtonName`, or `-Key 'ENTER'` |

`ps_like(text)` makes the dialog `-like` pattern: escape `[ ] * ? backtick`, turn every
number-like run into `*`, collapse repeated `*`. The same function makes the `match` of an
"always" answer at the review queue, so a question with a different amount still matches.

**Ending**: with success: `Wait-UiSuccess $app <sel> -Pattern '<regex>' -Before $before`;
without: `Wait-UiQuiet $app`. Read-back after each write, unknown-dialog handling, the result
JSON and the status decision live in `guest/LegacyUI.psm1` (owner A), see ARCHITECTURE.md
"Running one record".

Unknown step kind -> `ValueError` (the service calls `compile_script` before saving, so a bad
contract is never written).

Points the description above leaves open, as built:

- `compile_script(spec, compiled_at=None)` returns the text (CRLF, ending with CRLF);
  `write_script(spec, path, compiled_at=None)` writes it with the UTF-8 BOM. The header line
  is `# Compiled: <UTC ISO time>`; the service drops lines starting with `# Compiled`.
- The prologue also sets `$ErrorActionPreference = 'Stop'` (GUEST.md, generated script prologue).
- Quoting: PowerShell treats the typographic single quotes U+2018 to U+201B as quote
  characters too, so they are doubled like `'`. A text with a line break is written as
  `('first' + "`n" + 'second')`, never with a raw newline inside a string (CR is dropped).
- A field whose name is not a plain identifier is read as `$v.'cost-center'`.
- A fixed check value must be on/off/true/false (or a boolean); anything else is `ValueError`.
  A step bound to a field the contract does not list, a step without its control, a dialog
  step without a button or key, and a contract without `app.process` are `ValueError` too.
- `ps_like`: a number is a run of digits with `.`, `,`, `'`, `/`, `-`, no-break space or
  narrow no-break space between digit groups (`2026-000001`, `12.500,00`, `1 481,40`);
  a plain space ends it (`12 13 Tage` gives `* * Tage`). Wildcards that follow each other
  are collapsed; an escaped `` `* `` is literal text and is not.
- The conversion column and step comments use `transforms.describe_chain`; a check field's
  row says `(cross-check, not typed)` after it. Ignored fields are listed in the header.

---

## 10. The LLM step (`llm.py`, teaching only)

Called once after `analyze`, only while teaching. Never at run time.

**Enabled** when `APPRENTICE_LLM` is not `off` and `XAI_API_KEY` is set. Disabled ->
`understanding = {engine: "offline matcher", summary: ["No model key configured: ..."]}`.

**Context sent** (one JSON user message): application window title; `names_from_screen`
(true when there was no example record); the example record; screen controls of types
Edit/ComboBox/CheckBox/RadioButton/Button/StatusBar/List with id, type, caption, options;
the draft fields (name, screen caption, control id, role "typed by the person" or "filled in
by the application itself", type, example incoming, shown on screen, options and the
demonstrated lookup); steps as `{do, what}`; dialogs seen (text, buttons); the confirmation
text.

**System prompt intent**: you help turn an old screen-only application into a documented
service; captions are cryptic, possibly German; the mapping is already verified; work out
what the data means; reply with one JSON object only. Rules in the prompt: `rename_to` only
when `names_from_screen`; `lookup` only for fields with options, keys follow the pattern of
the demonstrated code, values copied exactly from options, leave out what you cannot tell,
never change a demonstrated pair; do not invent or drop fields.

**Requested reply shape**:

```json
{"title": "...", "description": "...",
 "fields": [{"name": "<draft>", "rename_to": "snake_case|null", "description": "...",
             "lookup": {"<code>": "<exact option>"}}],
 "summary": ["3 to 6 bullets"]}
```

Parsing: take the first `{...}` span of the reply (greedy, dot-all) and `json.loads` it.

**Transport**: OpenAI-compatible client against `XAI_BASE_URL` with model `XAI_MODEL`,
`max_retries=0`, timeout `XAI_TIMEOUT` (default 45 s) with connect timeout min(5, that).
Chat Completions first; on any error other than a connection error, try the Responses API
once (some deployments only offer it), and if that fails too raise the first error. A
connection error is raised at once (the other endpoint would only double the wait). Run in a
thread so the service loop does not block.

**apply_reading(spec, reading, names_from_screen)** may change only:

- each known field's `description` (trimmed, max 400 chars); unknown names are ignored;
- for fields with `options`: add lookup entries whose value is exactly an offered option
  and whose canonical code is not already in the map. A `text`-only select field is first
  turned into an identity map of its options. Added codes go into `proposed_by_model`, and
  a note says how many were proposed. **Never overrides a demonstrated pair.**
  Built as "proposals wait for a person" (AGENTS.md, PLAN.md point 5):
  `proposed_by_model` is a table `{code: exact option}` on the map op, **outside** `map`, so
  `prepare` never uses it; a record with such a code goes to the review queue, where a person
  confirms it (the service then adds it to `map` and lists it under `taught_by_person`);
- `rename_to` only when `names_from_screen`, matching `^[a-z][a-z0-9_]{1,40}$` and not
  already taken; the step's `input` is renamed with it;
- task `title` (max 80) and `description` (max 400);
- `understanding.summary` (max 6 bullets); `understanding.engine` = model name.

Points the description above leaves open, as built:

- `enrich(spec, trace, example, settings, ask=None)` returns the new contract and never
  raises; `enrich_async` runs it in a thread (`asyncio.to_thread`). `ask(context, settings)`
  returns `(reply text, model name)`; the default is `ask_model`, tests pass a stand-in.
- Switched off: `APPRENTICE_LLM=off` says so in the summary bullet; no key says "No model key
  configured". Bullets the analysis already wrote are kept and the sentence is added.
- A code from the model is canonical before it is compared: JSON keys are always text, so a
  number-like key (`"20.0"`) is read as the number (`20`). A code that differs from a
  demonstrated or already proposed one only in case is the same code and is not added.
- Title, descriptions and bullets have whitespace collapsed and are cut at their limit;
  bullets that are not text are dropped. A field the model invents is ignored.
- The client is the `openai` package (its own `openai.Timeout`; version 3 no longer uses
  `httpx`), closed after each call.

**Fallback**: a deep copy of the proven contract is taken first. Any exception (no JSON,
wrong shape, timeout, no network) restores that copy, sets engine "offline matcher" and adds
a note "Model reading skipped (<ErrorType>: <first 160 chars>); using the demonstration
alone." Teaching never fails because of the model.

**What survives a rebuild** (in the service's `learn`): `rules` whose field still exists (or
that name no field), and `words` (title, description, field meanings written via
`lab describe`) are copied onto the new contract. `answers` and person-taught lookup codes
are dropped.

---

## 11. The researcher's battery (`research.py`)

Purpose: find what the application refuses or asks, by experiment, and keep its own words
with the evidence. No model, no interpretation.

**is_sandbox(spec)**: the skill's `app.process` must be in the demo set (`FibuEingang`) or in
`APPRENTICE_SANDBOX_APPS` (comma-separated). Otherwise the service refuses with 403 before
anything is sent; `lab try` refuses the same way.

**base_record**: the example reduced to typed fields (role != check). Cross-check fields are
left out on purpose: when a typed value changes, what the app derives changes too.

**plan_probes(spec, example)**: probe = `{id, field, tried, why, record, reset}`.

1. `as_demonstrated`: the example (only known fields), reset first; must be accepted.
2. `sent_twice`: the same record again **without** reset (catches duplicate checks).
3. Then for each typed field, one variation at a time on `base_record`, each with reset:

| Field kind (checked in this order) | Variations (id suffix) |
| --- | --- |
| has a `map` | `option_<code>` for every other code in the map (sent as a number if the caller used a number) |
| boolean / `bool` op | `flipped` |
| date / `date` op (ISO value) | `long_ago` (-25 years), `far_ahead` (+9 years); day capped at 28 |
| number / `decimal` op | `zero`, `negative` (-abs), `hundredfold` (x100, 2 decimals) |
| text like an IBAN `^[A-Z]{2}\d{2}[A-Z0-9]{10,30}$` | `wrong_check_digits` (digits 3-4 become `00`, or `01`) |
| text of 2-12 digits | `unknown_number` (all 9s, or all 8s if it already was) |
| text without digits, length >= 3 | `very_long` (repeated past 120 chars) |
| anything else | none |

Every variation still fits the contract's format, so `prepare` lets it through and the
answer comes from the application. For book_invoice this gives **15** experiments:
as_demonstrated, sent_twice, supplier_no:unknown_number, invoice_date x2, net_amount x3,
vat_rate option_0/10/13, cost_center:unknown_number, iban:wrong_check_digits,
description:very_long, payment_block:flipped (payment_terms has only one known code, the
invoice number mixes letters and digits, so neither varies).

**Running it** (service): only one battery at a time, refused while teaching, entering or
with queued records, refused if the worker is gone. Each probe goes through the normal queue
(`submit` + `wait` up to 180 s); the demo app is reset (data file emptied) before a probe
with `reset`, and also after a probe that left the app unclean (needs_review or error).
Needs_review/error probes are set to `dismissed` and an associated queue pause is cleared,
because an experiment is nobody's open case. If `as_demonstrated` is not `ok`, stop: every
later answer would be noise. A probe that does not finish in 3 minutes stops the battery.
The app is reset at the end to leave no test records. Progress lives in
`state.research = {skill, running, total, done, found, now, error, tried[]}`; `only=<field>`
limits the battery to that field plus `as_demonstrated`.

**rule_from(probe, job)**: only if the job reached the application (`stage == app`):

| Job result | outcome | app_says |
| --- | --- | --- |
| `data.question` present | `asks` | the question |
| status `rejected` | `rejected` | the message |
| `data.field` present (cross-check or read-back mismatch) | `differs` | the message |
| status `needs_review` otherwise | `stopped` | the message |
| accepted | no rule | |

Rule shape: `{id, field, tried, what, outcome, app_says, meaning: "", evidence: {record,
screenshot}, source: "observed", [buttons]}`. `id` = the application's own code if the text
contains one (`\b[A-Z]{1,3}\d{2,4}\b`, e.g. `E012`, `W101`), else the probe id. Whitespace
in the quote is squashed.

**merge_rules(existing, new)**: same rule = same `id` and (same field, or either has no
field). Newer replaces older, but the field stays known and a written `meaning` is kept
unless the new one has its own. When both cite the same evidence record (someone adding a
meaning to a battery finding), `tried` and `what` stay as the battery observed them.

**check_evidence(rule, job, skill)** for a rule proposed by an agent or person (`lab rule`,
`POST /api/skills/<n>/rules`). Refused (422, message in plain words) if: the record does not
exist; it belongs to another skill; it never reached the application; or `app_says`
(squashed, at least 4 chars) is not a substring of the job's message + question. The
agent's reading goes in `meaning`. The service then rebuilds the rule with `rule_from`
(so outcome and quote come from the record), sets the given id and meaning, and merges.


Points the description above leaves open, as built:

- `is_sandbox(spec, sandbox_apps=None)`: the service passes `settings.sandbox_apps`; without
  it the environment variable is read. Process names compare without regard to case.
- Probe ids are `as_demonstrated`, `sent_twice` and `<field>:<suffix>`; `why` is the plain
  sentence that becomes the rule's `what`; `field` and `tried` are empty for the first two.
  Lookup variations follow the order of the codes in `map`; codes only under
  `proposed_by_model` are never tried. Numbers keep the caller's type (an int stays an int, a
  float a float, text keeps its decimals). A date is varied only when the example is ISO.
- `rule_from` makes no rule from `error` (the script could not operate the app: that says
  nothing about the application).
- `check_evidence` raises `EvidenceRefused` (a `ValueError`) whose message is the sentence
  for the 422.
- Tried on the real FIBU-EINGANG (Windows, not the VM), the 15 experiments for book_invoice
  gave 9 rules: E013 (sent twice), E002, E006 (9 years ahead), E008 (zero), E007 (negative),
  W101 asks (a hundredfold), E011, E012, E014; 25 years back, the other VAT rates and the
  flipped check box were booked.
---

## 12. skill.json field reference

Top level:

| Key | Meaning |
| --- | --- |
| `name` | `^[a-z][a-z0-9_]{1,40}$`, also the directory and the MCP tool name |
| `title`, `description` | words for callers (model, `lab describe`, or default from name) |
| `version` | 1 |
| `created` | UTC ISO timestamp of teaching |
| `app` | `{process, exe, window_title}` from the trace |
| `inputs[]` | see below |
| `ignored_inputs[]` | example fields not used on the screen; accepted and ignored at run time |
| `steps[]` | see below |
| `success` | `{target, example, regex}` or `null` |
| `answers[]` | "always" answers from the review queue: `{match (ps -like pattern), press, question, taught}` |
| `notes[]` | sentences for a person to confirm (by elimination, fixed values, ignored fields, no confirmation, model proposals or skips) |
| `understanding` | `{engine: "offline matcher" or model name, summary: [bullets]}` |
| `rules[]` | researcher findings (section 11) |
| `words` | `{title, description, fields: {name: text}}` written via describe; re-applied after a rebuild |

`inputs[]` entry:

| Key | Meaning |
| --- | --- |
| `name` | incoming field name |
| `label` | screen caption |
| `description` | meaning for callers |
| `type` | string, number, boolean, date, enum |
| `required` | true for typed fields; false for check fields and the by-elimination check box |
| `example` | the example value |
| `role` | `input` (typed) or `check` (compared with what the app computes) |
| `control` | target `{key, automation_id, name, control_type, index}` |
| `transform` | the chain (section 4); a `map` op may carry `inferred`, `proposed_by_model`, `taught_by_person` |
| `options` | the control's options (drop-downs) or null |
| `source` | `demonstrated`, `by elimination`, `inferred from the screen` |

`steps[]` entry: `do` plus, per kind: value steps `target, value, label, [input], [const]`;
`expect` `target, input, value, label`; `press` `target, label`; `key` `key, mods, label,
[why]`; `menu` `path, label`; `dialog` `title, text, label, press {automation_id, name} or
key`.

The book_invoice contract binds 12 fields: supplier_no -> Text1, supplier_name (check) ->
Text2, invoice_no -> Text3, invoice_date -> Text4 (ISO -> DD.MM.YYYY), net_amount -> Text5
(decimal `,`), gross_amount (check) -> Text6 (decimal `,` with `.` thousands), vat_rate ->
Combo1 (inferred 4-entry map), payment_terms -> Combo2 (one pair NET30), cost_center -> Text7,
iban -> Text8, description -> Text9, payment_block -> Check1 (by elimination). Steps: press
Neu, values with a "leave the field" TAB before each cross-check, press Buchen, dialog
"Beleg buchen?" -> Yes. Success: StatusBar1 "Beleg <n> gebucht.". `currency` is ignored.
