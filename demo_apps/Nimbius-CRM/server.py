"""Nimbus CRM: a fictional SaaS CRM used as a demo target. Run with `python server.py`."""

import json
import os
import re
import socket
import sqlite3
import sys
import threading
import time
from contextlib import asynccontextmanager, closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal

import fastapi_offline
import uvicorn
from fastapi import Body, Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import APIKeyHeader
from fastapi.staticfiles import StaticFiles
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    ValidationError,
)

API_KEY = "demo-key-123"
PORT = int(os.environ.get("NIMBUS_PORT", "8000"))
ROOT = Path(__file__).parent
DB_PATH = Path(os.environ.get("NIMBUS_DB", ROOT / "data" / "nimbus.db"))
# The web UI polls once a second. Those polls are left out of the console log so the
# interesting requests stay visible; set NIMBUS_LOG_POLLS=1 to print them too.
LOG_POLLS = os.environ.get("NIMBUS_LOG_POLLS") == "1"

ISO_COUNTRIES = frozenset(
    """AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR
    BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC
    EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK
    HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB
    LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ
    NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU
    RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN
    TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW""".split()
)


# ---------------------------------------------------------------- field types


def normalize_vat(value):
    return re.sub(r"[\s.\-]", "", value).upper() if isinstance(value, str) else value


def check_country(value: str) -> str:
    if value not in ISO_COUNTRIES:
        hint = " (use GB for the United Kingdom)" if value == "UK" else ""
        raise ValueError(f"'{value}' is not an ISO 3166-1 alpha-2 country code{hint}")
    return value


def require_iso_date(value):
    # Pydantic alone would also accept timestamps; the API contract is YYYY-MM-DD only.
    if isinstance(value, str) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value, re.ASCII):
        raise ValueError("must be an ISO 8601 date in the form YYYY-MM-DD")
    if not isinstance(value, (str, date)):
        raise ValueError("must be a string in the form YYYY-MM-DD")
    return value


def not_in_future(value: date) -> date:
    if value > date.today():
        raise ValueError("must not be in the future")
    return value


def blank_to_none(value):
    return None if isinstance(value, str) and not value.strip() else value


def text(max_length: int):
    return StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)


LegalName = Annotated[str, text(120)]
ShortText = Annotated[str, text(120)]
PostalCode = Annotated[str, text(16)]
Email = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$"),
    Field(json_schema_extra={"format": "email"}),
]
VatId = Annotated[str, BeforeValidator(normalize_vat), StringConstraints(pattern=r"^[A-Z0-9]{4,20}$")]
CountryCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$"), AfterValidator(check_country)]
TermsDays = Literal[0, 14, 30, 60]
Amount = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
Currency = Literal["EUR", "USD", "GBP"]
PastDate = Annotated[date, BeforeValidator(require_iso_date), AfterValidator(not_in_future)]
Delivery = Literal["email", "post"]
Optional_ = BeforeValidator(blank_to_none)

D = {
    "legalName": "Registered legal name of the company, including its legal form (GmbH, B.V., Ltd, ...).",
    "department": "Department or division inside the company that this account belongs to, e.g. Purchasing. "
    "Omit it, or send null, if there is none.",
    "vatId": "VAT identification number (tax ID) including its country prefix. Any mix of spaces, dots, dashes "
    "and lowercase is accepted on input; it is stored and returned normalized: uppercase, without spaces, "
    "dots or dashes. Must be unique across all accounts, otherwise the API answers 409.",
    "countryCode": "Country of the registered office as an uppercase ISO 3166-1 alpha-2 code, e.g. AT Austria, "
    "BE Belgium, CZ Czechia, DE Germany, DK Denmark, ES Spain, FR France, GB United Kingdom, IE Ireland, "
    "IT Italy, NL Netherlands, PL Poland, SE Sweden. Country names are not accepted.",
    "address": "Registered postal address. The country is given separately in `countryCode`.",
    "street": "Street name and house number on one line.",
    "postalCode": "Postal code / ZIP, as written locally. A string, so leading zeros and letters are kept.",
    "city": "City or town, without the postal code.",
    "primaryContact": "The main person to talk to at this company.",
    "contactName": "Full name of the contact person.",
    "contactEmail": "E-mail address of the contact person. Omit it, or send null, if unknown.",
    "paymentTermsDays": "Payment terms: the number of days the customer has to pay an invoice. "
    "0 = payment in advance (prepaid), 14 = net 14 days, 30 = net 30 days, 60 = net 60 days. "
    "No other values are allowed.",
    "creditLimit": "Maximum open balance granted to the customer.",
    "amount": "Credit limit in whole currency units (not cents). 0 = no credit, typical for prepaid customers.",
    "currency": "ISO 4217 currency of the amount: EUR euro, USD US dollar, GBP pound sterling.",
    "customerSince": "Date the business relationship started, ISO 8601 YYYY-MM-DD. Must not be in the future. "
    "This is not the date the record was created; see `createdAt` for that.",
    "invoiceDelivery": "How invoices are sent. email = as a PDF by e-mail, post = printed, by postal mail.",
    "taxExempt": "true if the customer is exempt from VAT / sales tax, otherwise false.",
    "externalRefs": "Identifiers of the same customer in other systems. Used to trace records across systems.",
    "erpId": "Customer number assigned by the ERP or accounting system, as a string.",
    "sourceRef": "Reference of the record in the file or system it was imported from, e.g. the row ID of a CSV.",
}


# ---------------------------------------------------------------- models

EXAMPLE = {
    "legalName": "Musterfeld Optik GmbH",
    "department": "Purchasing",
    "vatId": "DE 811 907 543",
    "countryCode": "DE",
    "address": {"street": "Lindenallee 24", "postalCode": "04109", "city": "Leipzig"},
    "primaryContact": {"name": "Anna Berger", "email": "a.berger@musterfeld-optik.example"},
    "paymentTermsDays": 30,
    "creditLimit": {"amount": 12500, "currency": "EUR"},
    "customerSince": "2020-04-01",
    "invoiceDelivery": "email",
    "taxExempt": False,
    "externalRefs": {"erpId": "20871", "sourceRef": "IMPORT-0042"},
}
EXAMPLE_STORED = {
    "id": "ACC-000106",
    **EXAMPLE,
    "vatId": "DE811907543",
    "createdAt": "2026-12-18T09:30:00.000Z",
    "source": "api",
}


class Strict(BaseModel):
    # Unknown fields are rejected, so a misspelled field name never gets silently lost.
    model_config = ConfigDict(extra="forbid")


class Address(Strict):
    street: ShortText = Field(description=D["street"], examples=["Lindenallee 24"])
    postalCode: PostalCode = Field(description=D["postalCode"], examples=["04109"])
    city: ShortText = Field(description=D["city"], examples=["Leipzig"])


class PrimaryContact(Strict):
    name: ShortText = Field(description=D["contactName"], examples=["Anna Berger"])
    email: Annotated[Email | None, Optional_] = Field(
        None, description=D["contactEmail"], examples=["a.berger@musterfeld-optik.example"]
    )


class CreditLimit(Strict):
    amount: Amount = Field(description=D["amount"], examples=[12500])
    currency: Currency = Field(description=D["currency"], examples=["EUR"])


class ExternalRefs(Strict):
    erpId: Annotated[ShortText | None, Optional_] = Field(None, description=D["erpId"], examples=["20871"])
    sourceRef: Annotated[ShortText | None, Optional_] = Field(
        None, description=D["sourceRef"], examples=["IMPORT-0042"]
    )


class AccountCreate(Strict):
    """Everything needed to create an account. `id`, `createdAt` and `source` are set by the server."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [EXAMPLE]})

    legalName: LegalName = Field(description=D["legalName"], examples=["Musterfeld Optik GmbH"])
    department: Annotated[ShortText | None, Optional_] = Field(
        None, description=D["department"], examples=["Purchasing"]
    )
    vatId: VatId = Field(description=D["vatId"], examples=["DE811907543"])
    countryCode: CountryCode = Field(description=D["countryCode"], examples=["DE"])
    address: Address = Field(description=D["address"])
    primaryContact: PrimaryContact = Field(description=D["primaryContact"])
    paymentTermsDays: TermsDays = Field(description=D["paymentTermsDays"], examples=[30])
    creditLimit: CreditLimit = Field(description=D["creditLimit"])
    customerSince: PastDate = Field(description=D["customerSince"], examples=["2020-04-01"])
    invoiceDelivery: Delivery = Field(description=D["invoiceDelivery"], examples=["email"])
    taxExempt: StrictBool = Field(False, description=D["taxExempt"], examples=[False])
    externalRefs: ExternalRefs = Field(default_factory=ExternalRefs, description=D["externalRefs"])


class Account(AccountCreate):
    """An account as stored in Nimbus CRM."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [EXAMPLE_STORED]})

    id: str = Field(description="Account ID, generated by the server.", examples=["ACC-000106"])
    createdAt: str = Field(
        description="Server time at which the record was created, ISO 8601 in UTC.",
        examples=["2026-12-18T09:30:00.000Z"],
        json_schema_extra={"format": "date-time"},
    )
    source: Literal["api", "ui"] = Field(
        description="How the record was created. api = through this REST API, ui = entered by a person in the "
        "web app. Set by the server.",
        examples=["api"],
    )


class AddressUpdate(Strict):
    street: ShortText | None = Field(None, description=D["street"])
    postalCode: PostalCode | None = Field(None, description=D["postalCode"])
    city: ShortText | None = Field(None, description=D["city"])


class PrimaryContactUpdate(Strict):
    name: ShortText | None = Field(None, description=D["contactName"])
    email: Annotated[Email | None, Optional_] = Field(None, description=D["contactEmail"])


class CreditLimitUpdate(Strict):
    amount: Amount | None = Field(None, description=D["amount"])
    currency: Currency | None = Field(None, description=D["currency"])


class AccountUpdate(Strict):
    """Fields to change. Omitted fields keep their value, also inside nested objects."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"paymentTermsDays": 60, "creditLimit": {"amount": 20000}}]},
    )

    legalName: LegalName | None = Field(None, description=D["legalName"])
    department: Annotated[ShortText | None, Optional_] = Field(None, description=D["department"])
    vatId: VatId | None = Field(None, description=D["vatId"])
    countryCode: CountryCode | None = Field(None, description=D["countryCode"])
    address: AddressUpdate | None = Field(None, description=D["address"])
    primaryContact: PrimaryContactUpdate | None = Field(None, description=D["primaryContact"])
    paymentTermsDays: TermsDays | None = Field(None, description=D["paymentTermsDays"])
    creditLimit: CreditLimitUpdate | None = Field(None, description=D["creditLimit"])
    customerSince: PastDate | None = Field(None, description=D["customerSince"])
    invoiceDelivery: Delivery | None = Field(None, description=D["invoiceDelivery"])
    taxExempt: StrictBool | None = Field(None, description=D["taxExempt"])
    externalRefs: ExternalRefs | None = Field(None, description=D["externalRefs"])


class ErrorBody(BaseModel):
    error: str = Field(description="Machine-readable error code.", examples=["not_found"])
    message: str = Field(description="Human-readable explanation.", examples=["No account with ID ACC-999999."])


class DuplicateVatError(BaseModel):
    error: Literal["duplicate_vat"] = Field(description="Always `duplicate_vat`.")
    message: str = Field(
        description="Human-readable explanation.",
        examples=["VAT ID DE811907543 already belongs to Musterfeld Optik GmbH (ACC-000106)."],
    )
    existingAccountId: str = Field(
        description="ID of the account that already uses this VAT ID.", examples=["ACC-000106"]
    )


class Health(BaseModel):
    status: Literal["ok"] = Field(description="Always `ok` while the service is running.")


class ResetResult(BaseModel):
    status: Literal["reset"] = Field(description="Always `reset`.")
    accounts: int = Field(description="Number of accounts after the reset.", examples=[5])


# ---------------------------------------------------------------- storage


class ApiError(Exception):
    def __init__(self, status: int, error: str, message: str, **extra):
        self.status = status
        self.body = {"error": error, "message": message, **extra}


def seed(age, name, dept, vat, country, address, contact, terms, credit, since, delivery, erp=None, exempt=False):
    """One seed account: (age, document)."""
    street, postal, city = address
    person, email = contact
    amount, currency = credit
    return age, {
        "legalName": name,
        "department": dept,
        "vatId": vat,
        "countryCode": country,
        "address": {"street": street, "postalCode": postal, "city": city},
        "primaryContact": {"name": person, "email": email},
        "paymentTermsDays": terms,
        "creditLimit": {"amount": amount, "currency": currency},
        "customerSince": since,
        "invoiceDelivery": delivery,
        "taxExempt": exempt,
        "externalRefs": {"erpId": erp},
    }


# Oldest first. All VAT IDs are made up and do not occur in the ACME demo CSV.
SEEDS = [
    seed(timedelta(days=41), "Silberbach Akustik GmbH", "Purchasing", "ATU68402915", "AT",
         ("Mariahilfer Zeile 18", "1060", "Wien"), ("Lena Gruber", "l.gruber@silberbach-akustik.example"),
         30, (18000, "EUR"), "2019-02-11", "email", "10361"),
    seed(timedelta(days=27), "Harbour & Finch Ltd", "Operations", "GB736204918", "GB",
         ("27 Quayside Road", "BS1 6XN", "Bristol"), ("Oliver Finch", "o.finch@harbour-finch.example"),
         14, (12500, "GBP"), "2021-09-06", "email"),
    seed(timedelta(days=12), "Tessuti Bellandi S.r.l.", None, "IT06719340285", "IT",
         ("Via dei Lanaioli 8", "59100", "Prato"), ("Giulia Bellandi", "g.bellandi@tessuti-bellandi.example"),
         60, (32000, "EUR"), "2016-05-23", "post", "10387"),
    seed(timedelta(days=6), "Zonnehof Kwekerijen B.V.", "Logistics", "NL862940175B01", "NL",
         ("Tulpenlaan 41", "2161 KD", "Lisse"), ("Daan Vermeer", "d.vermeer@zonnehof-kwekerijen.example"),
         30, (21000, "EUR"), "2022-01-17", "email"),
    seed(timedelta(days=2), "Nordlys Design ApS", None, "DK40719283", "DK",
         ("Vestergade 12", "8000", "Aarhus C"), ("Freja Holm", "f.holm@nordlys-design.example"),
         0, (0, "EUR"), "2024-08-30", "email", "10402"),
]  # fmt: skip

write_lock = threading.Lock()


def connect():
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    return closing(db)


def timestamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def insert(db, account: AccountCreate, source: str, created_at: str) -> int:
    return db.execute(
        "INSERT INTO accounts (vat_id, source, created_at, doc) VALUES (?, ?, ?, ?)",
        (account.vatId, source, created_at, account.model_dump_json()),
    ).lastrowid


def reset_db():
    with write_lock, connect() as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DROP TABLE IF EXISTS accounts")
        db.execute(
            """CREATE TABLE accounts (
                 seq INTEGER PRIMARY KEY AUTOINCREMENT, vat_id TEXT NOT NULL UNIQUE,
                 source TEXT NOT NULL, created_at TEXT NOT NULL, doc TEXT NOT NULL)"""
        )
        db.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('accounts', 100)")
        now = datetime.now(timezone.utc)
        for age, doc in SEEDS:
            insert(db, AccountCreate.model_validate(doc), "ui", timestamp(now - age))


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as db:
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'accounts'").fetchone()
    if not exists:
        reset_db()


def to_account(row) -> dict:
    return {
        "id": f"ACC-{row['seq']:06d}",
        **json.loads(row["doc"]),
        "createdAt": row["created_at"],
        "source": row["source"],
    }


def find(db, account_id: str) -> dict:
    match = re.fullmatch(r"ACC-(\d{6,12})", account_id, re.ASCII)
    row = match and db.execute("SELECT * FROM accounts WHERE seq = ?", (int(match[1]),)).fetchone()
    if not row:
        raise ApiError(404, "not_found", f"No account with ID {account_id}.")
    return to_account(row)


def duplicate_vat(db, vat_id: str) -> ApiError:
    owner = to_account(db.execute("SELECT * FROM accounts WHERE vat_id = ?", (vat_id,)).fetchone())
    return ApiError(
        409,
        "duplicate_vat",
        f"VAT ID {vat_id} already belongs to {owner['legalName']} ({owner['id']}).",
        existingAccountId=owner["id"],
    )


# ---------------------------------------------------------------- app


def lan_addresses() -> list[str]:
    found = set()
    try:
        found.update(info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    try:  # A UDP connect sends nothing; it only reveals which interface would be used.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            found.add(s.getsockname()[0])
    except OSError:
        pass
    return sorted(ip for ip in found if not ip.startswith(("127.", "169.254.")))


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    print(f"\n  Nimbus CRM      http://localhost:{PORT}")
    print(f"  API docs        http://localhost:{PORT}/docs")
    for ip in lan_addresses():
        print(f"  Other machines  http://{ip}:{PORT}")
    print(f"  API key         {API_KEY}\n\n  Ctrl+C to stop\n", flush=True)
    yield


app = FastAPI(
    title="Nimbus CRM API",
    version="1.0.0",
    description="""Manage customer accounts in Nimbus CRM.

**Authentication:** send your API key in the `X-API-Key` header with every request.
Only `GET /api/health` works without it.

**Creating an account:** `POST /api/accounts` with a JSON body. The server sets `id`, `createdAt` and
`source`. Field names are case-sensitive, and unknown fields are rejected.

**Errors:**

| Status | Meaning | What to do |
|---|---|---|
| 401 | API key missing or wrong | Send a valid `X-API-Key` header |
| 404 | No account with this ID | Check the ID |
| 409 | Another account already has this VAT ID | Look at `existingAccountId`; update that account or skip the record |
| 422 | A field is missing or invalid | Read `detail`: `loc` names the field, `msg` explains the problem |
""",
    openapi_tags=[
        {"name": "Accounts", "description": "Companies you do business with (customers)."},
        {"name": "System", "description": "Health check and demo administration."},
    ],
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan,
)


@app.exception_handler(ApiError)
async def on_api_error(request: Request, exc: ApiError):
    request.state.note = exc.body["error"] + (f" {v}" if (v := exc.body.get("existingAccountId")) else "")
    return JSONResponse(exc.body, exc.status)


@app.exception_handler(RequestValidationError)
async def on_validation_error(request: Request, exc: RequestValidationError):
    detail = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    request.state.note = "; ".join(f"{'.'.join(map(str, e['loc'][1:]))}: {e['msg']}" for e in detail[:3])
    return JSONResponse({"detail": detail}, 422)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        is_poll = request.method == "GET" and "x-nimbus-poll" in request.headers
        if LOG_POLLS or status >= 400 or not is_poll:
            url = request.url.path + (f"?{request.url.query}" if request.url.query else "")
            ms = (time.perf_counter() - started) * 1000
            client = request.client.host if request.client else "-"
            note = " ".join(str(getattr(request.state, "note", "")).split())
            print(
                f"{datetime.now():%H:%M:%S}  {request.method:<5} {url:<26} {status}  {ms:>4.0f} ms  {client:<15} {note}".rstrip(),
                flush=True,
            )


api_key_header = APIKeyHeader(
    name="X-API-Key", scheme_name="ApiKeyAuth", description="Your Nimbus CRM API key.", auto_error=False
)


def require_key(key: Annotated[str | None, Depends(api_key_header)]):
    if key != API_KEY:
        raise ApiError(401, "unauthorized", "Missing or invalid API key. Send it in the X-API-Key header.")


AUTH = [Depends(require_key)]
R401 = {401: {"model": ErrorBody, "description": "The API key is missing or wrong."}}
R404 = {404: {"model": ErrorBody, "description": "There is no account with this ID."}}
R409 = {409: {"model": DuplicateVatError, "description": "Another account already has this VAT ID."}}


@app.get("/api/accounts", tags=["Accounts"], operation_id="listAccounts", summary="List accounts",
         response_description="Matching accounts, newest first.", dependencies=AUTH, responses=R401)  # fmt: skip
def list_accounts(
    q: Annotated[
        str | None,
        Query(description="Case-insensitive search in legal name, department, VAT ID, city, contact, account ID "
              "and external references.", examples=["optik"]),
    ] = None,
    countryCode: Annotated[
        str | None, Query(description="Only accounts in this country (ISO 3166-1 alpha-2).", examples=["DE"])
    ] = None,
) -> list[Account]:
    """Returns all accounts, newest first. Use `q` and `countryCode` to narrow the list."""
    with connect() as db:
        accounts = [to_account(r) for r in db.execute("SELECT * FROM accounts ORDER BY seq DESC")]
    if countryCode:
        accounts = [a for a in accounts if a["countryCode"] == countryCode.strip().upper()]
    if q and q.strip():
        needle, vat = q.strip().casefold(), normalize_vat(q)

        def matches(a):
            fields = (a["legalName"], a["department"], a["address"]["city"], a["id"],
                      *a["primaryContact"].values(), *a["externalRefs"].values())  # fmt: skip
            return (vat and vat in a["vatId"]) or any(needle in f.casefold() for f in fields if f)

        accounts = [a for a in accounts if matches(a)]
    return accounts


@app.get("/api/accounts/{id}", tags=["Accounts"], operation_id="getAccount", summary="Get one account",
         response_description="The account.", dependencies=AUTH, responses=R401 | R404)  # fmt: skip
def get_account(id: str) -> Account:
    """Returns a single account by its ID, e.g. `ACC-000106`."""
    with connect() as db:
        return find(db, id)


@app.post("/api/accounts", tags=["Accounts"], operation_id="createAccount", summary="Create an account",
          status_code=201, response_description="The created account, including its generated ID.",
          dependencies=AUTH, responses=R401 | R409)  # fmt: skip
def create_account(
    request: Request,
    account: Annotated[
        AccountCreate,
        Body(openapi_examples={
            "full": {"summary": "All fields", "value": EXAMPLE},
            "minimal": {
                "summary": "Required fields only (prepaid customer)",
                "value": {k: v for k, v in EXAMPLE.items() if k not in ("department", "taxExempt", "externalRefs")}
                | {"primaryContact": {"name": "Anna Berger"}, "paymentTermsDays": 0,
                   "creditLimit": {"amount": 0, "currency": "EUR"}, "invoiceDelivery": "post"},
            },
        }),
    ],
) -> Account:  # fmt: skip
    """Creates one customer account.

    The VAT ID must be unique. If it is already in use, nothing is created and the response is
    409 with the ID of the existing account."""
    with write_lock, connect() as db:
        try:
            with db:
                seq = insert(db, account, "api", timestamp(datetime.now(timezone.utc)))
        except sqlite3.IntegrityError:
            raise duplicate_vat(db, account.vatId) from None
        created = find(db, f"ACC-{seq:06d}")
    request.state.note = f"{created['id']} {created['legalName']}"
    return created


@app.patch("/api/accounts/{id}", tags=["Accounts"], operation_id="updateAccount", summary="Update an account",
           response_description="The account after the change.", dependencies=AUTH,
           responses=R401 | R404 | R409)  # fmt: skip
def update_account(request: Request, id: str, changes: AccountUpdate) -> Account:
    """Changes only the fields you send; everything else stays as it is, also inside nested objects.

    Send null to clear an optional field (`department`, `primaryContact.email`, `externalRefs.erpId`,
    `externalRefs.sourceRef`). Null is not allowed for any other field."""
    patch = changes.model_dump(exclude_unset=True, mode="json")
    with write_lock, connect() as db:
        current = find(db, id)
        merged = {k: current[k] for k in AccountCreate.model_fields}
        for key, value in patch.items():
            merged[key] = {**merged[key], **value} if isinstance(value, dict) else value
        try:
            account = AccountCreate.model_validate(merged)
        except ValidationError as exc:
            raise RequestValidationError([{**e, "loc": ("body", *e["loc"])} for e in exc.errors()]) from None
        try:
            with db:
                db.execute("UPDATE accounts SET vat_id = ?, doc = ? WHERE seq = ?",
                           (account.vatId, account.model_dump_json(), int(id[4:])))  # fmt: skip
        except sqlite3.IntegrityError:
            raise duplicate_vat(db, account.vatId) from None
        updated = find(db, id)
    request.state.note = f"{id} {updated['legalName']}"
    return updated


@app.get("/api/health", tags=["System"], operation_id="getHealth", summary="Health check",
         response_description="The service is running.")  # fmt: skip
def health() -> Health:
    """Tells you whether the service is up. No API key needed."""
    return Health(status="ok")


@app.post("/api/admin/reset", tags=["System"], operation_id="resetDemoData", summary="Reset demo data",
          response_description="The demo data was restored.", dependencies=AUTH, responses=R401)  # fmt: skip
def reset() -> ResetResult:
    """**Deletes every account** and restores the 5 original demo accounts. Not part of normal use."""
    reset_db()
    return ResetResult(status="reset", accounts=len(SEEDS))


# ---------------------------------------------------------------- web pages


@app.get("/", include_in_schema=False)
def index():
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(page.replace("__API_KEY__", API_KEY), headers={"Cache-Control": "no-store"})


@app.get("/favicon.svg", include_in_schema=False)
@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response((ROOT / "static" / "logo.svg").read_bytes(), media_type="image/svg+xml")


# Swagger UI is served from the installed package, not a CDN, so /docs works offline.
app.mount("/docs-assets", StaticFiles(directory=Path(fastapi_offline.__file__).parent / "static"), name="docs-assets")


@app.get("/docs", include_in_schema=False)
def docs():
    return get_swagger_ui_html(
        openapi_url="/openapi.json",
        title="Nimbus CRM API",
        swagger_js_url="/docs-assets/swagger-ui-bundle.js",
        swagger_css_url="/docs-assets/swagger-ui.css",
        swagger_favicon_url="/favicon.svg",
        swagger_ui_parameters={"persistAuthorization": True, "defaultModelsExpandDepth": 0},
    )


def open_sockets() -> list[socket.socket]:
    """Listens on all IPv4 addresses, plus IPv6 loopback.

    Windows tries IPv6 first for "localhost" and needs about 2 seconds to fall back to IPv4,
    which would slow down every single API call from a local client."""
    sockets = []
    for family, host in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::1")):
        try:
            sock = socket.socket(family, socket.SOCK_STREAM)
            if os.name != "nt":  # on Windows this option would allow two servers on one port
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, PORT))
        except OSError as error:
            if family == socket.AF_INET:
                sys.exit(f"Can't listen on port {PORT}: {error.strerror}. Is Nimbus CRM already running?")
            continue  # IPv6 is optional
        sock.listen(128)
        sockets.append(sock)
    return sockets


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    config = uvicorn.Config(app, log_level="warning", access_log=False, timeout_graceful_shutdown=2)
    uvicorn.Server(config).run(sockets=open_sockets())
