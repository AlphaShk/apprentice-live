"""Rules with evidence, words, the screen, and the per-skill OpenAPI document."""

import asyncio
import json
import sys
import time
from pathlib import Path

import httpx
import pytest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))

from apprentice import understand
from apprentice.api import create_app
from apprentice.config import load_settings
from apprentice.guestlink import GuestLink
from apprentice.service import Apprentice
from apprentice.store import Store
from fake_guest import HIDDEN_CONTROL, FakeGuest, free_port, serve_in_thread, stop_server

REPO = Path(__file__).resolve().parents[1]
E012 = "Fehler E012: IBAN ungültig (Prüfziffer)."
NOT_CONNECTED = (
    "The Windows worker is not connected. Start it on Windows "
    "(start-worker.cmd), or pair it: apprentice guest pair"
)


def _settings(tmp_path):
    return load_settings(
        root=tmp_path,
        environ={
            "APPRENTICE_VAR": str(tmp_path / "var"),
            "APPRENTICE_SKILLS": str(tmp_path / "skills"),
            "APPRENTICE_LLM": "off",
            "XAI_API_KEY": "",
            "APPRENTICE_PORT": "8765",
        },
    )


def _trace() -> dict:
    return json.loads((REPO / "tests" / "traces" / "real_tab.json").read_text(encoding="utf-8-sig"))


def _example() -> dict:
    return json.loads((REPO / "data" / "example_record.json").read_text(encoding="utf-8-sig"))


def _teach(settings, name="book_invoice"):
    store = Store(settings.database)
    try:
        core = Apprentice(settings, GuestLink(), store)
        return asyncio.run(core.learn(name, _trace(), _example(), "Book an invoice"))
    finally:
        store.close()


class Served:
    def __init__(self, tmp_path):
        self.settings = _settings(tmp_path)
        _teach(self.settings)
        self.app = create_app(self.settings, link=GuestLink(), ifconfig=lambda: "")
        self.store = self.app.state.store
        self.port = free_port()
        self.server = serve_in_thread(self.app, self.port)
        self.client = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", trust_env=False, timeout=30)
        token = (self.settings.var / "guest_token").read_text(encoding="ascii").strip()
        self.guest = FakeGuest(f"http://127.0.0.1:{self.port}", token)

    def start_guest(self):
        self.guest.start()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self.client.get("/api/state").json()["guest"]["connected"]:
                return
            time.sleep(0.05)
        raise AssertionError("The worker did not connect.")

    def spec(self, name="book_invoice"):
        return json.loads((self.settings.skills / name / "skill.json").read_text(encoding="utf-8"))

    def job(self, skill="book_invoice", **fields):
        made = self.store.add(skill, {"iban": "AT001904300234573201"})
        return self.store.update(made["id"], **fields)

    def close(self):
        self.client.close()
        self.guest.stop()
        self.guest.close()
        stop_server(self.server)


@pytest.fixture
def served(tmp_path):
    item = Served(tmp_path)
    yield item
    item.close()


# --- rules -------------------------------------------------------------------------------

def test_a_rule_quotes_the_record(served):
    job = served.job(status="rejected", stage="app", message=E012)
    answer = served.client.post(
        "/api/skills/book_invoice/rules",
        json={
            "record": job["id"],
            "app_says": "IBAN ungültig",
            "meaning": "The two check digits of the IBAN are wrong.",
            "field": "iban",
            "what": "an IBAN with wrong check digits",
            "outcome": "asks",
        },
    )
    assert answer.status_code == 200, answer.text
    rule = answer.json()
    assert rule["id"] == "E012"
    assert rule["outcome"] == "rejected"
    assert rule["app_says"] == E012
    assert rule["meaning"] == "The two check digits of the IBAN are wrong."
    assert rule["field"] == "iban"
    assert rule["what"] == "an IBAN with wrong check digits"
    assert rule["evidence"]["record"] == job["id"]
    assert served.spec()["rules"] == [rule]

    named = served.client.post(
        "/api/skills/book_invoice/rules",
        json={"record": job["id"], "app_says": "Prüfziffer", "id": "iban_check"},
    )
    assert named.status_code == 200
    assert named.json()["id"] == "iban_check"
    assert [item["id"] for item in served.spec()["rules"]] == ["E012", "iban_check"]


def test_a_rule_without_evidence_is_refused(served):
    other = served.job(skill="other_task", status="rejected", stage="app", message=E012)
    intake = served.job(status="needs_review", stage="intake", message="'iban' (IBAN): looks wrong.")
    real = served.job(status="rejected", stage="app", message=E012)
    cases = [
        ({"record": "nope", "app_says": "IBAN ungültig"},
         "There is no record nope, so the rule has no evidence."),
        ({"record": other["id"], "app_says": "IBAN ungültig"},
         f"Record {other['id']} belongs to the task 'other_task', not to 'book_invoice'."),
        ({"record": intake["id"], "app_says": "looks wrong"},
         f"Record {intake['id']} never reached the application, so it cannot show what the application says."),
        ({"record": real["id"], "app_says": "Lieferant gesperrt"},
         f"Record {real['id']} does not show the application saying \"Lieferant gesperrt\"."),
    ]
    for body, sentence in cases:
        answer = served.client.post("/api/skills/book_invoice/rules", json=body)
        assert answer.status_code == 422, body
        assert answer.json()["detail"] == sentence
    long = served.client.post(
        "/api/skills/book_invoice/rules",
        json={"record": real["id"], "app_says": "IBAN ungültig", "meaning": "x" * 301},
    )
    assert long.status_code == 400
    assert long.json()["detail"] == "A meaning is at most 300 characters."
    assert "rules" not in served.spec() or served.spec()["rules"] == []


# --- words -------------------------------------------------------------------------------

def _behaviour(spec):
    return (
        spec["steps"],
        [(field["name"], field.get("control"), field.get("transform"), field.get("role")) for field in spec["inputs"]],
        spec.get("success"),
    )


def test_describe_changes_words_only(served):
    before = served.spec()
    answer = served.client.post(
        "/api/skills/book_invoice/describe",
        json={
            "title": "Book a supplier invoice",
            "description": "Enters one incoming invoice in FIBU-EINGANG.",
            "fields": {"iban": "The supplier's bank account."},
        },
    )
    assert answer.status_code == 200, answer.text
    assert answer.json() == {
        "title": "Book a supplier invoice",
        "description": "Enters one incoming invoice in FIBU-EINGANG.",
        "fields": {"iban": "The supplier's bank account."},
    }
    more = served.client.post(
        "/api/skills/book_invoice/describe",
        json={"fields": {"cost_center": "Where the cost is booked."}},
    )
    assert more.json()["fields"] == {
        "iban": "The supplier's bank account.",
        "cost_center": "Where the cost is booked.",
    }
    after = served.spec()
    assert after["words"]["title"] == "Book a supplier invoice"
    assert after["title"] == "Book a supplier invoice"
    assert after["description"] == "Enters one incoming invoice in FIBU-EINGANG."
    by_name = {field["name"]: field for field in after["inputs"]}
    assert by_name["iban"]["description"] == "The supplier's bank account."
    assert by_name["cost_center"]["description"] == "Where the cost is booked."
    assert _behaviour(after) == _behaviour(before)
    detail = served.client.get("/api/skills/book_invoice").json()
    assert "Enters one incoming invoice in FIBU-EINGANG." in detail["script"]

    _teach(served.settings)
    again = served.spec()
    assert again["title"] == "Book a supplier invoice"
    assert {field["name"]: field.get("description") for field in again["inputs"]}["iban"] == (
        "The supplier's bank account."
    )


def test_describe_limits(served):
    names = ", ".join(field["name"] for field in served.spec()["inputs"])
    cases = [
        ({"title": "t" * 81}, "A title is at most 80 characters."),
        ({"description": "d" * 401}, "A description is at most 400 characters."),
        ({"fields": {"iban": "m" * 301}}, "A field meaning is at most 300 characters ('iban')."),
        ({"fields": {"nope": "x"}}, f"The skill has no field 'nope'. Its fields are: {names}."),
    ]
    for body, sentence in cases:
        answer = served.client.post("/api/skills/book_invoice/describe", json=body)
        assert answer.status_code == 400, body
        assert answer.json()["detail"] == sentence
    assert "words" not in served.spec()
    missing = served.client.post("/api/skills/nothing_here/describe", json={"title": "x"})
    assert missing.status_code == 404


# --- screen ------------------------------------------------------------------------------

def test_screen_without_offscreen_controls(served):
    down = served.client.get("/api/lab/screen")
    assert down.status_code == 503
    assert down.json()["detail"] == NOT_CONNECTED

    served.start_guest()
    answer = served.client.get("/api/lab/screen")
    assert answer.status_code == 200, answer.text
    windows = answer.json()["windows"]
    assert windows[0]["key"] == "main"
    assert windows[0]["title"] == "FIBU-EINGANG 2.3 - Mandant 001"
    assert windows[0]["main"] is True
    controls = {control["id"]: control for control in windows[0]["controls"]}
    assert HIDDEN_CONTROL not in controls
    assert controls["Text1"] == {
        "id": "Text1", "type": "Edit", "label": "LiefNr:", "value": "", "enabled": False, "options": [],
    }
    assert controls["Combo2"]["options"][1] == "14 Tage netto"
    assert served.guest.seen_types[-1] == "inspect"

    served.app.state.core.teach = {"name": "book_invoice", "started": "now"}
    busy = served.client.get("/api/lab/screen")
    assert busy.status_code == 409
    assert busy.json()["detail"] == (
        "The screen is in use. A demonstration of 'book_invoice' is being recorded. Try again when it is free."
    )
    served.app.state.core.teach = None


def test_screenshot(served):
    served.start_guest()
    answer = served.client.post("/api/lab/screenshot")
    assert answer.status_code == 200, answer.text
    blob = answer.json()["blob"]
    assert blob.startswith("shot-")
    image = served.client.get(f"/api/blobs/{blob}")
    assert image.content.startswith(b"\x89PNG\r\n\x1a\n")


# --- OpenAPI -----------------------------------------------------------------------------

def _resolve(document, ref):
    assert ref.startswith("#/"), ref
    node = document
    for part in ref[2:].split("/"):
        node = node[part]
    return node


def _walk(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def test_openapi_for_one_skill(served):
    answer = served.client.get("/api/skills/book_invoice/openapi.json")
    assert answer.status_code == 200, answer.text
    document = answer.json()
    server = f"http://127.0.0.1:{served.port}"
    assert document["openapi"] == "3.1.0"
    assert document["servers"] == [{"url": server}]
    assert document["info"]["title"] == "Book an invoice"
    assert "needs_review" in document["info"]["description"]

    run = document["paths"]["/api/skills/book_invoice/run"]["post"]
    batch = document["paths"]["/api/skills/book_invoice/batch"]["post"]
    assert set(document["paths"]) == {"/api/skills/book_invoice/run", "/api/skills/book_invoice/batch"}
    assert run["operationId"] == "run_book_invoice"
    assert batch["operationId"] == "batch_book_invoice"
    parameters = {item["name"]: item for item in run["parameters"]}
    assert parameters["wait"]["schema"] == {"type": "boolean", "default": True}
    assert parameters["timeout"]["schema"] == {"type": "integer", "default": 90}

    record = run["requestBody"]["content"]["application/json"]["schema"]
    if "$ref" in record:
        record = _resolve(document, record["$ref"])
    assert record == understand.json_schema(served.spec())
    many = batch["requestBody"]["content"]["application/json"]["schema"]
    assert many["type"] == "array"
    assert "text/csv" in batch["requestBody"]["content"]

    result = run["responses"]["200"]["content"]["application/json"]["schema"]
    if "$ref" in result:
        result = _resolve(document, result["$ref"])
    assert set(result["properties"]) == {"id", "status", "message", "reference"}
    assert result["properties"]["status"]["enum"] == [
        "queued", "running", "ok", "rejected", "needs_review", "error", "dismissed",
    ]

    for node in _walk(document):
        if "$ref" in node:
            _resolve(document, node["$ref"])
    addresses = [text for text in _strings(document) if "://" in text]
    assert addresses == [server]

    missing = served.client.get("/api/skills/nothing_here/openapi.json")
    assert missing.status_code == 404
