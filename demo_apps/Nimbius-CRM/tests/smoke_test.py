"""Smoke test against a running server. Standard library only.

    python tests/smoke_test.py [--url http://localhost:8000] [--delay 0.6] [--data PATH] [--keep]

It RESETS the demo data before and after the run (--keep skips the final reset).
"""

import argparse
import csv
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API_KEY = "demo-key-123"
PARENT = Path(__file__).resolve().parents[2]
DATA_DIRS = [PARENT / "ACME2003" / "data", PARENT / "ACME2003" / "ACME2003" / "data"]

COUNTRY_NAMES = {"Holland": "NL"}
TERMS = {"prepaid": 0, "14 days": 14, "30 days": 30, "60 days": 60}

failures = 0


def check(label, actual, expected):
    global failures
    ok = actual == expected
    failures += not ok
    print(f"  {'ok  ' if ok else 'FAIL'}  {label}" + ("" if ok else f": expected {expected!r}, got {actual!r}"))
    return ok


def call(method, path, body=None, key=API_KEY):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["X-API-Key"] = key
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(args.url + path, data, headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def to_account(row, erp_id):
    """Hand-written mapping from the acquired-customers CSV to a Nimbus account."""
    return {
        "legalName": row["Company"],
        "department": row["Department"] or None,
        "vatId": row["VAT No"],
        "countryCode": COUNTRY_NAMES.get(row["Country"], row["Country"]),
        "address": {"street": row["Street"], "postalCode": row["Postcode"], "city": row["City"]},
        "primaryContact": {"name": row["Contact Name"], "email": row["Contact Email"] or None},
        "paymentTermsDays": TERMS[row["Terms"]],
        "creditLimit": {"amount": float(row["Credit Limit"]), "currency": "EUR"},
        "customerSince": row["Since"],
        "invoiceDelivery": row["Invoice By"],
        "taxExempt": row["Tax Exempt"] == "yes",
        "externalRefs": {"erpId": erp_id, "sourceRef": row["CustomerRef"]},
    }


def read_csv(name):
    with open(args.data / name, encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def run():
    erp_ids = {
        row["CustomerRef"]: row["Expected Cust. No."]
        for row in read_csv("expected_results.csv")
        if row["Expected outcome"].startswith("SAVED")
    }
    source = read_csv("acquired_customers.csv")
    payloads = [to_account(row, erp_ids[row["CustomerRef"]]) for row in source if row["CustomerRef"] in erp_ids]

    print("Reset")
    check("reset returns 200", call("POST", "/api/admin/reset")[0], 200)
    seeds = call("GET", "/api/accounts")[1]
    check("5 seed accounts", len(seeds), 5)
    csv_vats = {"".join(c for c in row["VAT No"] if c not in " .-").upper() for row in source}
    check("seed VAT IDs don't overlap with the CSV", csv_vats & {a["vatId"] for a in seeds}, set())

    print("Create the saved customers")
    check("15 rows to send", len(payloads), 15)
    created = []
    for payload in payloads:
        status, body = call("POST", "/api/accounts", payload)
        if check(f"201  {payload['legalName']}", status, 201):
            created.append(body)
            # Everything comes back as sent, apart from the normalized VAT ID.
            echoed = {k: body[k] for k in payload} | {"vatId": payload["vatId"]}
            if echoed != payload or body["vatId"] != payload["vatId"].replace(" ", "") or body["source"] != "api":
                check("     stored correctly", body, payload)
        else:
            print(f"        {body}")
        time.sleep(args.delay)
    if len(created) != 15:
        return
    listed = call("GET", "/api/accounts")[1]
    check("list has 20 accounts, newest first", [a["id"] for a in listed][:15], [a["id"] for a in created][::-1])
    check("total is 20", len(listed), 20)
    check("filter by country", {a["countryCode"] for a in call("GET", "/api/accounts?countryCode=NL")[1]}, {"NL"})
    check("search is case-insensitive", [a["legalName"] for a in call("GET", "/api/accounts?q=DVO%C5%98%C3%81K")[1]],
          ["Dvořák Strojírny s.r.o."])  # fmt: skip

    print("Errors")
    first = payloads[0]
    status, body = call("POST", "/api/accounts", first | {"vatId": "de-314.852.097"})
    check("409 for a duplicate VAT ID in another notation", (status, body.get("error")), (409, "duplicate_vat"))
    check("409 names the existing account", body.get("existingAccountId"), created[0]["id"])
    bad = {
        "missing fields": {"legalName": "Incomplete Ltd"},
        "country name": first | {"vatId": "DE1000001", "countryCode": "Holland"},
        "45 day terms": first | {"vatId": "DE1000001", "paymentTermsDays": 45},
        "non-ISO date": first | {"vatId": "DE1000001", "customerSince": "03/04/2021"},
        "future date": first | {"vatId": "DE1000001", "customerSince": "2999-01-01"},
        "negative credit limit": first | {"vatId": "DE1000001", "creditLimit": {"amount": -1, "currency": "EUR"}},
        "invalid e-mail": first | {"vatId": "DE1000001", "primaryContact": {"name": "A", "email": "nope"}},
        "unknown field": first | {"vatId": "DE1000001", "companyName": "X"},
    }
    for label, payload in bad.items():
        check(f"422 for {label}", call("POST", "/api/accounts", payload)[0], 422)
    for method, path in [("GET", "/api/accounts"), ("POST", "/api/accounts"), ("POST", "/api/admin/reset")]:
        check(f"401 without key: {method} {path}", call(method, path, first if method == "POST" else None, key=None)[0], 401)
    check("401 with a wrong key", call("GET", "/api/accounts", key="nope")[0], 401)
    check("404 for an unknown ID", call("GET", "/api/accounts/ACC-999999")[0], 404)
    check("health needs no key", call("GET", "/api/health", key=None), (200, {"status": "ok"}))
    check("nothing was created by failed requests", len(call("GET", "/api/accounts")[1]), 20)

    print("Update")
    path = f"/api/accounts/{created[0]['id']}"
    status, body = call("PATCH", path, {"paymentTermsDays": 60, "creditLimit": {"amount": 1}, "department": None})
    expected = created[0] | {"paymentTermsDays": 60, "creditLimit": {"amount": 1, "currency": "EUR"}, "department": None}
    check("PATCH changes only the given fields", (status, body), (200, expected))
    check("GET returns the change", call("GET", path), (200, expected))
    check("PATCH to a used VAT ID gives 409", call("PATCH", path, {"vatId": created[1]["vatId"]})[0], 409)
    check("PATCH null on a required field gives 422", call("PATCH", path, {"legalName": None})[0], 422)
    check("PATCH on an unknown ID gives 404", call("PATCH", "/api/accounts/ACC-999999", {"department": "x"})[0], 404)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds between creates, to watch the UI")
    parser.add_argument("--data", type=Path, help="folder with the two ACME CSV files")
    parser.add_argument("--keep", action="store_true", help="keep the created accounts")
    args = parser.parse_args()
    args.data = args.data or next((d for d in DATA_DIRS if (d / "acquired_customers.csv").exists()), None)
    if not args.data:
        sys.exit("ACME data not found. Pass its folder with --data.")
    try:
        run()
        if not args.keep:
            print("Final reset")
            call("POST", "/api/admin/reset")
            check("back to 5 accounts", len(call("GET", "/api/accounts")[1]), 5)
    except urllib.error.URLError as error:
        sys.exit(f"Can't reach {args.url}: {error.reason}. Is the server running?")
    print(f"\n{failures} check(s) FAILED" if failures else "\nAll checks passed")
    sys.exit(bool(failures))
