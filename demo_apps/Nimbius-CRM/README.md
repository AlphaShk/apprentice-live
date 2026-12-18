# Nimbus CRM (demo target app)

A fictional, modern SaaS CRM for the hackathon demo. It has one real module, Accounts, with a live web UI and a documented REST API. Its field names and formats differ from ACME Business Manager on purpose.

## Run it

Needs Python 3.11 or newer. On Windows: `winget install -e --id Python.Python.3.13 --scope user`, then open a new terminal.

Windows:

```powershell
powershell -ExecutionPolicy Bypass -File run.ps1
```

macOS:

```bash
bash run.sh
```

The first start creates `.venv` and downloads the packages, so **do it once while you have internet**. After that, everything works offline, including `/docs`. Don't copy `.venv` to another computer; it's recreated there.

| What | Where |
|---|---|
| Web UI | http://localhost:8000/ |
| API docs | http://localhost:8000/docs |
| OpenAPI spec | http://localhost:8000/openapi.json |
| API key | `demo-key-123`, sent as the header `X-API-Key` |

## Reset between rehearsals

Use **Settings > Reset demo data**, or `POST /api/admin/reset`. This deletes everything and restores the 5 seed accounts. New accounts then start at `ACC-000106`. Accounts survive a restart; they are stored in `data/nimbus.db`.

## Reach it from another machine

1. Both machines must be on the same network. The server prints its addresses at startup ("Other machines"). To look them up yourself: `ipconfig` on Windows, `ipconfig getifaddr en0` on macOS.
2. On the other machine, open `http://<host IP>:8000`.
3. If it doesn't load and the host runs **Windows**, the firewall is blocking it. Allow the port in PowerShell **as administrator**:

   ```powershell
   New-NetFirewallRule -DisplayName "Nimbus CRM" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow
   ```

   If someone clicked "Cancel" when Windows asked about Python, there is also a *blocking* rule, and it wins. Delete the Python entries under **Windows Defender Firewall > Advanced settings > Inbound Rules**. After the demo, remove the rule again: `Remove-NetFirewallRule -DisplayName "Nimbus CRM"`.

Guest Wi-Fi often blocks traffic between devices. If the firewall is open and it still doesn't load, use a phone hotspot. The API key is public and the app is a prop, so don't put real data in it.

## How the fields relate to the ACME CSV

| Nimbus | CSV | Conversion |
|---|---|---|
| `legalName`, `department` | Company, Department | |
| `vatId` | VAT No | Any notation; stored without spaces, dots and dashes. Unique |
| `countryCode` | Country | ISO code; `Holland` becomes `NL` |
| `address.street`, `.postalCode`, `.city` | Street, Postcode, City | |
| `primaryContact.name`, `.email` | Contact Name, Contact Email | |
| `paymentTermsDays` | Terms | `30 days` becomes `30`, `prepaid` becomes `0` |
| `creditLimit.amount`, `.currency` | Credit Limit | Currency is `EUR` |
| `customerSince` | Since | `YYYY-MM-DD` |
| `invoiceDelivery` | Invoice By | `email` or `post` |
| `taxExempt` | Tax Exempt | `yes` becomes `true` |
| `externalRefs.sourceRef` | CustomerRef | |
| `externalRefs.erpId` | (not in the CSV) | The Cust. No. that ACME assigned |

Good to know for the agent: unknown fields are rejected with 422, and the VAT ID's format is not checked against the country. `DE12345678` would be accepted here, so the agent has to catch it.

## Smoke test

Start the server first. **The test resets the demo data** before and after.

```powershell
.venv\Scripts\python.exe tests\smoke_test.py
```

On macOS: `.venv/bin/python tests/smoke_test.py`. It creates the 15 customers that ACME saves, then checks the error cases and updates. Useful options:

- `--delay 1.5` waits between records, so you can watch them arrive in the UI
- `--keep` leaves the records in place at the end
- `--url http://<host IP>:8000` tests another machine
- `--data <folder>` if the ACME CSV files aren't found

## Settings

| Environment variable | Effect |
|---|---|
| `NIMBUS_PORT` | Port, default 8000 |
| `NIMBUS_DB` | Database file, default `data/nimbus.db` |
| `NIMBUS_LOG_POLLS=1` | Also log the web UI's own refresh every second. These are hidden by default so that real requests stay readable |
