"""Queue, outcomes and review against the simulated application."""

import json
import re
import sys
import time
from contextlib import contextmanager
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import httpx
import pytest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))

from apprentice.api import create_app
from apprentice.config import load_settings
from apprentice.guestlink import GuestLink
from apprentice.store import Store
from fake_guest import (
    COST_CENTRES,
    SUPPLIERS,
    W101,
    FakeGuest,
    free_port,
    ps_like,
    serve_in_thread,
    stop_server,
)

REPO = Path(__file__).resolve().parents[1]
TERMS = ["sofort netto", "14 Tage netto", "30 Tage netto", "14 Tage 2 % Skonto"]
VAT = ["20 % Normalsatz", "13 % ermäßigt", "10 % ermäßigt", "0 % steuerfrei"]


def _settings(tmp_path, **env):
    merged = {
        "APPRENTICE_VAR": str(tmp_path / "var"),
        "APPRENTICE_SKILLS": str(tmp_path / "skills"),
        "APPRENTICE_LLM": "off",
        "XAI_API_KEY": "",
        "APPRENTICE_PORT": "8765",
    }
    merged.update(env)
    return load_settings(root=tmp_path, environ=merged)


def _token(settings) -> str:
    return (settings.var / "guest_token").read_text(encoding="ascii").strip()


def _example() -> dict:
    return json.loads((REPO / "data" / "example_record.json").read_text(encoding="utf-8"))


def _canon(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, int):
        return str(value)
    text = str(value).strip()
    if text.endswith(".0") and text[:-2].lstrip("-").isdigit():
        return text[:-2]
    return text


def _format_amount(number: Decimal) -> str:
    quantized = abs(number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    whole, frac = f"{quantized:.2f}".split(".")
    pieces: list[str] = []
    while whole:
        pieces.append(whole[-3:])
        whole = whole[:-3]
    return ".".join(reversed(pieces)) + "," + frac


def _screen_amount(raw) -> str:
    if isinstance(raw, str):
        text = raw.strip().replace(" ", "")
        if not re.fullmatch(r"-?\d+(\.\d+)?", text):
            return str(raw).strip()
        number = Decimal(text)
    else:
        number = Decimal(str(raw))
    return _format_amount(number)


def _map_of(field: dict) -> dict | None:
    for step in field.get("transform") or []:
        if isinstance(step, dict) and step.get("op") == "map":
            return step.get("map") or {}
    return None


def _prepare(spec: dict, record: dict):
    fields = {
        field["name"]: field
        for field in spec.get("inputs") or []
        if isinstance(field, dict) and field.get("name")
    }
    ignored = set(spec.get("ignored_inputs") or [])
    values: dict = {}
    problems: list = []
    for name, raw in record.items():
        if name in ignored or name not in fields:
            continue
        field = fields[name]
        if name == "invoice_date":
            text = str(raw).strip()
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
                problems.append(
                    {
                        "field": "invoice_date",
                        "kind": "format",
                        "value": text,
                        "message": (
                            "'invoice_date' (BelDat): date "
                            f"'{text}' is not in the taught format YYYY-MM-DD."
                        ),
                    }
                )
                continue
            year, month, day = text.split("-")
            values[name] = f"{day}.{month}.{year}"
            continue
        if name == "payment_terms":
            table = _map_of(field) or {}
            key = str(raw).strip()
            if key not in table:
                known = ", ".join(str(item) for item in table) or "NET30"
                problems.append(
                    {
                        "field": "payment_terms",
                        "kind": "unmapped",
                        "value": key,
                        "options": list(field.get("options") or []),
                        "message": (
                            f"'{key}' has no known equivalent on the screen "
                            f"(known: {known})"
                        ),
                    }
                )
                continue
            values[name] = table[key]
            continue
        if name in ("net_amount", "gross_amount"):
            values[name] = _screen_amount(raw)
            continue
        table = _map_of(field)
        if table is not None and _canon(raw) in table:
            values[name] = table[_canon(raw)]
            continue
        if isinstance(raw, bool):
            values[name] = "true" if raw else "false"
        else:
            values[name] = str(raw).strip()
    return values, problems


def _schema(spec: dict) -> dict:
    required = []
    properties = {}
    for field in spec.get("inputs") or []:
        properties[field["name"]] = {"type": "string"}
        if field.get("required"):
            required.append(field["name"])
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def _compile(spec: dict) -> str:
    return f"# Compiled 2026-12-18T00:00:00Z\n# {spec.get('name', 'skill')}\nWrite-Output 'ok'\n"


def _book_spec() -> dict:
    def field(name, label, role="input", required=True, options=None, transform=None, kind="string"):
        item = {
            "name": name,
            "label": label,
            "type": kind,
            "role": role,
            "required": required,
            "transform": transform or [{"op": "text"}],
        }
        if options is not None:
            item["options"] = options
        return item

    return {
        "name": "book_invoice",
        "title": "Book an invoice",
        "description": "Enter one supplier invoice.",
        "created": "2026-12-18T12:00:00.000Z",
        "understanding": {"engine": "rules"},
        "ignored_inputs": ["currency"],
        "inputs": [
            field("supplier_no", "LiefNr"),
            field("supplier_name", "Name", role="check", required=False),
            field("invoice_no", "BelegNr"),
            field(
                "invoice_date",
                "BelDat",
                kind="date",
                transform=[{"op": "date", "in": "%Y-%m-%d", "out": "%d.%m.%Y"}],
            ),
            field(
                "net_amount",
                "Netto",
                kind="number",
                transform=[{"op": "decimal", "decimal": ",", "places": 2}],
            ),
            field(
                "vat_rate",
                "USt",
                options=VAT,
                transform=[{"op": "map", "map": {"20": VAT[0], "13": VAT[1], "10": VAT[2], "0": VAT[3]}}],
            ),
            field(
                "gross_amount",
                "Brutto",
                role="check",
                required=False,
                transform=[{"op": "decimal", "decimal": ",", "places": 2}],
            ),
            field(
                "payment_terms",
                "ZlgBed",
                options=TERMS,
                transform=[{"op": "map", "map": {"NET30": "30 Tage netto"}}],
            ),
            field("cost_center", "KSt"),
            field("iban", "IBAN"),
            field("payment_block", "Zlg.sperre", kind="boolean", required=False),
            field("description", "Text", required=False),
        ],
        "steps": [
            {"do": "press", "target": {"automation_id": "Command1"}, "label": "Neu F2"}
        ],
        "answers": [],
        "success": {"regex": r"^Beleg ([\d\-./]+) gebucht\.$"},
    }


def _write_skill(settings) -> None:
    folder = settings.skills / "book_invoice"
    folder.mkdir(parents=True, exist_ok=True)
    spec = _book_spec()
    (folder / "skill.json").write_text(
        json.dumps(spec, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (folder / "example.json").write_text(
        json.dumps(_example(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


@pytest.fixture
def area_b(monkeypatch):
    import apprentice.compiler as compiler
    import apprentice.transforms as transforms
    import apprentice.understand as understand

    monkeypatch.setattr(understand, "prepare", _prepare, raising=False)
    monkeypatch.setattr(understand, "json_schema", _schema, raising=False)
    monkeypatch.setattr(compiler, "compile_script", _compile, raising=False)
    monkeypatch.setattr(compiler, "ps_like", ps_like, raising=False)
    monkeypatch.setattr(transforms, "canon", _canon, raising=False)
    monkeypatch.setattr(
        transforms,
        "Unclear",
        type("Unclear", (Exception,), {}),
        raising=False,
    )


@contextmanager
def _running(tmp_path):
    settings = _settings(tmp_path)
    _write_skill(settings)
    app = create_app(
        settings,
        link=GuestLink(),
        store=Store(settings.database),
        ifconfig=lambda: "",
    )
    port = free_port()
    server = serve_in_thread(app, port)
    guest = FakeGuest(f"http://127.0.0.1:{port}", _token(settings))
    guest.start()
    client = httpx.Client(
        base_url=f"http://127.0.0.1:{port}",
        trust_env=False,
        timeout=60,
    )
    try:
        _wait_until(lambda: client.get("/api/state").json()["guest"]["connected"])
        yield client, guest, app, settings
    finally:
        client.close()
        guest.stop()
        guest.close()
        stop_server(server)


def _wait_until(ready, seconds: float = 5) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if ready():
            return
        time.sleep(0.05)
    raise AssertionError("The condition was not met in time.")


def _post_run(client, record, wait=True):
    response = client.post(
        "/api/skills/book_invoice/run",
        params={"wait": wait, "timeout": 30},
        json=record,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _settle(client, job_id: str, seconds: float = 30) -> dict:
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        last = client.get(f"/api/jobs/{job_id}").json()
        if last["status"] not in ("queued", "running"):
            return last
        time.sleep(0.05)
    raise AssertionError(last)


def _with_invoice(number: str, **changes) -> dict:
    record = dict(_example())
    record["invoice_no"] = number
    record.update(changes)
    return record


def test_example_record_is_booked(tmp_path, area_b):
    with _running(tmp_path) as (client, guest, _app, _settings_obj):
        job = _post_run(client, _example())
        assert job["status"] == "ok"
        assert job["reference"] == "2026-000001"
        assert job["screen_values"]["invoice_date"] == "03.12.2026"
        assert guest.max_out == 1


def test_bad_iban_is_rejected_by_the_app(tmp_path, area_b):
    record = _with_invoice("EN-88240", iban="AT483200000012345865")
    with _running(tmp_path) as (client, _guest, _app, _settings_obj):
        job = _post_run(client, record)
        assert job["status"] == "rejected"
        assert "E012" in job["message"]
        assert job["stage"] == "app"


def test_ambiguous_date_stops_before_the_app(tmp_path, area_b):
    record = _with_invoice("PD-2026-0431", invoice_date="03/12/2026")
    with _running(tmp_path) as (client, guest, _app, _settings_obj):
        job = _post_run(client, record)
        assert job["status"] == "needs_review"
        assert job["stage"] == "intake"
        assert "03/12/2026" in job["message"]
        assert "run_script" not in guest.seen_types


def test_unmapped_code_is_taught_once(tmp_path, area_b):
    first = _with_invoice("BS-1211", payment_terms="NET14")
    with _running(tmp_path) as (client, _guest, _app, settings):
        job = _post_run(client, first)
        assert job["status"] == "needs_review"
        problem = next(item for item in job["problems"] if item["kind"] == "unmapped")
        assert "14 Tage netto" in problem["options"]
        assert problem["message"] == (
            "'NET14' has no known equivalent on the screen (known: NET30)"
        )
        retried = client.post(
            f"/api/jobs/{job['id']}/retry",
            json={
                "mapping": {
                    "field": "payment_terms",
                    "code": "NET14",
                    "option": "14 Tage netto",
                }
            },
        )
        assert retried.status_code == 200, retried.text
        done = _settle(client, job["id"])
        assert done["status"] == "ok"
        assert done["attempts"] == 2
        second = _post_run(client, _with_invoice("BS-1212", payment_terms="NET14"))
        assert second["status"] == "ok"
        saved = json.loads(
            (settings.skills / "book_invoice" / "skill.json").read_text(encoding="utf-8")
        )
        terms = next(field for field in saved["inputs"] if field["name"] == "payment_terms")
        assert terms["transform"][0]["map"]["NET14"] == "14 Tage netto"


def test_large_amount_keeps_the_yes_answer(tmp_path, area_b):
    large = _with_invoice("AL-55090", net_amount=12500, gross_amount=15000)
    with _running(tmp_path) as (client, _guest, _app, settings):
        job = _post_run(client, large)
        assert job["status"] == "needs_review"
        assert job["data"]["buttons"] == ["Yes", "No"]
        answered = client.post(
            f"/api/jobs/{job['id']}/retry",
            json={"answer": {"question": W101, "press": "Yes", "always": True}},
        )
        assert answered.status_code == 200, answered.text
        done = _settle(client, job["id"])
        assert done["status"] == "ok"
        nxt = _post_run(
            client,
            _with_invoice("AL-55091", net_amount=12500, gross_amount=15000),
        )
        assert nxt["status"] == "ok"
        saved = json.loads(
            (settings.skills / "book_invoice" / "skill.json").read_text(encoding="utf-8")
        )
        assert saved["answers"][0]["press"] == "Yes"


def test_guest_error_pauses_until_retry_and_resume_clears(tmp_path, area_b):
    with _running(tmp_path) as (client, guest, app, _settings_obj):
        guest.fail_script = "The window was missing."
        job = _post_run(client, _with_invoice("RE-ERR-1"))
        assert job["status"] == "error"
        assert job["stage"] == "run"
        paused = client.get("/api/state").json()["paused"]
        assert paused == (
            f"job:{job['id']} The worker failed while entering a record; "
            "check the app, then resume."
        )
        retried = client.post(f"/api/jobs/{job['id']}/retry", json={})
        assert retried.status_code == 200, retried.text
        assert client.get("/api/state").json()["paused"] == ""
        assert _settle(client, job["id"])["status"] == "ok"

        guest.fail_script = "The window was missing."
        again = _post_run(client, _with_invoice("RE-ERR-2"))
        assert again["status"] == "error"
        assert client.get("/api/state").json()["paused"].startswith(f"job:{again['id']} ")
        resumed = client.post("/api/queue/resume")
        assert resumed.status_code == 200
        assert client.get("/api/state").json()["paused"] == ""
        assert app.state.core.paused == ""


def test_batch_and_one_record_share_one_queue(tmp_path, area_b):
    csv_bytes = (REPO / "data" / "invoices.csv").read_bytes()
    with _running(tmp_path) as (client, guest, _app, _settings_obj):
        posted = client.post(
            "/api/skills/book_invoice/batch",
            content=csv_bytes,
            headers={"Content-Type": "text/csv"},
        )
        assert posted.status_code == 200, posted.text
        body = posted.json()
        assert len(body["batch"]) == 8
        assert body["count"] == 16
        extra_posted = client.post(
            "/api/skills/book_invoice/run",
            params={"wait": False},
            json=_example(),
        )
        assert extra_posted.status_code == 200, extra_posted.text
        jobs = [_settle(client, item["id"]) for item in body["jobs"]]
        extra = _settle(client, extra_posted.json()["id"])
        assert extra["status"] == "ok"
        assert guest.max_out == 1
        assert [item["status"] for item in jobs] == [
            "ok",
            "ok",
            "ok",
            "ok",
            "ok",
            "ok",
            "ok",
            "rejected",
            "rejected",
            "rejected",
            "rejected",
            "needs_review",
            "needs_review",
            "needs_review",
            "needs_review",
            "needs_review",
        ]
        assert "E012" in jobs[7]["message"] and jobs[7]["stage"] == "app"
        assert "E002" in jobs[8]["message"]
        assert "E013" in jobs[9]["message"]
        assert "E015" in jobs[10]["message"]
        assert jobs[11]["stage"] == "intake"
        assert jobs[12]["stage"] == "intake"
        assert jobs[13]["data"]["field"] == "gross_amount"
        assert "600,00" in jobs[13]["message"] and "650,00" in jobs[13]["message"]
        assert jobs[14]["data"]["buttons"] == ["Yes", "No"]
        assert jobs[14]["data"]["declined_with"] == "No"
        assert jobs[15]["data"]["field"] == "supplier_name"
        assert "Elektro Novak KG" in jobs[15]["message"]
        assert "Holzbau Maier GmbH" in jobs[15]["message"]


def test_http_screen_guard_and_unknown_skill(tmp_path, area_b):
    settings = _settings(tmp_path)
    _write_skill(settings)
    app = create_app(
        settings,
        link=GuestLink(),
        store=Store(settings.database),
        ifconfig=lambda: "",
    )
    port = free_port()
    server = serve_in_thread(app, port)
    client = httpx.Client(
        base_url=f"http://127.0.0.1:{port}",
        trust_env=False,
        timeout=10,
    )
    try:
        queued = client.post(
            "/api/skills/book_invoice/run",
            params={"wait": False},
            json=_example(),
        )
        assert queued.status_code == 200, queued.text
        state = client.get("/api/state").json()
        assert "1 record waits in the queue" in state["screen"]
        assert "addresses" in state
        app.state.core.paused = "held"
        assert client.get("/api/state").json()["screen"] == ""
        app.state.core.paused = ""
        launch = client.post("/api/app/launch", json={"reset": True})
        assert launch.status_code == 409
        assert "1 record waits in the queue to be entered." in launch.json()["detail"]
        assert "The application was not started or reset" in launch.json()["detail"]
        missing = client.post(
            "/api/skills/not_a_skill/run",
            json=_example(),
        )
        assert missing.status_code == 404
        refused = client.put("/api/skills/book_invoice")
        assert refused.status_code == 405
    finally:
        client.close()
        stop_server(server)


def test_a_bad_batch_item_queues_nothing(tmp_path, area_b):
    settings = _settings(tmp_path)
    _write_skill(settings)
    app = create_app(
        settings,
        link=GuestLink(),
        store=Store(settings.database),
        ifconfig=lambda: "",
    )
    core = app.state.core
    rows = core.parse_csv("supplier_no;invoice_no\n4711;A-1\n\n4712;\n")
    assert rows == [
        {"supplier_no": "4711", "invoice_no": "A-1"},
        {"supplier_no": "4712"},
    ]
    with pytest.raises(Exception) as raised:
        core.parse_csv("supplier_no,invoice_no\n")
    assert "The batch is empty." in str(raised.value)
    with pytest.raises(Exception) as bad:
        core.submit_batch("book_invoice", [_example(), "not a record", _example()])
    assert "A record is a JSON object" in str(bad.value)
    assert core.store.counts().get("queued", 0) == 0
    # The supplier table and cost centres are part of the simulation the batch relies on.
    assert SUPPLIERS["4799"][1] is True
    assert "3100" in COST_CENTRES


def test_real_prepare_accepts_the_example_when_it_exists():
    import apprentice.understand as understand

    prepare = getattr(understand, "prepare", None)
    if not callable(prepare):
        pytest.skip("understand.prepare is not written yet")
    example = _example()
    values, problems = prepare(_book_spec(), example)
    assert not problems
    assert values["invoice_date"] == "03.12.2026"
