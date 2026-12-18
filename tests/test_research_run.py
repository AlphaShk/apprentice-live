"""The researcher's battery, rules with evidence and words, against the simulated application."""

from __future__ import annotations

import json
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))

from apprentice import compiler, understand
from apprentice.api import create_app
from apprentice.config import load_settings
from apprentice.guestlink import GuestLink
from apprentice.store import Store
from fake_guest import FakeGuest, free_port, serve_in_thread, stop_server

REPO = _TESTS.parent
EXAMPLE = json.loads((REPO / "data" / "example_record.json").read_text(encoding="utf-8"))
TRACE = json.loads((_TESTS / "traces" / "real_tab.json").read_text(encoding="utf-8"))


def _settings(tmp_path, sandbox=""):
    return load_settings(
        root=tmp_path,
        environ={
            "APPRENTICE_VAR": str(tmp_path / "var"),
            "APPRENTICE_SKILLS": str(tmp_path / "skills"),
            "APPRENTICE_LLM": "off",
            "XAI_API_KEY": "",
            "APPRENTICE_PORT": "8765",
            "APPRENTICE_SANDBOX_APPS": sandbox,
        },
    )


def write_skill(settings, name="book_invoice", example=None, process=None) -> dict:
    """The real contract from the recorded demonstration, written as teaching would."""
    spec = understand.analyze(TRACE, EXAMPLE, name, "Book an incoming invoice")
    if process is not None:
        spec["app"] = {**(spec.get("app") or {}), "process": process}
    folder = settings.skills / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "skill.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    (folder / "run.ps1").write_text(compiler.compile_script(spec), encoding="utf-8-sig")
    if example is not False:
        chosen = EXAMPLE if example is None else example
        (folder / "example.json").write_text(json.dumps(chosen, ensure_ascii=False), encoding="utf-8")
    return spec


@contextmanager
def running(tmp_path, worker=True, sandbox=""):
    settings = _settings(tmp_path, sandbox)
    app = create_app(settings, link=GuestLink(), store=Store(settings.database), ifconfig=lambda: "")
    port = free_port()
    server = serve_in_thread(app, port)
    token = (settings.var / "guest_token").read_text(encoding="ascii").strip()
    guest = FakeGuest(f"http://127.0.0.1:{port}", token)
    client = httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=60)
    if worker:
        guest.start()
    try:
        if worker:
            wait_until(lambda: client.get("/api/state").json()["guest"]["connected"])
        yield client, guest, app.state.core, settings
    finally:
        client.close()
        guest.stop()
        guest.close()
        stop_server(server)


def wait_until(ready, seconds: float = 10) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if ready():
            return
        time.sleep(0.05)
    raise AssertionError("The condition was not met in time.")


def battery_done(client, seconds: float = 120) -> dict:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        progress = client.get("/api/state").json()["research"]
        if progress and not progress["running"]:
            return progress
        time.sleep(0.1)
    raise AssertionError("The battery did not end in time.")


def run(client, record, skill="book_invoice") -> dict:
    response = client.post(f"/api/skills/{skill}/run", params={"wait": True, "timeout": 30}, json=record)
    assert response.status_code == 200, response.text
    return response.json()


# --- the battery ----------------------------------------------------------------------


def test_battery_finds_the_applications_rules(tmp_path):
    with running(tmp_path) as (client, guest, core, settings):
        write_skill(settings)
        started = client.post("/api/skills/book_invoice/research", json={})
        assert started.status_code == 200, started.text
        assert started.json()["running"] is True
        assert started.json()["total"] == 15
        progress = battery_done(client)

        assert progress["error"] == ""
        assert progress["done"] == 15
        assert progress["tried"][0]["id"] == "as_demonstrated"
        assert progress["tried"][0]["status"] == "ok"
        spec = json.loads((settings.skills / "book_invoice" / "skill.json").read_text(encoding="utf-8"))
        rules = {rule["id"]: rule for rule in spec["rules"]}
        assert {"E013", "E002", "E012", "E006", "E007", "E008", "E011", "E014", "W101"} <= set(rules)
        assert progress["found"] == len(spec["rules"]) == 9
        assert rules["E012"]["app_says"] == "Fehler E012: IBAN ungültig (Prüfziffer)."
        assert rules["E012"]["field"] == "iban"
        assert rules["E013"]["outcome"] == "rejected"
        assert rules["W101"]["outcome"] == "asks"
        assert rules["W101"]["buttons"] == ["Yes", "No"]
        for rule in spec["rules"]:
            evidence = client.get(f"/api/jobs/{rule['evidence']['record']}").json()
            assert evidence["skill"] == "book_invoice"
            assert evidence["batch"].startswith("research-")

        counts = client.get("/api/state").json()["counts"]
        assert not counts.get("queued") and not counts.get("running") and not counts.get("needs_review")
        assert counts.get("dismissed") == 1  # the hundredfold amount the app asked about
        assert client.get("/api/state").json()["paused"] == ""
        assert guest.seen_types[-1] == "launch_app"
        assert guest.booked == set()
        assert guest.max_out == 1
        assert client.get("/api/state").json()["screen"] == ""


def test_only_one_field(tmp_path):
    with running(tmp_path) as (client, _guest, _core, settings):
        write_skill(settings)
        started = client.post("/api/skills/book_invoice/research", json={"only": "iban"}).json()
        assert started["total"] == 2
        progress = battery_done(client)
        assert [item["id"] for item in progress["tried"]] == ["as_demonstrated", "iban:wrong_check_digits"]
        assert progress["tried"][1]["rule"] == "E012"


def test_screen_says_the_researcher_is_busy(tmp_path):
    with running(tmp_path) as (client, guest, _core, settings):
        write_skill(settings)
        client.post("/api/skills/book_invoice/research", json={})
        wait_until(lambda: client.get("/api/state").json()["screen"] != "")
        assert client.get("/api/state").json()["screen"] == (
            "The researcher is running experiments on 'book_invoice'."
        )
        refused = client.post("/api/teach/start", json={"name": "other"})
        assert refused.status_code == 409
        assert "The researcher is running experiments on 'book_invoice'." in refused.json()["detail"]
        assert client.post("/api/app/launch", json={"reset": True}).status_code == 409
        again = client.post("/api/skills/book_invoice/research", json={})
        assert again.status_code == 409
        assert again.json()["detail"] == (
            "The researcher is running experiments on 'book_invoice' already."
        )
        battery_done(client)


def test_refusals(tmp_path):
    with running(tmp_path, worker=False) as (client, _guest, core, settings):
        def refused(name, body=None):
            response = client.post(f"/api/skills/{name}/research", json=body or {})
            return response.status_code, response.json()["detail"]

        assert refused("nothing_here") == (404, "No skill named 'nothing_here'. Teach it first.")
        write_skill(settings, "notes_task", process="Notepad")
        assert refused("notes_task") == (
            403,
            "Experiments save test records, so they run only on a test copy of the application. "
            "'Notepad' is not one (APPRENTICE_SANDBOX_APPS).",
        )
        write_skill(settings, "no_example", example=False)
        assert refused("no_example") == (
            422,
            "The skill has no example record to vary. Teach it with one.",
        )
        write_skill(settings)
        assert refused("book_invoice") == (
            503,
            "The Windows worker is not connected. Start it on Windows "
            "(start-worker.cmd), or pair it: apprentice guest pair",
        )
        core.store.add("book_invoice", EXAMPLE)
        assert refused("book_invoice") == (
            409,
            "The screen is in use. 1 record waits in the queue to be entered. Try again when it is free.",
        )
        core.store.clear()
        core.teach = {"name": "book_invoice"}
        assert refused("book_invoice")[0] == 409
        core.teach = None


def test_only_must_be_a_typed_field(tmp_path):
    with running(tmp_path) as (client, _guest, _core, settings):
        write_skill(settings)
        response = client.post("/api/skills/book_invoice/research", json={"only": "gross_amount"})
        assert response.status_code == 400
        assert response.json()["detail"] == "The skill has no typed field 'gross_amount'."


def test_a_refused_demonstration_stops_the_battery(tmp_path):
    with running(tmp_path) as (client, _guest, _core, settings):
        write_skill(settings, example={**EXAMPLE, "supplier_no": "4799", "supplier_name": "Müller Reinigung e.U."})
        client.post("/api/skills/book_invoice/research", json={})
        progress = battery_done(client)
        assert progress["done"] == 1
        assert progress["error"].startswith("The record as demonstrated was not accepted (rejected: Fehler E015")
        assert progress["error"].endswith("so the other experiments would mean nothing.")


def test_a_probe_that_hangs_stops_the_battery(tmp_path):
    with running(tmp_path) as (client, guest, core, settings):
        write_skill(settings)
        core.research_timeout = 0.5
        original = guest._dispatch

        def slow(command):
            if command.get("type") == "run_script":
                time.sleep(1.5)
            return original(command)

        guest._dispatch = slow
        client.post("/api/skills/book_invoice/research", json={})
        progress = battery_done(client)
        assert progress["error"] == "Experiment 'as_demonstrated' did not finish in 3 minutes; the battery stopped."
        assert progress["running"] is False


# --- rules with evidence ---------------------------------------------------------------


def test_a_rule_quotes_the_record_not_the_caller(tmp_path):
    with running(tmp_path) as (client, _guest, _core, settings):
        write_skill(settings)
        job = run(client, {**EXAMPLE, "iban": "AT001904300234573201"})
        assert job["status"] == "rejected"
        response = client.post(
            "/api/skills/book_invoice/rules",
            json={
                "record": job["id"],
                "app_says": "IBAN ungültig",
                "meaning": "The IBAN's check digits are verified.",
                "id": "E012",
                "field": "iban",
                "outcome": "ok",
            },
        )
        assert response.status_code == 200, response.text
        rule = response.json()
        assert rule["outcome"] == "rejected"
        assert rule["app_says"] == "Fehler E012: IBAN ungültig (Prüfziffer)."
        assert rule["meaning"] == "The IBAN's check digits are verified."
        assert rule["evidence"]["record"] == job["id"]
        spec = json.loads((settings.skills / "book_invoice" / "skill.json").read_text(encoding="utf-8"))
        assert [r["id"] for r in spec["rules"]] == ["E012"]


def test_a_rule_without_evidence_is_refused(tmp_path):
    with running(tmp_path) as (client, _guest, _core, settings):
        write_skill(settings)
        write_skill(settings, "other_task")

        def refused(body):
            response = client.post("/api/skills/book_invoice/rules", json=body)
            assert response.status_code == 422, response.text
            return response.json()["detail"]

        assert refused({"record": "nope", "app_says": "anything"}) == (
            "There is no record nope, so the rule has no evidence."
        )
        other = run(client, {**EXAMPLE, "iban": "AT001904300234573201"}, skill="other_task")
        assert "belongs to the task 'other_task'" in refused({"record": other["id"], "app_says": "IBAN ungültig"})
        stopped = run(client, {**EXAMPLE, "invoice_date": "03/12/2026"})
        assert stopped["stage"] == "intake"
        assert "never reached the application" in refused({"record": stopped["id"], "app_says": "anything"})
        rejected = run(client, {**EXAMPLE, "invoice_no": "RE-2", "iban": "AT001904300234573201"})
        assert "does not show the application saying" in refused(
            {"record": rejected["id"], "app_says": "Lieferant gesperrt"}
        )
        booked = run(client, {**EXAMPLE, "invoice_no": "RE-3"})
        assert booked["status"] == "ok"
        assert "so it shows no refusal" in refused({"record": booked["id"], "app_says": "gebucht"})


# --- words ------------------------------------------------------------------------------


def test_describe_changes_words_only(tmp_path):
    with running(tmp_path) as (client, _guest, _core, settings):
        before = write_skill(settings)
        response = client.post(
            "/api/skills/book_invoice/describe",
            json={
                "title": "Book a supplier invoice",
                "description": "Enters one incoming invoice into FIBU-EINGANG.",
                "fields": {"iban": "The supplier's bank account."},
            },
        )
        assert response.status_code == 200, response.text
        assert response.json() == {
            "title": "Book a supplier invoice",
            "description": "Enters one incoming invoice into FIBU-EINGANG.",
            "fields": {"iban": "The supplier's bank account."},
        }
        detail = client.get("/api/skills/book_invoice").json()
        spec = detail["spec"]
        assert spec["title"] == "Book a supplier invoice"
        assert detail["schema"]["properties"]["iban"]["description"] == "The supplier's bank account."
        assert spec["steps"] == before["steps"]
        assert [(i["name"], i.get("transform"), i.get("control")) for i in spec["inputs"]] == [
            (i["name"], i.get("transform"), i.get("control")) for i in before["inputs"]
        ]
        second = client.post("/api/skills/book_invoice/describe", json={"fields": {"cost_center": "Where it is booked."}})
        assert second.json()["title"] == "Book a supplier invoice"
        assert set(second.json()["fields"]) == {"iban", "cost_center"}


def test_describe_limits(tmp_path):
    with running(tmp_path, worker=False) as (client, _guest, _core, settings):
        write_skill(settings)

        def refused(body):
            response = client.post("/api/skills/book_invoice/describe", json=body)
            assert response.status_code == 400
            return response.json()["detail"]

        assert refused({"title": "x" * 81}) == "A title is at most 80 characters."
        assert refused({"description": "x" * 401}) == "A description is at most 400 characters."
        assert refused({"fields": {"iban": "x" * 301}}) == "A field meaning is at most 300 characters."
        detail = refused({"fields": {"colour": "red"}})
        assert detail.startswith("The skill has no field 'colour'. Its fields are: supplier_no,")


# --- a second application ----------------------------------------------------------------

ACME_START = {"exe": "dist\\AcmeBM2003.exe", "process": "AcmeBM2003", "reset": False, "args": ["/nologin"]}
ACME_RESET = {**ACME_START, "reset": True, "args": ["/nologin", "/reset"]}


def test_open_and_look_at_the_application_named(tmp_path):
    with running(tmp_path) as (client, guest, _core, _settings):
        assert client.post("/api/app/launch", json={"reset": False}).status_code == 200
        assert guest.launches[-1] == {"exe": "dist\\FibuEingang.exe", "process": "FibuEingang",
                                      "reset": False, "args": []}
        assert client.post("/api/app/launch", json={"reset": True, "app": "acme"}).status_code == 200
        assert guest.launches[-1] == ACME_RESET
        refused = client.post("/api/app/launch", json={"app": "sap"})
        assert refused.status_code == 400
        assert refused.json()["detail"].startswith("There is no application called 'sap'.")

        assert client.get("/api/lab/screen").status_code == 200
        assert client.get("/api/lab/screen", params={"app": "acme"}).status_code == 200
        assert guest.inspected == ["FibuEingang", "AcmeBM2003"]


def test_teaching_on_the_application_named(tmp_path):
    with running(tmp_path) as (client, guest, _core, _settings):
        started = client.post("/api/teach/start", json={"name": "new_customer", "app": "acme"})
        assert started.status_code == 200, started.text
        assert started.json()["app"] == {"exe": "dist\\AcmeBM2003.exe", "process": "AcmeBM2003"}
        assert guest.launches[-1] == ACME_START
        client.post("/api/teach/cancel")
        refused = client.post("/api/teach/start", json={"name": "new_customer", "app": "sap"})
        assert refused.status_code == 400


def test_research_resets_the_skills_own_application(tmp_path):
    with running(tmp_path, sandbox="AcmeBM2003") as (client, guest, _core, settings):
        write_skill(settings, process="AcmeBM2003")
        started = client.post("/api/skills/book_invoice/research", json={"only": "iban"})
        assert started.status_code == 200, started.text
        battery_done(client)
        resets = [launch for launch in guest.launches if launch.get("reset")]
        assert resets and all(launch == ACME_RESET for launch in resets)


# --- screen and OpenAPI ----------------------------------------------------------------


def test_screen_and_screenshot(tmp_path):
    with running(tmp_path) as (client, _guest, _core, settings):
        screen = client.get("/api/lab/screen")
        assert screen.status_code == 200, screen.text
        window = screen.json()["windows"][0]
        assert window["main"] is True
        controls = {c["id"]: c for c in window["controls"]}
        assert controls["Text1"]["label"] == "LiefNr:"
        assert controls["Text1"]["type"] == "Edit"
        shot = client.post("/api/lab/screenshot").json()
        assert (settings.blobs / shot["blob"]).read_bytes().startswith(b"\x89PNG")


def test_offscreen_controls_are_dropped():
    from apprentice.service import _controls_now

    snapshot = {
        "windows": [
            {
                "key": "main",
                "title": "T",
                "main": True,
                "controls": [
                    {"automation_id": "A", "name": "a", "control_type": "Edit", "rect": [1, 1, 10, 10]},
                    {"automation_id": "B", "name": "b", "control_type": "Edit", "offscreen": True},
                    {"automation_id": "C", "name": "c", "control_type": "Edit", "rect": [1, 1, 0, 10]},
                ],
            }
        ]
    }
    assert [c["id"] for c in _controls_now(snapshot)["windows"][0]["controls"]] == ["A"]


def test_screen_without_worker(tmp_path):
    with running(tmp_path, worker=False) as (client, _guest, _core, _settings):
        assert client.get("/api/lab/screen").status_code == 503


def _refs(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref":
                yield value
            else:
                yield from _refs(value)
    elif isinstance(node, list):
        for item in node:
            yield from _refs(item)


def _strings(node):
    if isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _strings(item)
    elif isinstance(node, str):
        yield node


def test_openapi_for_one_skill(tmp_path):
    with running(tmp_path, worker=False) as (client, _guest, _core, settings):
        spec = write_skill(settings)
        doc = client.get("/api/skills/book_invoice/openapi.json").json()
        assert doc["openapi"] == "3.1.0"
        server = str(client.base_url).rstrip("/")
        assert doc["servers"] == [{"url": server}]
        assert doc["info"]["title"] == "Book an incoming invoice"
        run_op = doc["paths"]["/api/skills/book_invoice/run"]["post"]
        batch_op = doc["paths"]["/api/skills/book_invoice/batch"]["post"]
        assert run_op["operationId"] == "run_book_invoice"
        assert batch_op["operationId"] == "batch_book_invoice"
        assert {p["name"]: p["schema"]["default"] for p in run_op["parameters"]} == {"wait": True, "timeout": 90}
        assert "text/csv" in batch_op["requestBody"]["content"]
        assert doc["components"]["schemas"]["Record"] == understand.json_schema(spec)
        status = doc["components"]["schemas"]["Result"]["properties"]["status"]["enum"]
        assert set(status) == {"queued", "running", "ok", "rejected", "needs_review", "error", "dismissed"}
        for ref in _refs(doc):
            assert ref.startswith("#/components/schemas/")
            assert ref.rsplit("/", 1)[1] in doc["components"]["schemas"]
        assert [s for s in _strings(doc) if "://" in s] == [server]
        assert client.get("/api/skills/nothing_here/openapi.json").status_code == 404
