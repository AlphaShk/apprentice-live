# Demo application: FIBU-EINGANG 2.3 (functional specification)

The demo target is a deliberately old-fashioned Windows Forms program that books incoming
supplier invoices. One screen, cryptic German abbreviations, VB6-style control names, no API,
validation only when "Buchen" is pressed, everything stored in one flat file. This document is
everything needed to rebuild it so it behaves the same as the prototype did. Strings in
quotes are exact, including spaces, umlauts and punctuation.

## 1. Program and window

| Item | Value |
| --- | --- |
| Executable / process name | `FibuEingang.exe` / process `FibuEingang` |
| Window title | "FIBU-EINGANG 2.3 - Mandant 001" |
| Form name (AutomationId) | `Form1` |
| Border | fixed single, no maximize box, not resizable |
| Position and size | manual start position at (60, 40); client area 640 x 560 |
| Font | "Microsoft Sans Serif", 8.25 pt |
| Look | no visual styles (visual styles are never enabled): classic grey 3D controls |
| Command line | `/reset` (case-insensitive) deletes the data file before the window opens |
| Keyboard | the form sees keys before the controls (key preview on) |

The worker starts it with `/reset` after killing any running instance when "Reset app data"
is asked for, and without arguments otherwise.

## 2. Controls

All field controls sit inside one group box; the three buttons, the list and the status bar
sit directly on the form. Layout: labels at x=14, fields at x=96, first row y=24, one row every
26 pixels.

| Order | Label text (Label name) | Control (AutomationId) | Type | Properties | UIA Name seen by the recorder |
| --- | --- | --- | --- | --- | --- |
| frame | - | `Frame1`, text "Eingangsrechnung erfassen" | GroupBox (UIA Group) | at (8, 6), 624 x 318; disabled until F2 | "Eingangsrechnung erfassen" |
| 1 | "LiefNr:" (`Label1`) | `Text1` | TextBox (Edit) | width 64, MaxLength 6 | "LiefNr:" |
| 1b | (same row) | `Text2` | TextBox (Edit) | width 300, read-only, not a tab stop: supplier name | "LiefNr:" (same as Text1) |
| 2 | "BelegNr:" (`Label2`) | `Text3` | TextBox (Edit) | width 150, no MaxLength | "BelegNr:" |
| 3 | "BelDat:" (`Label3`) | `Text4` | TextBox (Edit) | width 80 | "BelDat:" |
| 4 | "Netto:" (`Label4`) | `Text5` | TextBox (Edit) | width 100, right-aligned | "Netto:" |
| 5 | "USt:" (`Label5`) | `Combo1` | ComboBox, DropDownList (not editable) | width 170 | "USt:" |
| 6 | "Brutto:" (`Label6`) | `Text6` | TextBox (Edit) | width 100, read-only, not a tab stop, right-aligned: computed gross | "Brutto:" |
| 7 | "ZlgBed:" (`Label7`) | `Combo2` | ComboBox, DropDownList | width 190 | "ZlgBed:" |
| 8 | "KSt:" (`Label8`) | `Text7` | TextBox (Edit) | width 50, MaxLength 4 | "KSt:" |
| 9 | "IBAN:" (`Label9`) | `Text8` | TextBox (Edit) | width 230 | "IBAN:" |
| 10 | "Text:" (`Label10`) | `Text9` | TextBox (Edit) | width 370, no MaxLength | "Text:" |
| 11 | - | `Check1`, text "Zlg.sperre" | CheckBox | 140 x 20 | "Zlg.sperre" |
| button | - | `Command1`, text "&Neu   F2" (three spaces) | Button | at (8, 332), 110 x 26; always enabled | "Neu   F2" |
| button | - | `Command2`, text "&Buchen   F10" | Button | at (124, 332); enabled only while editing | "Buchen   F10" |
| button | - | `Command3`, text "&Abbruch   Esc" | Button | at (240, 332); enabled only while editing | "Abbruch   Esc" |
| list | - | `ListView1` | ListView, details view, full-row select, grid lines, not a tab stop | at (8, 366), 624 x 166 | UIA type DataGrid, empty name |
| status | - | `StatusBar1` | old-style StatusBar (simple text, no sizing grip) | docked bottom | its Name is the current status text |
| menu | - | main menu (classic Win32 menu, not a MenuStrip) | | | UIA MenuBar named "Application" |

Why the UIA names look like that: Windows Forms names an unlabeled field after the label just
before it in tab order. That is why every label has its own tab index, and why `Text2` also
appears as "LiefNr:". Keep the tab indices exactly as below or the names change.

**Tab indices** (one counter, in creation order): Label1 0, Text1 1, Text2 2, Label2 3, Text3 4,
Label3 5, Text4 6, Label4 7, Text5 8, Label5 9, Combo1 10, Label6 11, Text6 12, Label7 13,
Combo2 14, Label8 15, Text7 16, Label9 17, Text8 18, Label10 19, Text9 20, Check1 21,
Command1 22, Command2 23, Command3 24. The frame was added first to the form and keeps its
default index. **Effective Tab sequence while editing:** Text1, Text3, Text4, Text5, Combo1,
Combo2, Text7, Text8, Text9, Check1, Command1, Command2, Command3.

**ListView columns** (text, width): "Nr" 96, "LiefNr" 54, "BelegNr" 124, "BelDat" 74,
"Brutto" 86 (right-aligned), "KSt" 44, "Text" 140. Each booked document adds one row and
scrolls it into view.

## 3. Menus, buttons and keys

| Menu | Item | Action |
| --- | --- | --- |
| "&Datei" | "&Beenden" | closes the program |
| "&Beleg" | "&Neu\tF2" | new document |
| "&Beleg" | "B&uchen\tF10" | book |
| "&Beleg" | "&Abbruch\tEsc" | cancel |
| "&?" | "&Info..." | message box "FIBU-EINGANG 2.3\r\n(c) 1998 ALPHA Software Ges.m.b.H.", caption "Info", OK button, information icon |

The shortcut texts after the tab are display only; the keys are handled at form level:

| Key | Effect |
| --- | --- |
| F2 | new document (also while editing: clears the current entry without asking) |
| F10 | book; the key press is suppressed so Windows does not activate the menu bar. When no entry is open it does nothing: no dialog, status unchanged |
| Esc | cancel; does nothing when not editing |
| Enter, Tab, arrows | standard control behaviour; there is no default (Accept) button on the form |

Menu items are never disabled. F10, Beleg > Buchen, Esc and Beleg > Abbruch do nothing when no entry is open: no dialog, and the status text stays as it was. Only the Buchen and Abbruch buttons show as disabled.

Datei > Beenden and the window's close button close at once, without a question, even with an unsaved entry open. That entry is lost.

Buttons: `Command1` = new document, `Command2` = book, `Command3` = cancel. Mnemonics:
Alt+N, Alt+B, Alt+A on the buttons; the menus use Alt+D, Alt+B (Beleg, the same letter as the
Buchen button) and Alt+?. Do not rely on Alt+B.

## 4. States and status-bar texts

| Situation | Status bar text (exact) | Editing state | Focus |
| --- | --- | --- | --- |
| Program start | "Bereit.  F2 = Neuer Beleg" (two spaces after the period) | off: frame, Buchen and Abbruch disabled | - |
| F2 / Neu | "Neuer Beleg.  F10 = Buchen, Esc = Abbruch" (two spaces) | on; all fields cleared, both combos with no selection, check box off | Text1 |
| Esc / Abbruch while editing | "Erfassung abgebrochen." | off; fields cleared | Command1 |
| Validation error | "Fehler E0xx" (code only), set before the error box appears and still there after OK | stays on; nothing cleared | the offending field after OK |
| W101 or the confirmation answered No | "Buchung nicht durchgeführt." | stays on; nothing cleared | unchanged |
| Booked | "Beleg 2026-000001 gebucht." | off; fields cleared | Command1 |

Booking number format: the current year (from the machine's clock at the moment of booking),
a hyphen, a six-digit counter with leading zeros: `2026-000001`, `2026-000002`, and so on.
The counter does not restart per year; on start it continues after the highest number found in
the data file.

## 5. Lookups

### Suppliers (fixed in the program)

| LiefNr | Name | Blocked |
| --- | --- | --- |
| 4711 | Holzbau Maier GmbH | no |
| 4712 | Elektro Novak KG | no |
| 4720 | Papier & Druck Wien | no |
| 4733 | Alpen Logistik AG | no |
| 4750 | Bäckerei Schuster | no |
| 4799 | Müller Reinigung e.U. | **yes** |
| 5001 | Donau IT Services GmbH | no |
| 5002 | Steirische Obst eGen | no |

When `Text1` loses focus (and again at the start of every booking), the trimmed number is
looked up and `Text2` shows: the name; for a blocked supplier the name followed by two spaces
and "*** GESPERRT ***" (so "Müller Reinigung e.U.  *** GESPERRT ***"); "???" for an unknown
number; empty when `Text1` is empty. Lookup is exact (no padding or leading-zero handling).

### USt (Combo1), in this order

| Index | Text | Rate |
| --- | --- | --- |
| 0 | "20 % Normalsatz" | 20 % |
| 1 | "13 % ermäßigt" | 13 % |
| 2 | "10 % ermäßigt" | 10 % |
| 3 | "0 % steuerfrei" | 0 % |

### ZlgBed (Combo2), in this order

"sofort netto", "14 Tage netto", "30 Tage netto", "14 Tage 2 % Skonto". The program attaches no
meaning to them; it only requires one to be chosen.

### KSt (cost centres)

Exactly "1000", "2000", "3100", "4200" (compared as text after trimming).

Both combos start with no selection after F2. Being drop-down lists, typing a character
selects the next item starting with it (typing "1" picks "13 % ermäßigt", not "10 %").

## 6. Computed fields

- **Supplier name (`Text2`)**: see the lookup above.
- **Brutto (`Text6`)**: recomputed when `Text5` loses focus, when the USt selection changes,
  and at the start of every booking. If no USt is selected or Netto does not parse (rules in
  section 7), Brutto is emptied. Otherwise gross = net x (1 + rate), rounded to 2 decimals,
  half away from zero, shown in German format with thousands dots: "1.481,40", "15.000,00".

Number format everywhere: decimal comma, thousands dot, fixed on every machine (the program
does not trust the Windows "German (Austria)" settings, which differ between versions).

## 7. Validation on Buchen (F10)

Nothing is checked while typing; everything is checked in this order when booking, and only the
**first** failure is shown. Each failure shows a modal message box: text "Fehler <code>:
<message>", caption "FIBU-EINGANG", OK button only, error icon. Input values are trimmed
before they are checked. E011's message is the exception: it contains the KSt text as typed.

| Order | Code | Condition | Message box text (exact) | Focus afterwards |
| --- | --- | --- | --- | --- |
| 1 | E001 | LiefNr empty | "Fehler E001: LiefNr fehlt." | Text1 |
| 2 | E002 | LiefNr not in the supplier table | "Fehler E002: Lieferant 9999 nicht im Stamm." (with the number typed) | Text1 |
| 3 | E015 | supplier blocked | "Fehler E015: Lieferant 4799 gesperrt - keine Buchung möglich." | Text1 |
| 4 | E003 | BelegNr empty | "Fehler E003: BelegNr fehlt." | Text3 |
| 5 | E004 | BelegNr longer than 16 characters | "Fehler E004: BelegNr zu lang (max. 16 Zeichen)." | Text3 |
| 6 | E005 | BelDat not exactly `dd.MM.yyyy` (two-digit day and month: "3.12.2026" fails) | "Fehler E005: BelDat ungültig (TT.MM.JJJJ)." | Text4 |
| 7 | E006 | BelDat after the machine's today (today itself is allowed) | "Fehler E006: BelDat liegt in der Zukunft." | Text4 |
| 8 | E007 | Netto does not match the amount format (below); covers negative amounts | "Fehler E007: Netto ungültig (Format 1.234,56)." | Text5 |
| 9 | E008 | Netto is zero | "Fehler E008: Netto muss größer 0 sein." | Text5 |
| 10 | E009 | no USt selected | "Fehler E009: USt fehlt." | Combo1 |
| 11 | E010 | no ZlgBed selected | "Fehler E010: ZlgBed fehlt." | Combo2 |
| 12 | E011 | trimmed KSt not in the list (also when empty) | "Fehler E011: KSt 9999 unbekannt." The message contains the field text as typed. Empty KSt gives "Fehler E011: KSt  unbekannt." (two spaces between KSt and unbekannt). | Text7 |
| 13 | E012 | IBAN fails the check (below) | "Fehler E012: IBAN ungültig (Prüfziffer)." | Text8 |
| 14 | E014 | Text longer than 40 characters | "Fehler E014: Text zu lang (max. 40 Zeichen)." | Text9 |
| 15 | E013 | the pair (LiefNr, BelegNr) was booked before, case-insensitive | "Fehler E013: Beleg RE-2026-1187 für Lieferant 4711 bereits gebucht." | Text3 |

There is no code E016 or higher; codes are not consecutive in check order on purpose (E015 is
checked third, E013 last). The duplicate check comes after all field checks, so a duplicate
with a bad IBAN shows E012.

**Amount format (Netto):** either plain digits, or 1 to 3 digits followed by one or more groups
of a dot and exactly three digits; then optionally a comma and one or two decimals. Accepted:
"420", "420,5", "420,00", "1.234,56", "1234,56". Refused (E007): "420.00", "-1234,5", "1,234",
"12,345". Note the trap: "1.234" is accepted and means one thousand two hundred thirty-four.

**IBAN check:** spaces removed and upper-cased; length 15 to 34; two letters, two digits, then
letters or digits; the standard ISO 13616 mod-97 check (move the first four characters to the
end, letters become 10 to 35, remainder must be 1). Any country is accepted
("DE89370400440532013000" books).

## 8. Questions (Yes/No dialogs)

| Id | When | Text (exact; the line break is `\r\n`) | Caption | Buttons, icon, default | Yes | No |
| --- | --- | --- | --- | --- | --- | --- |
| W101 | after all checks pass and Netto >= 10.000,00 (net, not gross: 9.999,99 books without asking; 9.000,00 net with 10.800,00 gross books without asking) | "W101: Betrag über Freigabegrenze (10.000,00).\r\nTrotzdem buchen?" | "FIBU-EINGANG" | Yes / No, warning icon, **No is the default** (Enter declines) | continue to the confirmation | status "Buchung nicht durchgeführt.", nothing saved, entry stays |
| confirm | every booking, after W101 if any | "Beleg buchen?" | "FIBU-EINGANG" | Yes / No, question icon, Yes is the default | book | status "Buchung nicht durchgeführt.", entry stays |

So a normal booking is: F10, then a question that must be answered Yes. A large booking is two
questions in a row.

## 9. Persistence

- **File:** `%LOCALAPPDATA%\FibuEingang\belege.dat` (folder created on start).
- **Format:** one line per booked document, appended, CRLF line ends, UTF-8 (the .NET
  UTF-8 writer puts a BOM at the start of a new file), twelve fields separated by `;`:
  booking number; LiefNr; BelegNr; BelDat as `dd.MM.yyyy`; Netto in German format with two
  decimals; the USt option text; the Brutto text as shown; the ZlgBed option text; KSt; IBAN
  without spaces in upper case; "J" or "N" for Zlg.sperre; Text with every `;` replaced by `,`.
- **Load on start:** each line with at least 12 fields fills the list, adds (LiefNr, BelegNr)
  to the set of booked pairs and raises the counter; shorter lines are skipped silently.
- **Reset:** only the `/reset` argument deletes the file. Without a reset, everything booked
  in earlier sessions counts for E013, which is why a rehearsal must reset first.
- **Duplicate detection:** in memory, key LiefNr + "|" + BelegNr, case-insensitive, rebuilt from
  the file on every start. Two different suppliers may use the same invoice number.

## 10. Things that are deliberately "legacy" or trip automation

- VB6-style names (`Text1`..`Text9`, `Combo1`, `Combo2`, `Check1`, `Command1`..`Command3`,
  `Frame1`, `Form1`) and cryptic labels: the AutomationId says nothing about meaning.
- The whole input frame is disabled until F2 / Neu; Buchen and Abbruch are disabled too.
  A script that does not press F2 first cannot type anything.
- Validation only on Buchen, one error at a time, as a modal box that blocks the window.
- Every booking asks "Beleg buchen?"; W101 appears only above the limit and defaults to No, so
  a script that presses Enter declines it. A demonstration with a small amount never sees it.
- Silent truncation: LiefNr stops at 6 characters and KSt at 4 (typing "31000" leaves "3100").
  BelegNr and Text have no length limit while typing and fail only at booking.
- Read-only computed fields (`Text2`, `Text6`) are skipped by Tab and only filled when focus
  leaves the source field; reading them back is how a caller detects a wrong supplier name or
  a wrong gross amount. The app itself never compares them with anything.
- Strict German formats: date `dd.MM.yyyy`, amounts with decimal comma; an ISO date or
  "420.00" is refused.
- Drop-down lists are not editable; selection is by mouse, arrow keys or first letter.
- Classic Win32 main menu and old StatusBar control; F10 would normally activate the menu and
  is intercepted.
- Shortcut letter B used by both the Beleg menu and the Buchen button.
- No visual styles, fixed 8.25 pt font, fixed window position.

## 11. Expected outcome for each row of `data/invoices.csv`

Run in order on a freshly reset app, with the `book_invoice` skill taught on
`data/example_record.json` (4711, NET30, 20 %, 3100). "Apprentice" means the outcome is
decided by the service before or after the screen, not by the program. This matches
`selftest.EXPECTED` of the prototype and the demo script in `docs/PLAN.md`.

| Row | Supplier, BelegNr | What is special | Outcome | Why |
| --- | --- | --- | --- | --- |
| 1 | 4712, EN-88213 | normal, 420,00 at 20 % = 504,00 | booked | - |
| 2 | 4720, PD-2026-0412 | normal, 189,90 -> 227,88 | booked | - |
| 3 | 4750, BS-1207 | 10 %, 86,40 -> 95,04; umlaut in name | booked | - |
| 4 | 4733, AL-55019 | payment block true, 2.750,00 | booked | check box ticked, the app does not refuse it |
| 5 | 5002, SO-7781 | 13 %, 64,00 -> 72,32 | booked | - |
| 6 | 5001, DIT-2026-311 | German IBAN, 3.990,00 | booked | foreign IBANs are accepted |
| 7 | 4711, RE-2026-1203 | normal, 980,00 -> 1.176,00 | booked | - |
| 8 | 4712, EN-88240 | IBAN ends ...865 (bad check digit) | rejected E012 | "Fehler E012: IBAN ungültig (Prüfziffer)." |
| 9 | 9999, XX-1 | unknown supplier, empty name | rejected E002 | `Text2` shows "???"; "Fehler E002: Lieferant 9999 nicht im Stamm." |
| 10 | 4712, EN-88213 | same invoice as row 1 | rejected E013 | "Fehler E013: Beleg EN-88213 für Lieferant 4712 bereits gebucht." (only because row 1 was booked in this run) |
| 11 | 4799, MR-0091 | blocked supplier, empty name | rejected E015 | "Fehler E015: Lieferant 4799 gesperrt - keine Buchung möglich." |
| 12 | 4720, PD-2026-0431 | date "03/12/2026" | to a person (Apprentice, intake) | March or December cannot be decided; never reaches the screen (the app would say E005) |
| 13 | 4750, BS-1211 | payment terms "NET14" | to a person (Apprentice, prepare) | a code nobody taught; the app has "14 Tage netto" but the mapping only knows NET30; never reaches the screen |
| 14 | 4711, RE-2026-1210 | 500,00 at 20 % with gross 650,00 | to a person (Apprentice, read-back) | the app computes Brutto "600,00", which does not match 650,00; stopped before booking, nothing saved |
| 15 | 4733, AL-55090 | 12.500,00 net | to a person (W101) | the app asks W101; Apprentice answers No ("Buchung nicht durchgeführt."), nothing saved |
| 16 | 4712, EN-88251 | name "Holzbau Maier GmbH" with number 4712 | to a person (Apprentice, read-back) | `Text2` shows "Elektro Novak KG"; number and name do not belong together. The app itself would book it |

Totals: 7 booked, 4 rejected by the program, 5 to a person. Note: the prototype's simulated
guest booked row 16 because it did not model the name check; the real program run gave
"to a person", and that is the expected outcome.

`data/demo_short.csv` is rows 1, 8, 10, 12, 13, 15 in that order: one booked, E012, E013,
ambiguous date, NET14, W101. Four of the six reach the screen.

`data/example_record.json` (4711, RE-2026-1187, 03.12.2026, 1.234,50 at 20 % = 1.481,40,
NET30 -> "30 Tage netto", KSt 3100, IBAN AT611904300234573201, no block, "Bauholz Dezember")
is the demonstration record; booking it twice gives E013.

Field translations the demonstration teaches (for reference): ISO date -> `dd.MM.yyyy`;
420.00 -> "420,00"; vat_rate 20/13/10/0 -> the combo option starting with that number;
payment_terms NET30 -> "30 Tage netto"; payment_block true/false -> check box.

All dates in the CSV are on or before 11 December 2026, so the machine's clock must be at least
that date or every row fails with E006.

## 12. Build settings

| Setting | Value | Why |
| --- | --- | --- |
| Project | SDK-style `.csproj`, `OutputType` WinExe, assembly `FibuEingang`, root namespace `FibuEingang` | |
| Target framework | `net48` (.NET Framework 4.8) | installed on every Windows 10/11, so no runtime to deploy; the SDK pulls the reference assemblies, so it cross-compiles with `dotnet build -c Release` on macOS |
| Language | C# 7.3, nullable disabled | the newest C# the net48 tooling supports by default |
| References | `System.Windows.Forms`, `System.Drawing` | |
| Output | `guest/dist/FibuEingang.exe`, no target-framework subfolder, no debug symbols, satellite resources `en` only, no XML docs | the build also writes `FibuEingang.exe.config` beside the exe to name the v4.0 runtime; that file is not a second program |
| Platform | AnyCPU, no `PlatformTarget`, not single-file (not needed for net48: the framework is on the machine) | |
| ARM | the VM is Windows 11 on ARM (VMware Fusion on Apple silicon). An AnyCPU .NET Framework program targeting a version before 4.8.1 runs there as emulated x64; UI Automation across that boundary works | measured in the prototype; do not switch to net481 or ARM64 without retesting UI Automation |
| Source encoding | UTF-8 (the strings contain ä, ö, ü, ß) | |
| Prefer32Bit | false | AnyCPU then runs as 64-bit, which on the ARM VM is emulated x64. UI Automation was measured across that boundary; a 32-bit preference would be a different process |

The recorder (`ApprenticeRecorder.exe`) uses the same settings as a console `Exe` with extra
references `WindowsBase`, `UIAutomationClient`, `UIAutomationTypes`.

## 13. What UI Automation sees, and what stays on screen

StatusBar1 is seen by UI Automation as control type StatusBar, and its Name is the current status text.

The list (ListView1) shows per row, in this order: booking number, LiefNr, BelegNr, BelDat as `dd.MM.yyyy`, the Brutto text exactly as shown in Text6, KSt, and Text with every semicolon replaced by a comma. Netto, USt, ZlgBed, IBAN and Zlg.sperre are stored in the file but not shown. Rows loaded from the file at start use the same mapping.

A status text stays until the next action sets another. After an error box is closed with OK the bar still reads "Fehler E0xx". Replay therefore compares with the text read before pressing Buchen.

E011 puts the KSt value into the message as typed. With KSt empty the text has two spaces: "Fehler E011: KSt  unbekannt."

Every message box is a standard Windows message box: a separate top-level window of class `#32770` owned by the main window, title "FIBU-EINGANG" (or "Info" for the about box), the message as a Text element with AutomationId `65535`. Yes has AutomationId "6", No has "7". OK in an OK-only box was read on the VM as AutomationId "2" (name "OK" on an English Windows, and it has the focus when the box opens). Button names follow the Windows display language ("Yes"/"No" on an English Windows, "Ja"/"Nein" on a German one), so everything that presses them matches the AutomationId first.

The Yes/No boxes have no Cancel. Esc does nothing, and clicking the title-bar Close control does not close the box. UI Automation still lists that control (AutomationId "Close", name "Close") and reports it enabled. The OK-only box closes with Enter, Esc or Space. A one-line message is read back with no line break. Where the text has a line break, UI Automation returns CRLF, as in the W101 question.

Two other demonstration programs already live under `demo_apps/` and are not this one: ACME Business Manager 2003 (screen only, many windows, no API) and Nimbus CRM (a web page plus a REST API). FIBU-EINGANG is the single screen `guest/legacy_app` builds, and the one the recording and the service book.
