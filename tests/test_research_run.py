"""The researcher's battery run by the service against the simulated application."""

import asyncio
import json
import shutil
import sys
import time
from pathlib import Path

import httpx
import pytest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))

from apprentice import service
from apprentice.api import create_app
from apprentice.config import load_settings
from apprentice.guestlink import GuestLink
from apprentice.service import Apprentice
from apprentice.store import Store
from fake_guest import FakeGuest, free_port, serve_in_thread, stop_server

REPO = Path(__file__).resolve().parents[1]
NOT_CONNECTED = (
    "The Windows worker is not connected. Start it on Windows "
    "(start-worker.cmd), or pair it: apprentice guest pair"
)
FOUND_ON_THE_APP = {"E013", "E002", "E006", "E008", "E007", "W101", "E011", "E012", "E014"}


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


def _teach(settings, name="book_invoice", example=None):
    """Learn the skill from the saved FIBU trace, as `apprentice learn` does."""
    trace = json.loads((REPO / "tests" / "traces" / "real_tab.json").read_text(encoding="utf-8-sig"))
    if example is None:
        example = json.loads((REPO / "data" / "example_record.json").read_text(encoding="utf-8-sig"))
    store = Store(settings.database)
    try:
        core = Apprentice(settings, GuestLink(), store)
        return asyncio.run(core.learn(name, trace, example, "Book an invoice"))
    finally:
        store.close()


class Running:
    def __init__(self, tmp_path, guest=True):
        self.settings = _settings(tmp_path)
        self.app = create_app(self.settings, link=GuestLink(), ifconfig=lambda: "")
        self.port = free_port()
        self.server = serve_in_thread(self.app, self.port)
        self.base = f"http://127.0.0.1:{self.port}"
        self.client = httpx.Client(base_url=self.base, trust_env=False, timeout=30)
        token = (self.settings.var / "guest_token").read_text(encoding="ascii").strip()
        self.guest = FakeGuest(self.base, token)
        if guest:
            self.start_guest()

    def start_guest(self):
        self.guest.start()
        self.until(lambda: self.state()["guest"]["connected"])

    def state(self):
        return self.client.get("/api/state").json()

    def until(self, ready, seconds=10.0):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            value = ready()
            if value:
                return value
            time.sleep(0.05)
        raise AssertionError("The condition was not met in time.")

    def finished(self, seconds=60.0):
        def done():
            research = self.state()["research"]
            return research if isinstance(research, dict) and not research["running"] else None

        return self.until(done, seconds)

    def spec(self, name="book_invoice"):
        return json.loads((self.settings.skills / name / "skill.json").read_text(encoding="utf-8"))

    def close(self):
        self.client.close()
        self.guest.stop()
        self.guest.close()
        stop_server(self.server)


@pytest.fixture
def running(tmp_path):
    made = []

    def make(guest=True):
        item = Running(tmp_path, guest=guest)
        made.append(item)
        return item

    yield make
    for item in made:
        item.close()


def test_the_battery_finds_the_applications_rules(running):
    run = running()
    _teach(run.settings)
    started = run.client.post("/api/skills/book_invoice/research", json={})
    assert started.status_code == 200, started.text
    progress = started.json()
    assert progress["skill"] == "book_invoice"
    assert progress["running"] is True
    assert progress["total"] == 15
    assert progress["error"] == ""
    assert run.state()["screen"] in ("", "The researcher is running experiments on 'book_invoice'.")

    research = run.finished()
    assert research["error"] == ""
    assert research["done"] == 15
    assert [entry["id"] for entry in research["tried"]][:2] == ["as_demonstrated", "sent_twice"]
    assert research["tried"][0]["status"] == "ok"
    for entry in research["tried"]:
        assert set(entry) == {"id", "field", "status", "message", "rule"}

    rules = {rule["id"]: rule for rule in run.spec()["rules"]}
    assert set(rules) == FOUND_ON_THE_APP
    assert research["found"] == len(FOUND_ON_THE_APP)
    assert rules["E013"]["what"] == "the same record a second time"
    assert rules["E002"]["field"] == "supplier_no"
    assert rules["E012"]["field"] == "iban"
    assert rules["W101"]["outcome"] == "asks"
    assert rules["W101"]["buttons"] == ["Yes", "No"]
    for code in ("E013", "E002", "E012"):
        rule = rules[code]
        assert rule["outcome"] == "rejected"
        job = run.client.get(f"/api/jobs/{rule['evidence']['record']}").json()
        assert job["skill"] == "book_invoice"
        assert job["batch"].startswith("research-")
        assert rule["app_says"] == job["message"]
        assert rule["app_says"].startswith(f"Fehler {code}:")

    jobs = run.client.get("/api/jobs", params={"skill": "book_invoice"}).json()
    assert len(jobs) == 15
    assert {job["status"] for job in jobs} <= {"ok", "rejected", "dismissed"}
    assert any(job["status"] == "dismissed" for job in jobs)
    assert run.state()["paused"] == ""
    assert run.state()["screen"] == ""
    assert run.guest.seen_types[-1] == "launch_app"
    assert run.guest.launches[-1] == {"reset": True}
    assert run.guest.max_out == 1


def test_only_one_field(running):
    run = running()
    _teach(run.settings)
    started = run.client.post("/api/skills/book_invoice/research", json={"only": "iban"})
    assert started.status_code == 200, started.text
    assert started.json()["total"] == 2
    research = run.finished()
    assert [entry["id"] for entry in research["tried"]] == ["as_demonstrated", "iban:wrong_check_digits"]
    assert research["tried"][1]["rule"] == "E012"
    assert [rule["id"] for rule in run.spec()["rules"]] == ["E012"]


def test_the_refusals(running):
    run = running(guest=False)
    _teach(run.settings)
    skills = run.settings.skills

    missing = run.client.post("/api/skills/nothing_here/research", json={})
    assert missing.status_code == 404
    assert missing.json()["detail"] == "No skill named 'nothing_here'. Teach it first."

    shutil.copytree(skills / "book_invoice", skills / "notepad_task")
    spec = json.loads((skills / "notepad_task" / "skill.json").read_text(encoding="utf-8"))
    spec["app"]["process"] = "Notepad"
    (skills / "notepad_task" / "skill.json").write_text(json.dumps(spec), encoding="utf-8")
    sandbox = run.client.post("/api/skills/notepad_task/research", json={})
    assert sandbox.status_code == 403
    assert sandbox.json()["detail"] == (
        "Experiments save test records, so they run only on a test copy of the application. "
        "'Notepad' is not one (APPRENTICE_SANDBOX_APPS)."
    )

    shutil.copytree(skills / "book_invoice", skills / "no_example")
    (skills / "no_example" / "example.json").unlink()
    bare = run.client.post("/api/skills/no_example/research", json={})
    assert bare.status_code == 422
    assert bare.json()["detail"] == "The skill has no example record to vary. Teach it with one."

    core = run.app.state.core
    core.teach = {"name": "book_invoice", "started": "now"}
    teaching = run.client.post("/api/skills/book_invoice/research", json={})
    assert teaching.status_code == 409
    assert teaching.json()["detail"] == (
        "The screen is in use. A demonstration of 'book_invoice' is being recorded. "
        "Try again when it is free."
    )
    core.teach = None

    queued = run.client.post("/api/skills/book_invoice/run", params={"wait": "false"}, json={"supplier_no": "4711"})
    assert queued.status_code == 200
    waiting = run.client.post("/api/skills/book_invoice/research", json={})
    assert waiting.status_code == 409
    assert waiting.json()["detail"] == (
        "The screen is in use. 1 record waits in the queue to be entered. Try again when it is free."
    )
    run.client.post("/api/jobs/clear")

    down = run.client.post("/api/skills/book_invoice/research", json={})
    assert down.status_code == 503
    assert down.json()["detail"] == NOT_CONNECTED

    run.start_guest()
    check = run.client.post("/api/skills/book_invoice/research", json={"only": "gross_amount"})
    assert check.status_code == 400
    assert check.json()["detail"] == "The skill has no typed field 'gross_amount'."

    first = run.client.post("/api/skills/book_invoice/research", json={})
    assert first.status_code == 200
    again = run.client.post("/api/skills/book_invoice/research", json={})
    assert again.status_code == 409
    assert again.json()["detail"] == "The researcher is running experiments on 'book_invoice' already."
    busy = run.client.post("/api/app/launch", json={"reset": True})
    assert busy.status_code == 409
    assert "The researcher is running experiments on 'book_invoice'." in busy.json()["detail"]
    run.finished()


def test_a_refused_demonstration_stops_the_battery(running):
    run = running()
    example = json.loads((REPO / "data" / "example_record.json").read_text(encoding="utf-8-sig"))
    _teach(run.settings, example=example)
    example["supplier_no"] = "1234"
    (run.settings.skills / "book_invoice" / "example.json").write_text(json.dumps(example), encoding="utf-8")

    assert run.client.post("/api/skills/book_invoice/research", json={}).status_code == 200
    research = run.finished()
    assert research["error"] == (
        "The record as demonstrated was not accepted (rejected: Fehler E002: Lieferant 1234 "
        "nicht im Stamm.), so the other experiments would mean nothing."
    )
    assert research["done"] == 1
    assert run.guest.launches[-1] == {"reset": True}


def test_a_probe_that_hangs_stops_the_battery(running, monkeypatch):
    monkeypatch.setattr(service, "PROBE_SECONDS", 0.5)
    run = running()
    _teach(run.settings)
    run.guest.script_delay = 2.0
    assert run.client.post("/api/skills/book_invoice/research", json={}).status_code == 200
    research = run.finished(seconds=30)
    assert research["error"] == "Experiment 'as_demonstrated' did not finish in 3 minutes; the battery stopped."
    assert research["done"] == 0
    assert run.guest.launches[-1] == {"reset": True}
