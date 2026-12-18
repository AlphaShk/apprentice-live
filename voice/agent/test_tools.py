"""The agents' tools against a fake voice gateway (httpx MockTransport): no LiveKit, no model."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tools  # noqa: E402
from tools import CallTools, Gateway  # noqa: E402

KEY = "test-key"


def _case(case_id: str, **extra) -> dict:
    case = {
        "id": case_id, "skill": "book_invoice", "kind": "question", "route": "expert",
        "summary": f"Elektro Novak KG, invoice {case_id}, 420.00", "app_language": "de",
        "text": "Zahlungsbedingung NET14 unbekannt. Als 14 Tage netto buchen?",
        "text_source": "application", "text_en": "Payment term NET14 unknown. Book as 14 days net?",
        "field": None, "label": "Combo2", "value": None, "answer": "option",
        "options": [{"say": "Ja", "say_en": "Yes", "send": "Ja"},
                    {"say": "Nein", "say_en": "No", "send": "Nein"}],
        "may_always": True, "since": "2026-12-18T10:00:00Z",
    }
    case.update(extra)
    return case


def _value_case(case_id: str, **extra) -> dict:
    fields = dict(kind="missing", route="submitter", field="invoice_date", label="BelDat",
                  text="'invoice_date' (BelDat): Required field is missing.", text_source="service",
                  text_en=None, answer="value", options=[], may_always=False)
    fields.update(extra)
    return _case(case_id, **fields)


class FakeGateway:
    def __init__(self, cases: list[dict]):
        self.cases = {c["id"]: c for c in cases}
        self.requests: list[tuple[str, str, object]] = []
        self.decide_answer: dict[str, tuple[int, dict]] = {}
        self.record_answer: dict[str, dict] = {}
        self.problems: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-voice-key") == KEY
        body = json.loads(request.content) if request.content else None
        path = request.url.path
        self.requests.append((request.method, path, body))
        parts = path.strip("/").split("/")
        if request.method == "GET" and parts[:2] == ["voice", "cases"] and len(parts) == 3:
            case = self.cases.get(parts[2])
            if case is None:
                return httpx.Response(404, json={"ok": False, "say": "This record does not wait for a call."})
            return httpx.Response(200, json={"ok": True, "say": "x", "case": case})
        if request.method == "POST" and parts[-1] == "decide":
            status, answer = self.decide_answer.get(parts[2], (200, {"ok": True, "status": "ok",
                                                                  "say": "It is entered; the reference is B-1."}))
            if status == 200 and answer.get("status") == "ok":
                self.cases.pop(parts[2], None)
            return httpx.Response(status, json=answer)
        if request.method == "GET" and parts[:2] == ["voice", "records"]:
            return httpx.Response(200, json=self.record_answer[parts[2]])
        if request.method == "POST" and parts[-1] == "check":
            return httpx.Response(200, json={"ok": True, "say": "x", "fits": not self.problems,
                                             "problems": self.problems})
        if request.method == "POST" and path == "/voice/calls":
            return httpx.Response(200, json={"ok": True, "say": "logged"})
        return httpx.Response(404, json={"ok": False, "say": "There is no such gateway route."})

    def sent(self, method: str, ending: str) -> list[object]:
        return [b for m, p, b in self.requests if m == method and p.endswith(ending)]


def _call(fake: FakeGateway, case_ids: list[str], route: str = "expert") -> CallTools:
    gateway = Gateway(8770, KEY, transport=httpx.MockTransport(fake.handler))
    return CallTools(gateway, "apprentice-expert-abc123", route, case_ids)


def run(coro):
    return asyncio.run(coro)


# --- start, next_case, end ---------------------------------------------------------------------

def test_start_drops_closed_cases_and_logs_the_start():
    fake = FakeGateway([_case("aa"), _case("cc")])
    call = _call(fake, ["aa", "bb", "cc"])
    assert run(call.start()) == 2
    assert fake.sent("POST", "/voice/calls") == [{"event": "start", "session": "apprentice-expert-abc123",
                                                   "route": "expert", "cases": ["aa", "bb", "cc"]}]


def test_next_case_keeps_the_room_order_then_done():
    fake = FakeGateway([_case("aa"), _case("bb")])
    call = _call(fake, ["bb", "aa"])

    async def go():
        await call.start()
        return [await call.next_case(), await call.next_case(), await call.next_case()]
    first, second, third = run(go())
    assert first["case"]["id"] == "bb" and first["left_after_this"] == 1
    assert second["case"]["id"] == "aa" and second["left_after_this"] == 0
    assert third == {"ok": True, "done": True, "say": tools.ALL_DONE}


def test_next_case_skips_a_case_decided_elsewhere():
    fake = FakeGateway([_case("aa"), _case("bb")])
    call = _call(fake, ["aa", "bb"])

    async def go():
        await call.start()
        del fake.cases["aa"]  # decided on the review page meanwhile
        return await call.next_case()
    assert run(go())["case"]["id"] == "bb"


def test_the_case_hides_the_control_label():
    fake = FakeGateway([_case("aa")])
    call = _call(fake, ["aa"])

    async def go():
        await call.start()
        return await call.next_case()
    case = run(go())["case"]
    assert "label" not in case and "Combo2" not in json.dumps(case)


def test_end_call_posts_the_end_once():
    fake = FakeGateway([_case("aa")])
    call = _call(fake, ["aa"])

    async def go():
        await call.start()
        await call.end_call("all cases handled")
        await call.end_call("again")
    run(go())
    ends = [b for b in fake.sent("POST", "/voice/calls") if b["event"] == "end"]
    assert ends == [{"event": "end", "session": "apprentice-expert-abc123", "route": "expert",
                     "cases": ["aa"], "reason": "all cases handled"}]
    assert call.ended


def test_keyterms_hold_the_fixed_terms_and_the_options():
    fake = FakeGateway([_case("aa")])
    call = _call(fake, ["aa"])
    run(call.start())
    terms = call.keyterms()
    assert {"IBAN", "Beleg", "NET30", "Ja", "Nein"} <= set(terms)


# --- decide ------------------------------------------------------------------------------------

def _started(fake: FakeGateway, ids: list[str], route: str = "expert") -> CallTools:
    call = _call(fake, ids, route)
    run(call.start())
    return call


def test_decide_sends_exactly_the_decision():
    fake = FakeGateway([_case("aa")])
    call = _started(fake, ["aa"])
    answer = run(call.decide("aa", option="Ja", always=True, heard="yes, and always"))
    assert fake.sent("POST", "/decide") == [{"option": "Ja", "always": True,
                                             "call_id": "apprentice-expert-abc123", "heard": "yes, and always"}]
    assert answer["ok"] is True and answer["status"] == "ok" and "B-1" in answer["say"]


def test_decide_maps_the_english_choice_to_the_send_value():
    fake = FakeGateway([_case("aa")])
    call = _started(fake, ["aa"])
    run(call.decide("aa", option="yes", heard="yes"))
    assert fake.sent("POST", "/decide")[0]["option"] == "Ja"


def test_a_refusal_comes_back_as_a_normal_result():
    fake = FakeGateway([_case("aa")])
    fake.decide_answer["aa"] = (422, {"ok": False, "say": "That is not one of the choices I offered."})
    call = _started(fake, ["aa"])
    answer = run(call.decide("aa", option="Ja", heard="yes"))
    assert answer == {"ok": False, "say": "That is not one of the choices I offered."}


def test_already_decided_is_handled_and_not_offered_again():
    fake = FakeGateway([_case("aa")])
    fake.decide_answer["aa"] = (409, {"ok": False, "say": "This record was already decided."})
    call = _started(fake, ["aa"])

    async def go():
        await call.next_case()
        await call.decide("aa", option="Ja", heard="yes")
        call.queue.insert(0, "aa")
        return await call.next_case()
    assert run(go())["done"] is True


def test_running_then_record_status():
    fake = FakeGateway([_case("aa")])
    fake.decide_answer["aa"] = (200, {"ok": True, "status": "running", "id": "aa",
                                      "say": "It is being entered now; I will check again in a moment."})
    fake.record_answer["aa"] = {"ok": True, "status": "ok", "id": "aa", "reference": "B-7",
                                "say": "It is entered; the reference is B-7."}
    call = _started(fake, ["aa"])
    first = run(call.decide("aa", option="Ja", heard="yes"))
    assert first["status"] == "running" and "aa" not in call.handled
    second = run(call.record_status("aa"))
    assert second["status"] == "ok" and second["reference"] == "B-7" and "aa" in call.handled


def test_a_follow_up_question_comes_next():
    fake = FakeGateway([_case("aa"), _case("bb")])
    follow = _case("aa", text="W101: Betrag über Freigabegrenze. Trotzdem buchen?", may_always=False)
    fake.decide_answer["aa"] = (200, {"ok": True, "status": "needs_review", "id": "aa",
                                      "say": "It needs one more decision.", "case": follow})
    call = _started(fake, ["aa", "bb"])

    async def go():
        await call.next_case()
        answer = await call.decide("aa", option="Ja", heard="yes")
        fake.cases["aa"] = follow
        return answer, await call.next_case()
    answer, nxt = run(go())
    assert "next" in answer and "case" not in answer
    assert nxt["case"]["id"] == "aa" and nxt["case"]["may_always"] is False


def test_results_stay_small():
    fake = FakeGateway([_case("aa")])
    fake.decide_answer["aa"] = (200, {"ok": True, "status": "ok", "say": "It is entered.",
                                      "record": {"x": "y" * 50_000}})
    call = _started(fake, ["aa"])
    answer = run(call.decide("aa", option="Ja", heard="yes"))
    assert "record" not in answer and len(json.dumps(answer)) < 2_000


def test_a_dead_gateway_is_a_sentence_not_an_exception():
    def down(_request):
        raise httpx.ConnectError("refused")
    call = CallTools(Gateway(8770, KEY, transport=httpx.MockTransport(down)), "s", "expert", ["aa"])
    assert run(call.start()) == 0
    assert run(call.end_call("x"))["ok"] is True


# --- the tools never decide themselves (point 5) ---------------------------------------------

def test_no_default_option():
    fake = FakeGateway([_case("aa")])
    call = _started(fake, ["aa"])
    assert run(call.decide("aa", heard="hmm")) == {"ok": False, "say": tools.NEED_OPTION}
    assert fake.sent("POST", "/decide") == []


def test_no_option_that_was_not_offered_and_no_partial_match():
    fake = FakeGateway([_case("aa")])
    call = _started(fake, ["aa"])
    assert run(call.decide("aa", option="Vielleicht", heard="maybe"))["say"] == tools.NOT_OFFERED
    assert run(call.decide("aa", option="J", heard="j"))["say"] == tools.NOT_OFFERED
    assert fake.sent("POST", "/decide") == []


def test_no_always_unless_the_case_allows_it():
    fake = FakeGateway([_case("aa", may_always=False)])
    call = _started(fake, ["aa"])
    assert run(call.decide("aa", option="Ja", always=True, heard="yes always")) == {
        "ok": False, "say": tools.NO_ALWAYS}
    assert fake.sent("POST", "/decide") == []
    run(call.decide("aa", option="Ja", heard="yes"))
    assert fake.sent("POST", "/decide")[0]["always"] is False


def test_nothing_without_the_persons_words():
    fake = FakeGateway([_case("aa")])
    call = _started(fake, ["aa"])
    assert run(call.decide("aa", option="Ja", heard="  ")) == {"ok": False, "say": tools.NO_HEARD}
    assert fake.sent("POST", "/decide") == []


def test_heard_is_cut_to_200_characters():
    fake = FakeGateway([_case("aa")])
    call = _started(fake, ["aa"])
    run(call.decide("aa", option="Ja", heard="yes " * 100))
    assert len(fake.sent("POST", "/decide")[0]["heard"]) == 200


def test_no_value_that_was_not_checked():
    fake = FakeGateway([_value_case("dd")])
    call = _started(fake, ["dd"], route="submitter")
    assert run(call.decide("dd", value="2026-12-03", heard="the third of December")) == {
        "ok": False, "say": tools.CHECK_FIRST}
    assert run(call.decide("dd", value="", heard="hm")) == {"ok": False, "say": tools.NEED_VALUE}
    assert fake.sent("POST", "/decide") == []


def test_a_checked_value_is_sent_and_only_that_value():
    fake = FakeGateway([_value_case("dd")])
    call = _started(fake, ["dd"], route="submitter")
    assert run(call.check_value("dd", "2026-12-03"))["fits"] is True
    assert run(call.decide("dd", value="2026-12-04", heard="the fourth"))["say"] == tools.CHECK_FIRST
    run(call.decide("dd", value="2026-12-03", heard="the third of December"))
    assert fake.sent("POST", "/decide") == [{"value": "2026-12-03", "always": False,
                                             "call_id": "apprentice-expert-abc123",
                                             "heard": "the third of December"}]


def test_decide_refuses_a_case_of_another_call():
    fake = FakeGateway([_case("aa"), _case("zz")])
    call = _started(fake, ["aa"])
    assert run(call.decide("zz", option="Ja", heard="yes")) == {"ok": False, "say": tools.NOT_IN_CALL}


# --- check_value -------------------------------------------------------------------------------

def test_check_value_sends_only_the_cases_field():
    fake = FakeGateway([_value_case("dd")])
    call = _started(fake, ["dd"], route="submitter")
    run(call.check_value("dd", " 2026-12-03 "))
    assert fake.sent("POST", "/voice/skills/book_invoice/check") == [{"invoice_date": "2026-12-03"}]


def test_check_value_reports_only_the_cases_field_in_plain_words():
    fake = FakeGateway([_value_case("dd")])
    fake.problems = [
        {"field": "supplier_no", "kind": "missing", "message": "Required field 'supplier_no' (LiefNr) is missing."},
        {"field": "invoice_date", "kind": "format",
         "message": "'invoice_date' (BelDat): date '3.12.' is not in the taught format YYYY-MM-DD."},
    ]
    call = _started(fake, ["dd"], route="submitter")
    answer = run(call.check_value("dd", "3.12."))
    assert answer == {"ok": True, "fits": False,
                      "say": "date '3.12.' is not in the taught format YYYY-MM-DD."}
    assert "dd" not in call.checked


def test_check_value_ignores_the_other_fields_missing():
    fake = FakeGateway([_value_case("dd")])
    fake.problems = [{"field": "supplier_no", "kind": "missing", "message": "Required field is missing."}]
    call = _started(fake, ["dd"], route="submitter")
    assert run(call.check_value("dd", "2026-12-03"))["fits"] is True


def _iban_case(case_id: str) -> dict:
    return _value_case(case_id, kind="refused_fixable", field="iban", label="IBAN",
                       text="Fehler E012: IBAN ungültig (Prüfziffer).", text_source="application")


def test_a_misheard_iban_is_caught_before_the_service():
    fake = FakeGateway([_iban_case("ee")])
    call = _started(fake, ["ee"], route="submitter")
    doubled = run(call.check_value("ee", "AT4832000000012345864"))  # one zero too many
    assert doubled["fits"] is False and "21 characters" in doubled["say"] and "20" in doubled["say"]
    swapped = run(call.check_value("ee", "AT843200000012345864"))  # check digits swapped
    assert swapped == {"ok": True, "fits": False, "say": tools.IBAN_SUM}
    assert run(call.check_value("ee", "48 3200"))["say"] == tools.IBAN_FORM
    assert fake.sent("POST", "/check") == []
    assert "ee" not in call.checked


def test_a_valid_iban_is_checked_without_spaces_and_sent():
    fake = FakeGateway([_iban_case("ee")])
    call = _started(fake, ["ee"], route="submitter")
    assert run(call.check_value("ee", "at48 3200 0000 1234 5864"))["fits"] is True
    assert fake.sent("POST", "/check") == [{"iban": "AT483200000012345864"}]
    run(call.decide("ee", value="AT48 3200 0000 1234 5864", heard="A T 4 8, 3 2 0 0, ..."))
    assert fake.sent("POST", "/decide")[0]["value"] == "AT483200000012345864"


def test_check_value_is_only_for_value_cases():
    fake = FakeGateway([_case("aa")])
    call = _started(fake, ["aa"])
    assert run(call.check_value("aa", "Ja")) == {"ok": False, "say": tools.NOT_A_VALUE_CASE}
    assert fake.sent("POST", "/check") == []
