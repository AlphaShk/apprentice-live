"""research.py: which experiments the battery plans, and how the application's answers become
rules with evidence. The service runs the probes; nothing here touches a screen."""

import copy
import json
from pathlib import Path

import pytest

from apprentice import research, transforms

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _canon(monkeypatch):
    # transforms.canon comes with B1; until it is in this checkout, a stand-in good enough here.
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


def field(name, label, chain=(), type_="string", role="input"):
    return {"name": name, "label": label, "type": type_, "role": role, "required": role == "input",
            "transform": list(chain), "control": {"automation_id": label}, "options": None}


VAT_MAP = {"20": "20 % Normalsatz", "13": "13 % ermäßigt", "10": "10 % ermäßigt", "0": "0 % steuerfrei"}
DEC = {"op": "decimal", "decimal_sep": ",", "thousands_sep": "", "places": 2}


def book_invoice():
    return {
        "name": "book_invoice",
        "app": {"process": "FibuEingang"},
        "inputs": [
            field("supplier_no", "LiefNr"),
            field("supplier_name", "Name", role="check"),
            field("invoice_no", "BelegNr"),
            field("invoice_date", "BelDat", [{"op": "date", "in": "YYYY-MM-DD", "out": "DD.MM.YYYY"}], "date"),
            field("net_amount", "Netto", [DEC], "number"),
            field("gross_amount", "Brutto", [dict(DEC, thousands_sep=".")], "number", role="check"),
            field("vat_rate", "USt", [{"op": "map", "map": VAT_MAP, "inferred": ["13", "10", "0"]}], "number"),
            field("payment_terms", "ZlgBed", [{"op": "map", "map": {"NET30": "30 Tage netto"},
                                                 "proposed_by_model": {"NET14": "14 Tage netto"}}]),
            field("cost_center", "KSt"),
            field("iban", "IBAN", [{"op": "strip_spaces"}, {"op": "upper"}]),
            field("description", "Text"),
            field("payment_block", "Zlg.sperre", [{"op": "bool"}], "boolean"),
        ],
        "ignored_inputs": ["currency"],
    }


EXAMPLE = json.loads((ROOT / "data" / "example_record.json").read_text(encoding="utf-8"))


# --- is_sandbox --------------------------------------------------------------------------

def test_demo_app_is_a_sandbox():
    assert research.is_sandbox({"app": {"process": "FibuEingang"}}, "")
    assert research.is_sandbox({"app": {"process": "fibueingang"}}, "")


def test_other_apps_only_when_listed():
    spec = {"app": {"process": "RealLedger"}}
    assert not research.is_sandbox(spec, "")
    assert not research.is_sandbox(spec, "OtherApp")
    assert research.is_sandbox(spec, "OtherApp, RealLedger")
    assert not research.is_sandbox({"app": {}}, "RealLedger")
    assert not research.is_sandbox({}, "")


def test_sandbox_list_from_environment(monkeypatch):
    monkeypatch.setenv("APPRENTICE_SANDBOX_APPS", "RealLedger")
    assert research.is_sandbox({"app": {"process": "RealLedger"}})
    monkeypatch.delenv("APPRENTICE_SANDBOX_APPS")
    assert not research.is_sandbox({"app": {"process": "RealLedger"}})


# --- plan_probes -------------------------------------------------------------------------

def test_book_invoice_gives_the_fifteen_experiments():
    probes = research.plan_probes(book_invoice(), EXAMPLE)
    assert [p["id"] for p in probes] == [
        "as_demonstrated", "sent_twice",
        "supplier_no:unknown_number",
        "invoice_date:long_ago", "invoice_date:far_ahead",
        "net_amount:zero", "net_amount:negative", "net_amount:hundredfold",
        "vat_rate:option_13", "vat_rate:option_10", "vat_rate:option_0",
        "cost_center:unknown_number",
        "iban:wrong_check_digits",
        "description:very_long",
        "payment_block:flipped",
    ]


def test_first_two_probes():
    first, second = research.plan_probes(book_invoice(), EXAMPLE)[:2]
    assert first["reset"] is True and second["reset"] is False
    assert first["record"] == second["record"]
    assert "currency" not in first["record"]  # only fields the contract knows
    assert first["record"]["gross_amount"] == 1481.40  # cross-checks are part of the demonstration
    assert first["field"] is None and first["tried"] == {}


def test_variations_leave_cross_checks_out_and_change_one_field():
    base = research.base_record(book_invoice(), EXAMPLE)
    assert "gross_amount" not in base and "supplier_name" not in base and "currency" not in base
    for p in research.plan_probes(book_invoice(), EXAMPLE)[2:]:
        assert p["reset"] is True
        changed = {k for k in base if p["record"][k] != base[k]}
        assert changed == {p["field"]} and p["tried"] == {p["field"]: p["record"][p["field"]]}
        assert p["why"]


def values():
    return {p["id"]: p["tried"] for p in research.plan_probes(book_invoice(), EXAMPLE)[2:]}


def test_variation_values():
    v = values()
    assert v["supplier_no:unknown_number"] == {"supplier_no": "9999"}
    assert v["invoice_date:long_ago"] == {"invoice_date": "2001-12-03"}
    assert v["invoice_date:far_ahead"] == {"invoice_date": "2035-12-03"}
    assert v["net_amount:zero"] == {"net_amount": 0.0}
    assert v["net_amount:negative"] == {"net_amount": -1234.5}
    assert v["net_amount:hundredfold"] == {"net_amount": 123450.0}
    assert v["vat_rate:option_0"] == {"vat_rate": 0}  # a number, as the caller sent 20
    assert type(v["vat_rate:option_13"]["vat_rate"]) is int
    assert v["cost_center:unknown_number"] == {"cost_center": "9999"}
    assert v["iban:wrong_check_digits"] == {"iban": "AT001904300234573201"}
    assert v["payment_block:flipped"] == {"payment_block": True}
    long = v["description:very_long"]["description"]
    assert len(long) > 120 and long.startswith("Bauholz Dezember Bauholz Dezember")


def test_codes_nobody_taught_are_not_tried():
    ids = [p["id"] for p in research.plan_probes(book_invoice(), EXAMPLE)]
    assert not any(i.startswith("payment_terms:") for i in ids)  # NET14 is only a proposal
    assert not any(i.startswith("invoice_no:") for i in ids)  # letters and digits: no variation


@pytest.mark.parametrize("value, suffix, expected", [
    ("AT001904300234573201", "wrong_check_digits", "AT011904300234573201"),
    ("9999", "unknown_number", "8888"),
    ("2026-01-31", "long_ago", "2001-01-28"),
    ("2026-02-29T10:00:00", "far_ahead", "2035-02-28T10:00:00"),
    ("1234.50", "hundredfold", "123450.00"),
    ("1234.50", "negative", "-1234.50"),
    ("1234", "zero", "0"),
    (1234, "hundredfold", 123400),
    ("ja", "flipped", False),
    (False, "flipped", True),
])
def test_single_variations(value, suffix, expected):
    kinds = {
        "wrong_check_digits": field("x", "X"), "unknown_number": field("x", "X"),
        "long_ago": field("x", "X", type_="date"), "far_ahead": field("x", "X", type_="date"),
        "hundredfold": field("x", "X", type_="number"), "negative": field("x", "X", type_="number"),
        "zero": field("x", "X", [DEC]), "flipped": field("x", "X", [{"op": "bool"}]),
    }
    got = {s: v for s, v, _ in research._variations(kinds[suffix], value)}
    assert got[suffix] == expected and type(got[suffix]) is type(expected)


def test_no_variation_for_short_or_odd_text():
    assert research._variations(field("x", "X"), "ab") == []
    assert research._variations(field("x", "X"), "RE-2026-1187") == []
    assert research._variations(field("x", "X", type_="date"), "03.12.2026") == []  # not ISO: not varied


# --- rule_from ---------------------------------------------------------------------------

def probe(pid="iban:wrong_check_digits", f="iban", tried=None):
    return {"id": pid, "field": f, "tried": tried or {"iban": "AT001904300234573201"},
            "why": "the same account number with wrong check digits", "record": {}, "reset": True}


def job(status, message="", data=None, stage="app", jid="90de6964c6", skill="book_invoice"):
    return {"id": jid, "skill": skill, "status": status, "message": message, "data": data or {},
            "stage": stage, "screenshot": "shot-1.png"}


def test_rejected_rule_quotes_the_app_and_takes_its_code():
    rule = research.rule_from(probe(), job("rejected", "Fehler E012:   IBAN ungültig\n(Prüfziffer)."))
    assert rule == {
        "id": "E012", "field": "iban", "tried": {"iban": "AT001904300234573201"},
        "what": "the same account number with wrong check digits", "outcome": "rejected",
        "app_says": "Fehler E012: IBAN ungültig (Prüfziffer).", "meaning": "",
        "evidence": {"record": "90de6964c6", "screenshot": "shot-1.png"}, "source": "observed",
    }


def test_question_rule_lists_buttons():
    q = "W101: Betrag über Freigabegrenze (123.450,00).\nTrotzdem buchen?"
    rule = research.rule_from(probe("net_amount:hundredfold", "net_amount"),
                              job("needs_review", "The app is asking.", {"question": q, "buttons": ["Yes", "No"]}))
    assert rule["outcome"] == "asks" and rule["id"] == "W101"
    assert rule["app_says"] == "W101: Betrag über Freigabegrenze (123.450,00). Trotzdem buchen?"
    assert rule["buttons"] == ["Yes", "No"]


def test_differs_and_stopped_and_probe_id_without_code():
    rule = research.rule_from(probe("net_amount:zero", "net_amount"),
                              job("needs_review", "The app shows 0,00 but the record says 1,00.", {"field": "gross_amount"}))
    assert rule["outcome"] == "differs" and rule["id"] == "net_amount:zero"
    rule = research.rule_from(probe("sent_twice", None, {}), job("needs_review", "No confirmation appeared."))
    assert rule["outcome"] == "stopped" and rule["field"] is None and "buttons" not in rule


def test_no_rule_when_accepted_or_not_at_the_app():
    assert research.rule_from(probe(), job("ok", "Beleg 2026-000002 gebucht.")) is None
    assert research.rule_from(probe(), job("rejected", "Fehler E012", stage="prepare")) is None
    assert research.rule_from(probe(), job("error", "Control not found")) is None


# --- merge_rules -------------------------------------------------------------------------

def rule(rid="E012", f="iban", meaning="", record="r1", tried=None, what="w1", says="Fehler E012: IBAN ungültig."):
    return {"id": rid, "field": f, "tried": tried or {"iban": "AT00"}, "what": what, "outcome": "rejected",
            "app_says": says, "meaning": meaning, "evidence": {"record": record, "screenshot": ""}, "source": "observed"}


def test_newer_replaces_older_but_keeps_meaning_and_field():
    old = [rule(meaning="The check digits of the IBAN are verified.", record="r1")]
    new = [rule(f=None, record="r2", tried={"iban": "AT01"}, what="w2")]
    out = research.merge_rules(old, new)
    assert len(out) == 1
    assert out[0]["evidence"]["record"] == "r2" and out[0]["tried"] == {"iban": "AT01"}
    assert out[0]["meaning"] == "The check digits of the IBAN are verified." and out[0]["field"] == "iban"


def test_own_meaning_wins_and_same_record_keeps_the_observation():
    old = [rule(meaning="old", record="r1", tried={"iban": "AT00"}, what="battery")]
    new = [rule(meaning="new reading", record="r1", tried={"iban": "x"}, what="agent")]
    out = research.merge_rules(old, new)
    assert out[0]["meaning"] == "new reading" and out[0]["tried"] == {"iban": "AT00"} and out[0]["what"] == "battery"


def test_different_field_or_id_is_another_rule():
    out = research.merge_rules([rule()], [rule(f="cost_center"), rule(rid="E013")])
    assert [(r["id"], r["field"]) for r in out] == [("E012", "iban"), ("E012", "cost_center"), ("E013", "iban")]


def test_merge_does_not_modify_its_inputs():
    old, new = [rule(meaning="m")], [rule(f=None, record="r2")]
    a, b = copy.deepcopy(old), copy.deepcopy(new)
    research.merge_rules(old, new)
    assert old == a and new == b


# --- check_evidence ----------------------------------------------------------------------

def test_evidence_accepted_when_quoted_from_a_record_at_the_app():
    research.check_evidence(rule(says="E012:  IBAN ungültig"), job("rejected", "Fehler E012: IBAN ungültig (Prüfziffer).", jid="r1"), "book_invoice")
    q = {"question": "W101: Betrag über Freigabegrenze.\nTrotzdem buchen?"}
    research.check_evidence(rule(says="Freigabegrenze. Trotzdem"), job("needs_review", "asks", q, jid="r1"), "book_invoice")


@pytest.mark.parametrize("the_job, says, words", [
    (None, "Fehler E012", "There is no record"),
    (job("rejected", "Fehler E012", skill="other"), "Fehler E012", "belongs to the task 'other'"),
    (job("rejected", "Fehler E012", stage="prepare"), "Fehler E012", "never reached the application"),
    (job("rejected", "Fehler E012"), "E01", "at least 4 characters"),
    (job("rejected", "Fehler E012: IBAN ungültig."), "Fehler E013", "does not show the application saying"),
])
def test_evidence_refused(the_job, says, words):
    with pytest.raises(research.EvidenceRefused, match=words):
        research.check_evidence(rule(says=says), the_job, "book_invoice")
