"""The connector: tools from the running service, results an agent can act on, the real protocol."""

from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import replace
from pathlib import Path

import httpx

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))

from apprentice import mcp_server
from apprentice.mcp_server import Backend, call_tool, describe_skill, list_tools, summarize
from fake_guest import free_port
from test_research_run import EXAMPLE, running, write_skill


def _port(client) -> int:
    return int(str(client.base_url).rstrip("/").rsplit(":", 1)[1])


def _with_backend(port: int, work, transport=None):
    async def go():
        backend = Backend(port, transport=transport)
        try:
            return await work(backend)
        finally:
            await backend.close()

    return asyncio.run(go())


def _call(port: int, name: str, args: dict | None = None, transport=None):
    return _with_backend(port, lambda b: call_tool(b, name, args), transport)


# --- the description ----------------------------------------------------------------------


def _rule(i: int, meaning: str = "", says: str = "Fehler E012: IBAN ungültig (Prüfziffer).") -> dict:
    return {"id": f"E{i:03d}", "outcome": "rejected", "app_says": says, "meaning": meaning}


def test_description_has_outcomes_and_rules():
    text = describe_skill(
        {
            "title": "Book an incoming invoice",
            "description": "One supplier invoice into FIBU-EINGANG",
            "rules": [_rule(12), {"id": "W101", "outcome": "asks", "app_says": "Trotzdem buchen?", "meaning": "Over 10,000 euros needs approval."}],
        }
    )
    assert text.startswith("Book an incoming invoice. One supplier invoice into FIBU-EINGANG.")
    assert "every check the application makes still applies" in text
    for status in ("- ok:", "- rejected:", "- needs_review:", "- error:"):
        assert status in text
    assert "What the application was seen to do (each observed, with a recorded example):" in text
    assert '- E012, refused: "Fehler E012: IBAN ungültig (Prüfziffer)."' in text
    assert "- W101, asks a person: Over 10,000 euros needs approval." in text


def test_no_rules_section_without_rules():
    assert "What the application was seen to do" not in describe_skill({"title": "T"})


def test_at_most_twelve_rules():
    text = describe_skill({"title": "T", "rules": [_rule(i) for i in range(20)]})
    assert text.count("\n- E0") == 12


def test_long_rules_are_shortened_under_the_limit():
    long = " ".join(["The supplier's bank account must carry valid check digits"] * 6)
    text = describe_skill({"title": "T", "description": "D", "rules": [_rule(i, long) for i in range(30)]})
    assert len(text) <= 1950
    lines = [line for line in text.splitlines() if line.startswith("- E")]
    assert lines and all(len(line) >= 80 for line in lines)
    assert any(line.endswith(" ...") for line in lines)


# --- results ------------------------------------------------------------------------------


def test_summaries():
    ok = summarize({"id": "a", "status": "ok", "message": "Beleg 2026-000001 gebucht.", "reference": "2026-000001", "data": {}})
    assert ok == {
        "status": "ok",
        "message": "Beleg 2026-000001 gebucht.",
        "reference": "2026-000001",
        "record_id": "a",
        "next": "Done: tell the caller the reference.",
    }
    asked = summarize({"id": "b", "status": "needs_review", "message": "W101", "data": {"question": "Trotzdem buchen?", "buttons": ["Yes", "No"]}})
    assert asked["buttons"] == ["Yes", "No"]
    assert asked["next"].endswith("A person decides; relay their choice with apprentice_answer.")
    mismatch = summarize({"id": "c", "status": "needs_review", "data": {"field": "gross_amount", "app_value": "1.481,40", "sent_value": "1.500,00"}})
    assert mismatch["mismatch"] == {"field": "gross_amount", "application_shows": "1.481,40", "record_says": "1.500,00"}
    gone = summarize({"id": "d", "status": "error", "message": "boom", "data": {}}, connected=False)
    assert gone["next"].endswith("The Windows worker is not connected; nothing can be entered until it is.")


# --- against the service --------------------------------------------------------------------


def test_tools_and_skill_calls(tmp_path):
    with running(tmp_path) as (client, guest, _core, settings):
        spec = write_skill(settings)
        port = _port(client)
        tools = _with_backend(port, list_tools)
        assert [t["name"] for t in tools] == ["book_invoice", "apprentice_review_queue", "apprentice_record", "apprentice_answer"]
        assert tools[0]["input_schema"] == client.get("/api/skills/book_invoice").json()["schema"]
        assert tools[0]["description"] == describe_skill(spec)
        for fixed in tools[1:]:
            assert fixed["input_schema"]["additionalProperties"] is False

        booked, is_error = _call(port, "book_invoice", EXAMPLE)
        assert (booked["status"], is_error) == ("ok", False)
        assert booked["reference"] and booked["reference"] in booked["message"]

        refused, is_error = _call(port, "book_invoice", {**EXAMPLE, "invoice_no": "RE-9", "iban": "AT001904300234573201"})
        assert (refused["status"], is_error) == ("rejected", False)
        assert refused["message"] == "Fehler E012: IBAN ungültig (Prüfziffer)."

        mismatch, _ = _call(port, "book_invoice", {**EXAMPLE, "invoice_no": "RE-10", "supplier_name": "Someone Else"})
        assert mismatch["status"] == "needs_review"
        assert mismatch["mismatch"]["field"] == "supplier_name"

        asked, is_error = _call(port, "book_invoice", {**EXAMPLE, "invoice_no": "RE-11", "net_amount": 15000, "gross_amount": 18000})
        assert (asked["status"], is_error) == ("needs_review", False)
        assert asked["buttons"] == ["Yes", "No"]

        queue, _ = _call(port, "apprentice_review_queue")
        assert queue["count"] == 2
        assert {r["record_id"] for r in queue["records"]} == {mismatch["record_id"], asked["record_id"]}
        assert "do not try to resolve them yourself" in queue["next"]

        again, _ = _call(port, "apprentice_record", {"id": asked["record_id"]})
        assert again["question"] == asked["question"]
        unknown, is_error = _call(port, "apprentice_record", {"id": "nope"})
        assert is_error and unknown == "There is no record 'nope'."

        wrong, _ = _call(port, "apprentice_answer", {"id": asked["record_id"], "press": "Maybe"})
        assert wrong["refused"] == "'Maybe' is not one of the offered buttons: Yes, No."
        no_question, _ = _call(port, "apprentice_answer", {"id": mismatch["record_id"], "press": "Yes"})
        assert no_question["refused"].endswith("has no open question from the application.")
        answered, is_error = _call(port, "apprentice_answer", {"id": asked["record_id"], "press": "Yes"})
        assert (answered["status"], is_error) == ("ok", False)
        assert "W101" not in json.dumps(client.get("/api/skills/book_invoice").json()["spec"].get("answers") or [])

        guest.fail_script = "The control Text1 was not found."
        failed, is_error = _call(port, "book_invoice", {**EXAMPLE, "invoice_no": "RE-12"})
        assert is_error and failed["status"] == "error"
        assert "not connected" not in failed["next"]

        missing, is_error = _call(port, "no_such_skill", {})
        assert is_error and missing == "No tool named 'no_such_skill'. Call tools/list to see the skills."


def test_service_down():
    port = free_port()
    message, is_error = _call(port, "book_invoice", EXAMPLE)
    assert is_error
    assert message == f"The Apprentice service is not running on port {port}; start it with `apprentice serve`."
    tools = _with_backend(port, list_tools)
    assert [t["name"] for t in tools] == ["apprentice_review_queue", "apprentice_record", "apprentice_answer"]


def test_error_with_the_worker_gone_and_refusals():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/skills":
            return httpx.Response(200, json=[{"name": "book_invoice"}])
        if request.url.path == "/api/skills/book_invoice/run":
            assert request.url.params["wait"] == "true" and request.url.params["timeout"] == "90"
            if json.loads(request.content).get("bad"):
                return httpx.Response(400, json={"detail": "A record is a JSON object of field names and values."})
            return httpx.Response(200, json={"id": "x", "status": "error", "message": "The worker failed.", "data": {}})
        if request.url.path == "/api/state":
            return httpx.Response(200, json={"guest": {"connected": False}})
        return httpx.Response(404, json={"detail": "No such job."})

    transport = httpx.MockTransport(handler)
    result, is_error = _call(8765, "book_invoice", {"supplier_no": "4711"}, transport)
    assert is_error and result["next"].endswith("The Windows worker is not connected; nothing can be entered until it is.")
    refused, is_error = _call(8765, "book_invoice", {"bad": True}, transport)
    assert is_error
    assert refused == "The service refused the request (HTTP 400): A record is a JSON object of field names and values."


def test_end_to_end_over_stdio(tmp_path):
    with running(tmp_path) as (client, _guest, _core, settings):
        write_skill(settings)
        here = replace(settings, port=_port(client))
        tools = mcp_server.ask(here)
        assert "book_invoice" in [t["name"] for t in tools]
        answer = mcp_server.ask(here, "book_invoice", EXAMPLE)
        assert answer["is_error"] is False
        assert answer["result"]["status"] == "ok"
