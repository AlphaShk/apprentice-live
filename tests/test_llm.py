"""llm.py: the model's reading of a taught task. The xAI API is replaced by a stand-in on a
local port, so no key and no network are needed."""

import copy
import json
import socket
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from apprentice import llm, transforms


@pytest.fixture(autouse=True)
def _canon(monkeypatch):
    # transforms.canon comes with B1; until it is in this checkout, a stand-in that is enough
    # for the codes used here.
    if not hasattr(transforms, "canon"):
        def canon(v):
            if v is None:
                return ""
            if isinstance(v, bool):
                return "true" if v else "false"
            if isinstance(v, float) and v.is_integer():
                return str(int(v))
            return str(v).strip()
        monkeypatch.setattr(transforms, "canon", canon, raising=False)


@dataclass
class FakeSettings:
    xai_api_key: str = "test-key"
    xai_base_url: str = ""
    xai_model: str = "grok-test"
    xai_timeout: float = 5.0
    llm: str = "auto"

    @property
    def model_enabled(self):
        return bool(self.xai_api_key) and self.llm != "off"


VAT = ["20 % Normalsatz", "13 % ermäßigt", "10 % ermäßigt", "0 % steuerfrei"]
TERMS = ["sofort netto", "14 Tage netto", "30 Tage netto", "14 Tage 2 % Skonto"]


def contract():
    return {
        "name": "book_invoice", "title": "book invoice", "description": "", "version": 1,
        "app": {"process": "FibuEingang", "window_title": "FIBU-EINGANG 2.3 - Mandant 001"},
        "inputs": [
            {"name": "supplier_no", "label": "LiefNr", "description": "", "type": "string", "required": True,
             "role": "input", "control": {"automation_id": "Text1"}, "transform": [], "options": None},
            {"name": "gross_amount", "label": "Brutto", "description": "", "type": "number", "required": False,
             "role": "check", "control": {"automation_id": "Text6"}, "transform": [], "options": None},
            {"name": "payment_terms", "label": "ZlgBed", "description": "", "type": "string", "required": True,
             "role": "input", "control": {"automation_id": "Combo2"},
             "transform": [{"op": "map", "map": {"NET30": "30 Tage netto"}}], "options": TERMS},
            {"name": "vat_rate", "label": "USt", "description": "", "type": "number", "required": True,
             "role": "input", "control": {"automation_id": "Combo1"}, "transform": [{"op": "text"}],
             "options": VAT},
        ],
        "ignored_inputs": ["currency"],
        "steps": [
            {"do": "type", "target": {"automation_id": "Text1"}, "input": "supplier_no", "value": "4711", "label": "LiefNr"},
            {"do": "select", "target": {"automation_id": "Combo2"}, "input": "payment_terms", "value": "30 Tage netto", "label": "ZlgBed"},
            {"do": "expect", "target": {"automation_id": "Text6"}, "input": "gross_amount", "value": "1.481,40", "label": "Brutto"},
        ],
        "success": {"target": {"automation_id": "StatusBar1"}, "example": "Beleg 2026-000001 gebucht.", "regex": "x"},
        "answers": [], "notes": [], "rules": [{"id": "E012", "field": "iban"}],
        "understanding": {"engine": "offline matcher", "summary": ["Twelve fields bound."]},
    }


TRACE = {
    "initial": {"windows": [{"key": "main", "main": True, "controls": [
        {"key": "main/Text1", "automation_id": "Text1", "name": "&LiefNr:", "control_type": "Edit"},
        {"key": "main/Combo2", "automation_id": "Combo2", "name": "ZlgBed:", "control_type": "ComboBox", "options": TERMS},
        {"key": "main/Label1", "automation_id": "Label1", "name": "LiefNr:", "control_type": "Text"},
    ]}]},
    "events": [{"type": "window_opened", "window": {"main": False, "text": "Beleg buchen?",
                                                    "buttons": [{"name": "Yes"}, {"name": "No"}]}}],
}
EXAMPLE = {"supplier_no": "4711", "payment_terms": "NET30", "gross_amount": 1481.40}


def reading(**over):
    r = {
        "title": "Book an incoming supplier invoice",
        "description": "Enters one supplier invoice into FIBU-EINGANG and posts it.",
        "fields": [
            {"name": "supplier_no", "rename_to": None, "description": "Supplier number in the ledger."},
            {"name": "payment_terms", "rename_to": None, "description": "Payment terms code.",
             "lookup": {"NET14": "14 Tage netto", "NET0": "sofort netto", "NET30": "sofort netto",
                        "SK14": "14 Tage 2 % Skonto", "BOGUS": "60 Tage netto"}},
        ],
        "summary": ["Books one invoice.", "Gross is computed by the app."],
    }
    r.update(over)
    return r


# --- apply_reading -----------------------------------------------------------------------

def test_words_are_applied():
    out = llm.apply_reading(contract(), reading(), names_from_screen=False, engine="grok-test")
    assert out["title"] == "Book an incoming supplier invoice"
    assert out["description"].startswith("Enters one supplier invoice")
    f = {x["name"]: x for x in out["inputs"]}
    assert f["supplier_no"]["description"] == "Supplier number in the ledger."
    assert out["understanding"] == {"engine": "grok-test", "summary": ["Books one invoice.", "Gross is computed by the app."]}


def test_proposed_codes_are_stored_not_used():
    out = llm.apply_reading(contract(), reading(), names_from_screen=False)
    op = next(x for x in out["inputs"] if x["name"] == "payment_terms")["transform"][0]
    # The demonstrated pair is untouched and is the only code prepare will use.
    assert op["map"] == {"NET30": "30 Tage netto"}
    # Proposals point at real options; NET30 (demonstrated) and BOGUS (no such option) are not kept.
    assert op["proposed_by_model"] == {"NET14": "14 Tage netto", "NET0": "sofort netto", "SK14": "14 Tage 2 % Skonto"}
    assert any("proposed 3 codes" in n and "not used until a person confirms" in n for n in out["notes"])


def test_demonstrated_code_is_never_overridden_case_insensitively():
    r = reading(fields=[{"name": "payment_terms", "lookup": {"net30": "sofort netto"}}])
    out = llm.apply_reading(contract(), r, names_from_screen=False)
    op = next(x for x in out["inputs"] if x["name"] == "payment_terms")["transform"][0]
    assert op["map"] == {"NET30": "30 Tage netto"}
    assert "proposed_by_model" not in op
    assert out["notes"] == []


def test_codes_are_canonical_and_proposals_accumulate():
    spec = contract()
    r = reading(fields=[{"name": "vat_rate", "lookup": {"20.0": "20 % Normalsatz", "13": "13 % ermäßigt"}}])
    out = llm.apply_reading(spec, r, names_from_screen=False)
    out = llm.apply_reading(out, reading(fields=[{"name": "vat_rate", "lookup": {"20": "0 % steuerfrei", "10": "10 % ermäßigt"}}]),
                            names_from_screen=False)
    field = next(x for x in out["inputs"] if x["name"] == "vat_rate")
    op = next(o for o in field["transform"] if o["op"] == "map")
    assert op["proposed_by_model"] == {"20": "20 % Normalsatz", "13": "13 % ermäßigt", "10": "10 % ermäßigt"}


def test_text_only_dropdown_gets_identity_map_to_hold_proposals():
    out = llm.apply_reading(contract(), reading(fields=[{"name": "vat_rate", "lookup": {"20": "20 % Normalsatz"}}]),
                            names_from_screen=False)
    field = next(x for x in out["inputs"] if x["name"] == "vat_rate")
    assert field["transform"] == [{"op": "map", "map": {o: o for o in VAT}, "proposed_by_model": {"20": "20 % Normalsatz"}}]


def test_lookup_ignored_for_fields_without_options():
    out = llm.apply_reading(contract(), reading(fields=[{"name": "supplier_no", "lookup": {"1": "x"}}]), names_from_screen=False)
    assert next(x for x in out["inputs"] if x["name"] == "supplier_no")["transform"] == []


def test_behaviour_never_changes():
    spec = contract()
    out = llm.apply_reading(spec, reading(
        fields=[{"name": "supplier_no", "rename_to": "vendor", "description": "x", "transform": [{"op": "upper"}],
                 "required": False, "role": "check"},
                {"name": "invented_field", "description": "made up"}],
        steps=[], rules=[], answers=[{"match": "*", "press": "Yes"}], success=None), names_from_screen=False)
    assert out["steps"] == spec["steps"] and out["rules"] == spec["rules"] and out["answers"] == spec["answers"]
    assert out["success"] == spec["success"]
    f = next(x for x in out["inputs"] if x["name"] == "supplier_no")
    assert f["transform"] == [] and f["required"] is True and f["role"] == "input"
    assert [x["name"] for x in out["inputs"]] == [x["name"] for x in spec["inputs"]]  # no rename with an example


def test_original_contract_is_not_modified():
    spec = contract()
    before = copy.deepcopy(spec)
    llm.apply_reading(spec, reading(), names_from_screen=True)
    assert spec == before


def test_rename_only_without_example_and_only_valid_free_names():
    r = reading(fields=[
        {"name": "supplier_no", "rename_to": "vendor_number"},
        {"name": "payment_terms", "rename_to": "currency"},       # taken by an ignored input
        {"name": "vat_rate", "rename_to": "Vat Rate"},            # not snake_case
        {"name": "gross_amount", "rename_to": "vendor_number"},   # already given to another field
    ])
    out = llm.apply_reading(contract(), r, names_from_screen=True)
    assert [x["name"] for x in out["inputs"]] == ["vendor_number", "gross_amount", "payment_terms", "vat_rate"]
    assert out["steps"][0]["input"] == "vendor_number"
    assert out["steps"][2]["input"] == "gross_amount"


def test_limits():
    r = reading(title="T" * 200, description="D " * 400, summary=["a", "b", "c", "d", "e", "f", "g", 7],
                fields=[{"name": "supplier_no", "description": "x" * 900}])
    out = llm.apply_reading(contract(), r, names_from_screen=False)
    assert len(out["title"]) == 80 and len(out["description"]) <= 400
    assert out["understanding"]["summary"] == ["a", "b", "c", "d", "e", "f"]
    assert len(out["inputs"][0]["description"]) == 400


def test_wrong_shape_raises():
    with pytest.raises(ValueError):
        llm.apply_reading(contract(), ["not", "a", "dict"], names_from_screen=False)
    with pytest.raises(ValueError):
        llm.apply_reading(contract(), {"fields": "nope"}, names_from_screen=False)


# --- parse_reply and context -------------------------------------------------------------

def test_parse_reply_takes_the_first_object_span():
    assert llm.parse_reply('Sure!\n```json\n{"title": "x", "fields": [{"a": {}}]}\n```') == {"title": "x", "fields": [{"a": {}}]}
    with pytest.raises(ValueError):
        llm.parse_reply("no json here")


def test_context_holds_what_the_prompt_promises():
    ctx = llm.build_context(contract(), TRACE, EXAMPLE, names_from_screen=False)
    assert ctx["application_window"] == "FIBU-EINGANG 2.3 - Mandant 001"
    assert ctx["names_from_screen"] is False and ctx["example_record"] == EXAMPLE
    assert {"id": "Text1", "type": "Edit", "caption": "LiefNr"} in ctx["screen_controls"]
    assert all(c["type"] != "Text" for c in ctx["screen_controls"])
    terms = next(f for f in ctx["draft_fields"] if f["name"] == "payment_terms")
    assert terms["demonstrated_lookup"] == {"NET30": "30 Tage netto"} and terms["options"] == TERMS
    assert terms["example_incoming"] == "NET30" and terms["shown_on_screen"] == "30 Tage netto"
    gross = next(f for f in ctx["draft_fields"] if f["name"] == "gross_amount")
    assert gross["role"] == "filled in by the application itself"
    assert ctx["dialogs_seen"] == [{"text": "Beleg buchen?", "buttons": ["Yes", "No"]}]
    assert ctx["confirmation"] == "Beleg 2026-000001 gebucht."
    json.dumps(ctx)  # it is sent as one JSON message


# --- enrich: switched off, fallback ------------------------------------------------------

def test_disabled_without_key_or_when_off():
    out = llm.enrich(contract(), TRACE, EXAMPLE, FakeSettings(xai_api_key=""),
                     ask=lambda *a: pytest.fail("the model must not be asked"))
    assert out["understanding"]["engine"] == "offline matcher"
    assert out["understanding"]["summary"][-1].startswith("No model key configured")
    out = llm.enrich(contract(), TRACE, EXAMPLE, FakeSettings(llm="off"),
                     ask=lambda *a: pytest.fail("the model must not be asked"))
    assert "switched off" in out["understanding"]["summary"][-1]


@pytest.mark.parametrize("reply", ["no json at all", '{"fields": "nope"}', "[1, 2]"])
def test_any_failure_falls_back_to_the_proven_contract(reply):
    spec = contract()
    out = llm.enrich(spec, TRACE, EXAMPLE, FakeSettings(), ask=lambda ctx, s: (reply, "grok-test"))
    expected = copy.deepcopy(spec)
    assert out["inputs"] == expected["inputs"] and out["title"] == expected["title"]
    assert out["understanding"]["engine"] == "offline matcher"
    assert out["notes"][-1].startswith("Model reading skipped (") and out["notes"][-1].endswith("using the demonstration alone.")


def test_exception_message_is_cut():
    def boom(ctx, s):
        raise TimeoutError("x" * 500)
    out = llm.enrich(contract(), TRACE, EXAMPLE, FakeSettings(), ask=boom)
    note = out["notes"][-1]
    assert note.startswith("Model reading skipped (TimeoutError: ") and note.count("x") == 160


def test_names_from_screen_follows_the_example():
    seen = {}

    def ask(ctx, s):
        seen["names"] = ctx["names_from_screen"]
        return json.dumps(reading(fields=[{"name": "supplier_no", "rename_to": "vendor_number"}])), "grok-test"
    out = llm.enrich(contract(), TRACE, {}, FakeSettings(), ask=ask)
    assert seen["names"] is True and out["inputs"][0]["name"] == "vendor_number"
    out = llm.enrich(contract(), TRACE, EXAMPLE, FakeSettings(), ask=ask)
    assert seen["names"] is False and out["inputs"][0]["name"] == "supplier_no"


# --- transport, against a stand-in for the xAI API ---------------------------------------

class StandIn:
    """Answers /chat/completions and /responses like the xAI API, or fails on request."""

    def __init__(self, chat="ok", responses="ok", text='{"title": "From the stand-in", "fields": []}'):
        self.chat, self.responses, self.text = chat, responses, text
        self.calls = []
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stand_in.calls.append((self.path, body, self.headers.get("Authorization")))
                mode = stand_in.chat if self.path.endswith("/chat/completions") else stand_in.responses
                if mode != "ok":
                    self.send_response(int(mode))
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"error": {"message": "stand-in says %s" % mode}}).encode())
                    return
                if self.path.endswith("/chat/completions"):
                    payload = {"id": "c1", "object": "chat.completion", "created": 0, "model": body["model"],
                               "choices": [{"index": 0, "finish_reason": "stop",
                                            "message": {"role": "assistant", "content": stand_in.text}}]}
                else:
                    payload = {"id": "r1", "object": "response", "created_at": 0, "model": body["model"],
                               "status": "completed", "output": [{"type": "message", "id": "m1", "status": "completed",
                               "role": "assistant", "content": [{"type": "output_text", "text": stand_in.text,
                                                                 "annotations": []}]}],
                               "parallel_tool_calls": False, "tool_choice": "auto", "tools": []}
                data = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d/v1" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def stand_in():
    servers = []

    def make(**kw):
        s = StandIn(**kw)
        servers.append(s)
        return s
    yield make
    for s in servers:
        s.close()


def test_chat_completions_first(stand_in):
    s = stand_in()
    text, model = llm.ask_model({"x": 1}, FakeSettings(xai_base_url=s.url))
    assert model == "grok-test" and "From the stand-in" in text
    assert [c[0] for c in s.calls] == ["/v1/chat/completions"]
    path, body, auth = s.calls[0]
    assert auth == "Bearer test-key" and body["model"] == "grok-test"
    assert body["messages"][0] == {"role": "system", "content": llm.SYSTEM}
    assert json.loads(body["messages"][1]["content"]) == {"x": 1}


def test_responses_api_when_chat_fails(stand_in):
    s = stand_in(chat="404")
    text, _ = llm.ask_model({"x": 1}, FakeSettings(xai_base_url=s.url))
    assert "From the stand-in" in text
    assert [c[0] for c in s.calls] == ["/v1/chat/completions", "/v1/responses"]


def test_both_fail_raises_the_first_error(stand_in):
    import openai
    s = stand_in(chat="400", responses="500")
    with pytest.raises(openai.BadRequestError):
        llm.ask_model({"x": 1}, FakeSettings(xai_base_url=s.url))
    assert len(s.calls) == 2  # no retries


def test_connection_error_is_raised_at_once():
    import openai
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()  # nothing listens here now
    with pytest.raises(openai.APIConnectionError):
        llm.ask_model({"x": 1}, FakeSettings(xai_base_url="http://127.0.0.1:%d/v1" % port))


def test_enrich_end_to_end_through_the_stand_in(stand_in):
    s = stand_in(chat="503", text="Here you go: " + json.dumps(reading()))
    out = llm.enrich(contract(), TRACE, EXAMPLE, FakeSettings(xai_base_url=s.url))
    assert out["title"] == "Book an incoming supplier invoice"
    assert out["understanding"]["engine"] == "grok-test"
    op = next(x for x in out["inputs"] if x["name"] == "payment_terms")["transform"][0]
    assert op["map"] == {"NET30": "30 Tage netto"} and "NET14" in op["proposed_by_model"]


def test_enrich_with_the_api_down_still_teaches():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    out = llm.enrich(contract(), TRACE, EXAMPLE, FakeSettings(xai_base_url="http://127.0.0.1:%d/v1" % port))
    assert out["understanding"]["engine"] == "offline matcher"
    assert "APIConnectionError" in out["notes"][-1]


def test_enrich_async_runs_in_a_thread():
    import asyncio
    main = threading.get_ident()
    seen = {}

    def ask(ctx, s):
        seen["thread"] = threading.get_ident()
        return json.dumps(reading()), "grok-test"
    out = asyncio.run(llm.enrich_async(contract(), TRACE, EXAMPLE, FakeSettings(), ask=ask))
    assert seen["thread"] != main and out["title"] == "Book an incoming supplier invoice"
