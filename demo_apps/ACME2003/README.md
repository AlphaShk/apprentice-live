# ACME Business Manager 2003 (demo legacy app)

A fictional "20-year-old ERP" for the hackathon demo: login, MDI main window, Outlook-2003-style navigation bar, abbreviated labels, a hidden second tab, error pop-ups, and a slow save. It has no API, which is the point. Only the Customers module is real. Everything else shows fake, read-only data.

## Run it

| PC | Exe |
|---|---|
| Normal Windows PC (Intel/AMD) | `dist\win-x64\AcmeBM2003.exe` |
| Windows on Arm (e.g. Parallels on a Mac) | `dist\win-arm64\AcmeBM2003.exe` |

Copy the one file anywhere and double-click it. .NET doesn't need to be installed. If Windows shows "Windows protected your PC", click **More info → Run anyway** (the exe isn't code-signed).

Log on as `ADMIN` with any password, client `100`, database `ACME_PROD`. Then **Customers → New Customer** (Ctrl+N) opens the form and **Customers → Customer List** (Ctrl+L) shows saved records.

### Switches

| Switch | Effect |
|---|---|
| `/nologin` | Skips splash screen and login. Use this for automation runs |
| `/reset` | Restores the demo database before starting |
| `/classic` | Windows 2000 look. **For looks only:** UI Automation can't read the dropdown lists in this mode |
| `/zoom:N` | Scales the whole UI to N percent on top of the Windows scaling (e.g. `/zoom:130` for a projector) |

## Reset between rehearsals

- **File → Reset demo database...**, or run `AcmeBM2003.exe /reset`
- This restores the 8 existing customers (Cust. No. 10415–10422). New customers then start at **10423**.
- Data lives in `%LOCALAPPDATA%\ACME_BM2003\customers.xml`. You can read this file to verify what the agent saved.
- Run only one copy of the app at a time. Two copies overwrite each other's data file.

## Modules

| Module | Content |
|---|---|
| **Customers** (real) | Customer List (search, filters, sorting; the newest customer turns yellow after a save), New Customer card, edit card (double-click a row) |
| Vendors, Articles / Inventory, Sales Orders, Invoices, Open Items | Lists with 30–100 fake rows; double-click opens a read-only card. Invoices come from the orders and open items from the invoices, so the numbers agree |
| Reports | 5 print previews. Credit Limit Utilization and Customer Master List include newly entered customers |
| Administration | Users, number ranges (the customer range is live), options dialog (changes nothing) |

Shortcuts: Ctrl+N new customer, Ctrl+L customer list, Ctrl+2 to Ctrl+6 other modules, Ctrl+F find, F5 refresh.

## The New Customer form

| Label on screen | Meaning | Control | Notes |
|---|---|---|---|
| Cust. No. | Customer ID | Read-only text box | Shows `(new)`, then the generated number after saving |
| Name 1 | Company name | Text box | Max 35 characters |
| Name 2 | Department | Text box | Optional, max 35 |
| Tax ID / VAT | VAT number | Text box | Spaces/dots/dashes allowed, checked against the country |
| Ctry | Country | Dropdown (list only) | Full English names, e.g. `Germany`, `United Kingdom` |
| Street | Street | Text box | Max 35 |
| ZIP/City | Postcode + city | **Two** text boxes on one row | ZIP max 10, City max 30 |
| Contact | Contact person | Text box | Optional |
| E-mail | Contact e-mail | Text box | Required if "Inv. via" is E-mail |
| Cust. since | Customer since | **Masked** text box `__.__.____` | DD.MM.YYYY. Type digits only (`14062019`) or set the full text `14.06.2019` |
| *Billing tab:* Pmt. Terms | Payment terms | Dropdown (list only) | `N14 - Net 14 days`, `N30 - Net 30 days`, `N60 - Net 60 days`, `PIA - Payment in advance` |
| *Billing tab:* Cred. Lim. | Credit limit (EUR) | Number box with spinner | Up to 50,000 without approval |
| *Billing tab:* Inv. via | Invoice delivery | Radio buttons: Post / E-mail | Default Post |
| *Billing tab:* Tax exempt | Tax-exempt flag | Checkbox | |

Buttons: **Save (F2)**, **New (F3)**, **Close** (Esc).

### Behaviour an agent has to handle

- **Slow save:** after Save the form greys out with an hourglass for 0.3–0.8 s. Then either an error box appears or the save succeeds. Don't use fixed sleeps: wait for the Cust. No. to change or a dialog to appear.
- The card also has **Contacts** and **Notes** tabs. Both are optional.
- **After a successful save** the form is locked (`Status: SAVED`) and the Cust. No. shows the new number. Click **New (F3)** before the next record.
- **Error dialogs** are standard message boxes titled "ACME Business Manager" with an OK button:

| Code | When |
|---|---|
| Error 1002 | A mandatory field is empty (Name 1, Tax ID, Ctry, Street, ZIP, City, Cust. since, Pmt. Terms) |
| Error 3021 / 3022 | Invalid date / date in the future |
| Error 4711 | VAT number doesn't match the country's format |
| Error 2210 / 2211 | E-mail missing for e-mail invoicing / invalid e-mail |
| **W-0815** | Credit limit over 50,000 EUR: supervisor approval needed, **not saved** (warning icon) |
| **Error E-1023** | A customer with that VAT number already exists |

- **No accessibility names are set** on purpose, like real old apps. Field identity comes from the label next to each control (TabIndex order is label → control).
- The main window is **MDI**: "New Customer" and "Customer List" are child windows inside "ACME Business Manager 2003".

## Demo data

`data/acquired_customers.csv`: 20 customers from the "acquired distributor". UTF-8 without BOM, comma-separated. It deliberately uses different names and formats from the ERP:

| CSV | ERP |
|---|---|
| `Company` / `Department` | Name 1 / Name 2 |
| `VAT No` (sometimes with spaces) | Tax ID / VAT |
| `Country` as ISO code (`DE`) | Ctry as full name (`Germany`) |
| `Postcode`, `City` | ZIP/City (two boxes) |
| `Terms`: `14 days`, `30 days`, `60 days`, `prepaid` | `N14`, `N30`, `N60`, `PIA` |
| `Since` as ISO `2018-03-12` | `12.03.2018` |
| `Invoice By`: `email` / `post` | Inv. via E-mail / Post |
| `Tax Exempt`: `yes` / `no` | Checkbox |

### Planned problems (answer key: `data/expected_results.csv`)

| Row | Problem | Caught by | Expected |
|---|---|---|---|
| ACQ-0004 | Country `Holland` | Agent | Auto-fix to Netherlands, note it in the log |
| ACQ-0007 | VAT `DE12345678` (8 digits) | Agent, before entry | Review (app would show Error 4711) |
| ACQ-0010 | Already exists as 10415 | **App pop-up** | Error E-1023 → review |
| ACQ-0012 | Date `03/04/2021` is ambiguous | Agent, before entry | Review: human picks 3 April or 4 March |
| ACQ-0015 | Terms `45 days`: no matching option | Agent, before entry | Review with suggestions |
| ACQ-0018 | Credit limit 75,000 | **App pop-up** | W-0815 → review |

Processing all rows in order gives **15 saved (10423–10437), 5 for review**. Resolving ACQ-0012 live makes it 16.

## Files

- `dist/`: the ready-to-run exes
- `src/`: .NET 8 WinForms source. `Data` (customers, rules, fake data), `Ui` (theme, icons, navigation bar), `Forms` (windows)
- `publish.ps1`: rebuilds both exes. Needs the .NET 8 SDK: `winget install Microsoft.DotNet.SDK.8`
- `tests/`: UI test tool, see below
- `data/acquired_customers.csv`: input for the demo
- `data/expected_results.csv`: answer key for testing your agent
- `docs/screenshots/`: every screen at 125% scaling
- `v1/`: the old single-file .NET Framework version, kept for reference

## Tests

The test tool drives the real app through UI Automation and finds every field by the label next to it. **Each command resets the demo database.**

```powershell
dotnet run --project tests -- e2e dist\win-x64\AcmeBM2003.exe data
dotnet run --project tests -- tree dist\win-x64\AcmeBM2003.exe
dotnet run --project tests -- shots dist\win-x64\AcmeBM2003.exe docs\screenshots
```

- `e2e` enters the demo CSV and compares the results and every saved field with the answer key.
- `tree` prints the UI Automation tree of the New Customer card.
- `shots` takes a screenshot of every screen.

## Tips for the agent

- Use a native UI Automation client (pywinauto `backend="uia"`, FlaUI). The managed one in .NET (`System.Windows.Automation`) misreads the tabs of this app.
- Only the selected tab's fields are in the tree, so select **Billing** before looking for its fields.
- The second ZIP/City box (city) has no name of its own. It is the box right after ZIP.
- In the error box text, UI Automation drops the `&` of names like "Weber & Söhne KG".
