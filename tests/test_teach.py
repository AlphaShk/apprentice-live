"""Teaching, learn and guest update, against the simulated worker."""

import json
import sys
import time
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
from fake_guest import FakeGuest, free_port, serve_in_thread, stop_server

NOT_CONNECTED = (
    "The Windows worker is not connected. Start it on Windows "
    "(start-worker.cmd), or pair it: apprentice guest pair"
)
NOTHING_RECORDED = (
    "Nothing was recorded in the application. Was the task done in its window?"
)
SCREEN = "The screen is in use. {sentence} Try again when it is free."
REPO = Path(__file__).resolve().parents[1]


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


def _token(settings) -> str:
    return (settings.var / "guest_token").read_text(encoding="ascii").strip()


def _analyze(trace, example, name, title):
    if not isinstance(trace, dict) or not trace.get("events"):
        return {"name": name, "title": title, "steps": [], "inputs": []}
    return {
        "name": name,
        "title": title,
        "steps": [{"do": "press"}],
        "inputs": [
            {
                "name": "supplier_no",
                "label": "LiefNr",
                "control": {"automation_id": "Text1"},
                "transform": [{"op": "text"}],
            }
        ],
        "understanding": {"engine": "test"},
        "notes": ["read from the demonstration"],
    }


def _compile(spec):
    if spec.get("title") == "bad":
        raise ValueError("Unknown conversion 'nope'.")
    return "# Compiled test\nWrite-Output 'ok'\n"


@pytest.fixture(autouse=True)
def area_b(monkeypatch, request):
    if request.node.name == "test_real_trace_binds_twelve_inputs":
        return
    import apprentice.compiler as compiler
    import apprentice.understand as understand

    monkeypatch.setattr(understand, "analyze", _analyze, raising=False)
    monkeypatch.setattr(understand, "prepare", lambda spec, record: ({}, []), raising=False)
    monkeypatch.setattr(compiler, "compile_script", _compile, raising=False)


def _serve(tmp_path):
    settings = _settings(tmp_path)
    app = create_app(
        settings,
        link=GuestLink(),
        store=Store(settings.database),
        ifconfig=lambda: "",
    )
    port = free_port()
    server = serve_in_thread(app, port)
    client = httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=90)
    return settings, server, client


def _wait_until(ready, seconds: float = 5) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if ready():
            return
        time.sleep(0.05)
    raise AssertionError("The condition was not met in time.")


def _skill_bytes(settings, name: str) -> bytes:
    return (settings.skills / name / "skill.json").read_bytes()


def test_teach_start_stop_writes_the_contract(tmp_path):
    settings, server, client = _serve(tmp_path)
    guest = FakeGuest(str(client.base_url), _token(settings))
    guest.start()
    try:
        _wait_until(lambda: client.get("/api/state").json()["guest"]["connected"])
        started = client.post(
            "/api/teach/start",
            json={"name": "book_invoice", "example": {"supplier_no": "4711"}, "title": "Book"},
        )
        assert started.status_code == 200, started.text
        state = client.get("/api/state").json()
        assert state["teach"]["name"] == "book_invoice"
        assert state["teach"]["started"]
        queued = client.post("/api/skills/book_invoice/run", json={"supplier_no": "4711"})
        # The skill does not exist yet, so the record is refused and nothing is entered.
        assert queued.status_code == 404
        assert "run_script" not in guest.seen_types
        stopped = client.post("/api/teach/stop")
        assert stopped.status_code == 200, stopped.text
        body = stopped.json()
        assert body["steps"]
        assert "Model reading skipped: the model is off." in body["notes"]
        assert client.get("/api/state").json()["teach"] is None
        folder = settings.skills / "book_invoice"
        assert (folder / "skill.json").is_file()
        assert (folder / "trace.json").is_file()
        assert json.loads((folder / "example.json").read_text(encoding="utf-8"))["supplier_no"] == "4711"
        assert (folder / "run.ps1").read_bytes().startswith(b"\xef\xbb\xbf")
        assert "run_script" not in guest.seen_types
    finally:
        client.close()
        guest.stop()
        guest.close()
        stop_server(server)


def test_teach_refusals(tmp_path):
    settings, server, client = _serve(tmp_path)
    guest = FakeGuest(str(client.base_url), _token(settings))
    guest.start()
    try:
        _wait_until(lambda: client.get("/api/state").json()["guest"]["connected"])
        bad = client.post("/api/teach/start", json={"name": "Bad Name"})
        assert bad.status_code == 400
        assert "Skill names are lower-case letters" in bad.json()["detail"]

        first = client.post("/api/teach/start", json={"name": "book_invoice"})
        assert first.status_code == 200, first.text
        again = client.post("/api/teach/start", json={"name": "other_skill"})
        assert again.status_code == 409
        assert again.json()["detail"] == "A demonstration of 'book_invoice' is being recorded already."
        client.post("/api/teach/cancel")

        example = client.post(
            "/api/teach/start",
            json={"name": "book_invoice", "example": ["not", "an", "object"]},
        )
        assert example.status_code == 400
        assert example.json()["detail"] == "The example is a JSON object of field names and values."
    finally:
        client.close()
        guest.stop()
        guest.close()
        stop_server(server)


def test_teach_refuses_when_the_worker_is_down_or_the_screen_is_taken(tmp_path):
    settings, server, client = _serve(tmp_path)
    try:
        down = client.post("/api/teach/start", json={"name": "book_invoice"})
        assert down.status_code == 503
        assert down.json()["detail"] == NOT_CONNECTED

        folder = settings.skills / "book_invoice"
        folder.mkdir(parents=True)
        (folder / "skill.json").write_text(
            json.dumps({"name": "book_invoice", "steps": [{"do": "press"}], "inputs": []}) + "\n",
            encoding="utf-8",
        )
        queued = client.post("/api/skills/book_invoice/run", json={"supplier_no": "4711"})
        assert queued.status_code == 200, queued.text
        busy = client.post("/api/teach/start", json={"name": "book_invoice"})
        assert busy.status_code == 409
        assert busy.json()["detail"] == SCREEN.format(
            sentence="1 record waits in the queue to be entered."
        )
    finally:
        client.close()
        stop_server(server)


def test_empty_trace_clears_the_session_and_writes_nothing(tmp_path):
    settings, server, client = _serve(tmp_path)
    guest = FakeGuest(str(client.base_url), _token(settings))
    guest.trace_bytes = b"{}"
    guest.start()
    try:
        _wait_until(lambda: client.get("/api/state").json()["guest"]["connected"])
        assert client.post("/api/teach/start", json={"name": "book_invoice"}).status_code == 200
        stopped = client.post("/api/teach/stop")
        assert stopped.status_code == 422
        assert stopped.json()["detail"] == NOTHING_RECORDED
        assert client.get("/api/state").json()["teach"] is None
        assert not (settings.skills / "book_invoice" / "skill.json").exists()
    finally:
        client.close()
        guest.stop()
        guest.close()
        stop_server(server)


def test_cancel_during_recording_and_without_a_session(tmp_path):
    settings, server, client = _serve(tmp_path)
    guest = FakeGuest(str(client.base_url), _token(settings))
    guest.start()
    try:
        _wait_until(lambda: client.get("/api/state").json()["guest"]["connected"])
        idle = client.post("/api/teach/cancel")
        assert idle.status_code == 200
        assert idle.json() == {"ok": True}
        assert client.post("/api/teach/start", json={"name": "book_invoice"}).status_code == 200
        cancelled = client.post("/api/teach/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json() == {"ok": True}
        assert client.get("/api/state").json()["teach"] is None
        assert "record_stop" in guest.seen_types
        assert not (settings.skills / "book_invoice" / "skill.json").exists()
    finally:
        client.close()
        guest.stop()
        guest.close()
        stop_server(server)


def test_learning_again_keeps_rules_and_words_and_drops_answers(tmp_path):
    settings, server, client = _serve(tmp_path)
    guest = FakeGuest(str(client.base_url), _token(settings))
    guest.start()
    try:
        _wait_until(lambda: client.get("/api/state").json()["guest"]["connected"])
        assert client.post("/api/teach/start", json={"name": "book_invoice", "example": {"a": 1}}).status_code == 200
        assert client.post("/api/teach/stop").status_code == 200
        path = settings.skills / "book_invoice" / "skill.json"
        spec = json.loads(path.read_text(encoding="utf-8"))
        spec["rules"] = [
            {"id": "kept", "field": "supplier_no", "outcome": "rejected"},
            {"id": "gone", "field": "old_field", "outcome": "rejected"},
            {"id": "any", "outcome": "asks"},
        ]
        spec["words"] = {"title": "Kept"}
        spec["answers"] = [{"match": "*", "press": "Yes", "question": "Save?"}]
        spec["inputs"][0]["taught_by_person"] = ["NET14"]
        path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")

        assert client.post("/api/teach/start", json={"name": "book_invoice"}).status_code == 200
        stopped = client.post("/api/teach/stop")
        assert stopped.status_code == 200, stopped.text
        fresh = json.loads(path.read_text(encoding="utf-8"))
        assert [rule["id"] for rule in fresh["rules"]] == ["kept", "any"]
        assert fresh["words"] == {"title": "Kept"}
        assert "answers" not in fresh
        assert "taught_by_person" not in fresh["inputs"][0]
    finally:
        client.close()
        guest.stop()
        guest.close()
        stop_server(server)


def test_a_contract_that_does_not_compile_leaves_the_skill(tmp_path):
    settings, server, client = _serve(tmp_path)
    guest = FakeGuest(str(client.base_url), _token(settings))
    guest.start()
    try:
        _wait_until(lambda: client.get("/api/state").json()["guest"]["connected"])
        assert client.post("/api/teach/start", json={"name": "book_invoice", "title": "Book"}).status_code == 200
        assert client.post("/api/teach/stop").status_code == 200
        before = _skill_bytes(settings, "book_invoice")
        trace_before = (settings.skills / "book_invoice" / "trace.json").read_bytes()
        assert client.post("/api/teach/start", json={"name": "book_invoice", "title": "bad"}).status_code == 200
        failed = client.post("/api/teach/stop")
        assert failed.status_code == 400
        assert failed.json()["detail"] == "Unknown conversion 'nope'."
        assert _skill_bytes(settings, "book_invoice") == before
        assert (settings.skills / "book_invoice" / "trace.json").read_bytes() == trace_before
        assert client.get("/api/state").json()["teach"] is None
    finally:
        client.close()
        guest.stop()
        guest.close()
        stop_server(server)


def test_guest_update_comes_back_refuses_and_needs_the_token(tmp_path):
    settings, server, client = _serve(tmp_path)
    headers = {"X-Apprentice-Token": _token(settings)}
    guest = None
    try:
        missing = client.post("/guest/dev/update")
        assert missing.status_code == 401

        folder = settings.skills / "book_invoice"
        folder.mkdir(parents=True)
        (folder / "skill.json").write_text(
            json.dumps({"name": "book_invoice", "steps": [{"do": "press"}], "inputs": []}) + "\n",
            encoding="utf-8",
        )
        # No worker is connected, so the queue cannot take the record and the screen stays taken.
        queued = client.post("/api/skills/book_invoice/run", json={"supplier_no": "1"})
        assert queued.status_code == 200, queued.text
        _wait_until(
            lambda: client.get("/api/state").json()["screen"].startswith("1 record waits")
        )
        busy = client.post("/guest/dev/update", headers=headers)
        assert busy.status_code == 409
        assert "1 record waits in the queue" in busy.json()["detail"]
        client.post("/api/jobs/clear")

        guest = FakeGuest(str(client.base_url), _token(settings))
        guest.start()
        _wait_until(lambda: client.get("/api/state").json()["guest"]["connected"])
        updated = client.post("/guest/dev/update", headers=headers)
        assert updated.status_code == 200, updated.text
        assert updated.json()["ok"] is True
        assert updated.json()["boot"] != "boot-1"
    finally:
        client.close()
        if guest is not None:
            guest.stop()
            guest.close()
        stop_server(server)


def test_guest_update_504_when_the_worker_never_returns(tmp_path):
    settings, server, client = _serve(tmp_path)
    guest = FakeGuest(str(client.base_url), _token(settings))
    guest.update_returns = False
    guest.start()
    headers = {"X-Apprentice-Token": _token(settings)}
    try:
        _wait_until(lambda: client.get("/api/state").json()["guest"]["connected"])
        failed = client.post("/guest/dev/update", headers=headers)
        assert failed.status_code == 504
        assert failed.json()["detail"] == (
            "The worker took the new files but did not come back. "
            "Look at the worker window in Windows (start-worker.cmd)."
        )
    finally:
        client.close()
        guest.stop()
        guest.close()
        stop_server(server)


def test_real_trace_binds_twelve_inputs(tmp_path):
    import apprentice.understand as understand

    analyze = getattr(understand, "analyze", None)
    if not callable(analyze) or analyze is _analyze:
        pytest.skip("understand.analyze is not written yet")
    settings = _settings(tmp_path)
    core = __import__("apprentice.service", fromlist=["Apprentice"]).Apprentice(
        settings, GuestLink(), Store(settings.database)
    )
    trace = json.loads((REPO / "tests" / "traces" / "real_tab.json").read_text(encoding="utf-8-sig"))
    example = json.loads((REPO / "data" / "example_record.json").read_text(encoding="utf-8-sig"))
    import asyncio

    contract = asyncio.run(core.learn("book_invoice", trace, example, "Book an invoice"))
    assert len(contract["inputs"]) == 12
