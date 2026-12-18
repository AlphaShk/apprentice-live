"""Call cases (issue #24): rows 12 to 16 of data/invoices.csv, E012 and E002, every refusal,
the jobs that give no case, and an application that speaks English."""

from __future__ import annotations

import copy
import csv
import json
from pathlib import Path

import pytest

from apprentice import understand
from apprentice.voice.cases import (
    ALREADY_DECIDED, HOLD, NEED_OPTION, NEED_VALUE, NO_ALWAYS, NOT_A_DECISION, NOT_OFFERED,
    USE_APPLICATION, Refused, Relay, case_from_job, decision_to_retry,
)

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = json.loads((ROOT / "data" / "example_record.json").read_text(encoding="utf-8"))
with (ROOT / "data" / "invoices.csv").open(encoding="utf-8", newline="") as fh:
    ROWS = list(csv.DictReader(fh))  # ROWS[0] is row 1

SETTINGS = {
    "book_invoice": {
        "app_language": "de",
        "summary_fields": ["supplier_name", "invoice_no", "net_amount"],
        "never_always": ["*Freigabe*"],
    }
}

W101 = "W101: Betrag über Freigabegrenze (10.000,00).\r\nTrotzdem buchen?"
E012 = "Fehler E012: IBAN ungültig (Prüfziffer)."

# What the research battery observed on the real FIBU-EINGANG (research.py writes these).
RULES = [
    {"id": "E002", "field": "supplier_no", "outcome": "rejected", "tried": {"supplier_no": "9998"},
     "app_says": "Fehler E002: Lieferant 9998 nicht im Stamm.", "source": "observed"},
    {"id": "E012", "field": "iban", "outcome": "rejected", "tried": {"iban": "AT001904300234573201"},
     "app_says": E012, "source": "observed"},
    {"id": "E013", "field": None, "outcome": "rejected", "tried": {},
     "app_says": "Fehler E013: Beleg RE-2026-1187 für Lieferant 4711 bereits gebucht.",
     "source": "observed"},
    {"id": "W101", "field": "net_amount", "outcome": "asks", "tried": {"net_amount": "12000.00"},
     "app_says": W101, "buttons": ["Ja", "Nein"], "source": "observed"},
]


@pytest.fixture(scope="module")
def base_spec():
    trace = json.loads((ROOT / "tests" / "traces" / "real_tab.json").read_text(encoding="utf-8"))
    spec = understand.analyze(trace, EXAMPLE, "book_invoice")
    spec["rules"] = copy.deepcopy(RULES)
    return spec


@pytest.fixture
def spec(base_spec):
    return copy.deepcopy(base_spec)


def row(n: int) -> dict:
    return dict(ROWS[n - 1])


def job(record: dict, status: str, **fields) -> dict:
    base = {
        "id": "job-1", "skill": "book_invoice", "batch": "", "status": status, "record": record,
        "screen_values": {}, "answers": [], "problems": [], "message": "", "reference": "",
        "data": {}, "log": [], "screenshot": "", "stage": "app", "attempts": 1,
        "created": "2026-12-18T13:00:00Z", "started": "2026-12-18T13:00:01Z",
        "finished": "2026-12-18T13:00:09Z",
    }
    base.update(fields)
    return base


def intake_job(spec: dict, record: dict) -> dict:
    """What service._run stores when prepare finds problems."""
    values, problems = understand.prepare(spec, record)
    assert problems, "this record should need a person"
    return job(record, "needs_review", stage="intake", problems=problems,
               message=problems[0]["message"], screen_values=values, started="")


def question_job(record: dict, question: str = W101, buttons=("Ja", "Nein")) -> dict:
    return job(record, "needs_review", message=question, data={
        "question": question, "buttons": list(buttons), "declined_with": "Nein",
        "note": "", "dialog_title": "FIBU-EINGANG", "screenshot": "", "blocked": False})


def mismatch_job(record: dict, field: str, label: str, app_value: str, sent_value: str) -> dict:
    message = (f"The app shows '{app_value}' in {label} but the record says '{sent_value}'. "
               "Nothing was saved.")
    return job(record, "needs_review", message=message, data={
        "field": field, "label": label, "app_value": app_value, "sent_value": sent_value})


def decide(case, decision, the_job, spec) -> Relay:
    return decision_to_retry(case, decision, the_job, spec)


# --- row 12: the ambiguous date --------------------------------------------------------------

def test_row_12_ambiguous_date_offers_both_readings(spec):
    the_job = intake_job(spec, row(12))
    case = case_from_job(the_job, spec, SETTINGS)
    assert case["kind"] == "format" and case["route"] == "submitter"
    assert case["answer"] == "option"
    assert case["options"] == [
        {"say": "2026-12-03", "say_en": None, "send": "2026-12-03"},
        {"say": "2026-03-12", "say_en": None, "send": "2026-03-12"},
    ]
    assert case["field"] == "invoice_date" and case["label"] == "BelDat"
    assert case["value"] == "03/12/2026"
    assert case["text"] == the_job["problems"][0]["message"]
    assert case["text_source"] == "service" and case["text_en"] is None
    assert case["summary"] == "Papier & Druck Wien, PD-2026-0431, 75.50"
    assert case["app_language"] == "de"
    assert case["may_always"] is False
    assert case["id"] == "job-1" and case["skill"] == "book_invoice"
    assert case["since"] == "2026-12-18T13:00:09Z"
    assert set(case) == {"id", "skill", "kind", "route", "summary", "app_language", "text",
                         "text_source", "text_en", "field", "label", "value", "answer",
                         "options", "may_always", "since"}


def test_row_12_decision_sets_the_date_and_the_record_then_passes(spec):
    the_job = intake_job(spec, row(12))
    case = case_from_job(the_job, spec, SETTINGS)
    relay = decide(case, {"option": "2026-12-03", "always": False, "call_id": "c1",
                          "heard": "the third of December"}, the_job, spec)
    assert relay.call == "retry"
    assert relay.body == {"record": {**row(12), "invoice_date": "2026-12-03"}}
    assert understand.prepare(spec, relay.body["record"])[1] == []


@pytest.mark.parametrize("value", ["13/12/2026", "12/12/2026", "2026/12/03", "31/02/2026", "Dec 3"])
def test_other_format_problems_ask_for_a_value(spec, value):
    the_job = intake_job(spec, {**row(12), "invoice_date": value})
    case = case_from_job(the_job, spec, SETTINGS)
    assert case["kind"] == "format" and case["answer"] == "value" and case["options"] == []
    relay = decide(case, {"value": " 2026-12-13 ", "always": False}, the_job, spec)
    assert relay == Relay("retry", {"record": {**row(12), "invoice_date": "2026-12-13"}})


def test_both_readings_only_when_the_record_form_is_iso(spec):
    date = next(i for i in spec["inputs"] if i["name"] == "invoice_date")
    date["transform"] = [{"op": "date", "in": "DD.MM.YYYY", "out": "DD.MM.YYYY"}]
    case = case_from_job(intake_job(spec, row(12)), spec, SETTINGS)
    assert case["kind"] == "format" and case["answer"] == "value"


def test_strftime_iso_label_counts_as_iso(spec):
    date = next(i for i in spec["inputs"] if i["name"] == "invoice_date")
    date["transform"] = [{"op": "date", "in": "%Y-%m-%d", "out": "%d.%m.%Y"}]
    case = case_from_job(intake_job(spec, row(12)), spec, SETTINGS)
    assert [o["send"] for o in case["options"]] == ["2026-12-03", "2026-03-12"]


# --- row 13: NET14 nobody taught -------------------------------------------------------------

def test_row_13_unmapped_goes_to_the_expert_with_the_screen_options(spec):
    the_job = intake_job(spec, row(13))
    case = case_from_job(the_job, spec, SETTINGS)
    assert case["kind"] == "unmapped" and case["route"] == "expert" and case["answer"] == "option"
    assert [o["send"] for o in case["options"]] == [
        "sofort netto", "14 Tage netto", "30 Tage netto", "14 Tage 2 % Skonto"]
    assert all(o["say"] == o["send"] and o["say_en"] is None for o in case["options"])
    assert case["field"] == "payment_terms" and case["label"] == "ZlgBed"
    assert case["value"] == "NET14" and case["text_source"] == "service"
    assert case["may_always"] is False
    relay = decide(case, {"option": "14 Tage netto", "always": False}, the_job, spec)
    assert relay == Relay("retry", {"mapping": {"field": "payment_terms", "code": "NET14",
                                                "option": "14 Tage netto"}})


# --- row 14: the gross amount the app computes differently -----------------------------------

def test_row_14_mismatch_offers_the_application_value_in_record_form(spec):
    the_job = mismatch_job(row(14), "gross_amount", "Brutto", "600,00", "650,00")
    case = case_from_job(the_job, spec, SETTINGS)
    assert case["kind"] == "mismatch" and case["route"] == "expert" and case["answer"] == "option"
    assert [o["send"] for o in case["options"]] == [USE_APPLICATION, HOLD]
    assert "600,00" in case["options"][0]["say"]
    assert case["text"] == the_job["message"] and case["text_source"] == "service"
    assert case["field"] == "gross_amount" and case["label"] == "Brutto"
    assert case["value"] == "650.00"
    relay = decide(case, {"option": USE_APPLICATION, "always": False}, the_job, spec)
    assert relay == Relay("retry", {"record": {**row(14), "gross_amount": "600.00"}})


@pytest.mark.parametrize("shown, back", [
    ("15.000,00", "15000.00"), ("15000,00", "15000.00"), ("0,50", "0.50"), ("-1.234,50", "-1234.50"),
])
def test_decimal_mismatch_undoes_the_separators(spec, shown, back):
    the_job = mismatch_job(row(15), "gross_amount", "Brutto", shown, "15.000,00")
    case = case_from_job(the_job, spec, SETTINGS)
    relay = decide(case, {"option": USE_APPLICATION}, the_job, spec)
    assert relay.body["record"]["gross_amount"] == back


@pytest.mark.parametrize("shown", ["600", "600,0", "6.00,00", "1,234.00", "abc", "", "   ", "00,50"])
def test_decimal_mismatch_that_needs_a_guess_offers_only_hold(spec, shown):
    the_job = mismatch_job(row(14), "gross_amount", "Brutto", shown, "650,00")
    case = case_from_job(the_job, spec, SETTINGS)
    assert [o["send"] for o in case["options"]] == [HOLD]
    with pytest.raises(Refused) as refused:
        decide(case, {"option": USE_APPLICATION}, the_job, spec)
    assert refused.value.status == 422 and refused.value.say == NOT_OFFERED


def test_hold_dismisses_the_record(spec):
    the_job = mismatch_job(row(14), "gross_amount", "Brutto", "600,00", "650,00")
    case = case_from_job(the_job, spec, SETTINGS)
    assert decide(case, {"option": HOLD, "always": False}, the_job, spec) == Relay("dismiss", None)


def test_mismatch_on_a_field_with_another_op_offers_only_hold(spec):
    the_job = mismatch_job(row(14), "invoice_date", "BelDat", "10.12.2026", "10.12.2026")
    case = case_from_job(the_job, spec, SETTINGS)
    assert [o["send"] for o in case["options"]] == [HOLD]


def test_mismatch_on_a_field_the_skill_does_not_know_offers_only_hold(spec):
    the_job = mismatch_job(row(14), "nonsense", "X", "1", "2")
    case = case_from_job(the_job, spec, SETTINGS)
    assert [o["send"] for o in case["options"]] == [HOLD]
    assert case["label"] == "X"


# --- row 15: W101, an approval ---------------------------------------------------------------

def test_row_15_question_relays_the_application_words_and_never_always(spec):
    the_job = question_job(row(15))
    case = case_from_job(the_job, spec, SETTINGS)
    assert case["kind"] == "question" and case["route"] == "expert" and case["answer"] == "option"
    assert case["text"] == W101 and case["text_source"] == "application" and case["text_en"] is None
    assert case["options"] == [{"say": "Ja", "say_en": None, "send": "Ja"},
                               {"say": "Nein", "say_en": None, "send": "Nein"}]
    assert case["may_always"] is False  # *Freigabe*
    assert case["field"] is None and case["label"] is None and case["value"] is None
    relay = decide(case, {"option": "Ja", "always": False, "heard": "yes, book it"}, the_job, spec)
    assert relay == Relay("retry", {"answer": {"question": W101, "press": "Ja", "always": False}})
    with pytest.raises(Refused) as refused:
        decide(case, {"option": "Ja", "always": True}, the_job, spec)
    assert refused.value.status == 422 and refused.value.say == NO_ALWAYS


def test_a_question_that_is_no_approval_may_be_always(spec):
    question = "Lieferant hat offene Gutschriften.\r\nTrotzdem buchen?"
    the_job = question_job(row(15), question)
    case = case_from_job(the_job, spec, SETTINGS)
    assert case["may_always"] is True
    relay = decide(case, {"option": "Ja", "always": True}, the_job, spec)
    assert relay.body == {"answer": {"question": question, "press": "Ja", "always": True}}


@pytest.mark.parametrize("question", [
    "Amount above the approval limit. Book anyway?", "Credit LIMIT reached. Continue?",
    "Betrag über Freigabegrenze. Trotzdem?",
])
def test_default_never_always_patterns_ignore_case(spec, question):
    case = case_from_job(question_job(row(15), question), spec, {})
    assert case["may_always"] is False


# --- row 16: name and number do not belong together ------------------------------------------

def test_row_16_text_mismatch_offers_the_application_text_as_it_is(spec):
    the_job = mismatch_job(row(16), "supplier_name", "LiefNr (filled in by the app)",
                           "Elektro Novak KG", "Holzbau Maier GmbH")
    case = case_from_job(the_job, spec, SETTINGS)
    assert [o["send"] for o in case["options"]] == [USE_APPLICATION, HOLD]
    assert case["value"] == "Holzbau Maier GmbH"
    relay = decide(case, {"option": USE_APPLICATION}, the_job, spec)
    assert relay.body == {"record": {**row(16), "supplier_name": "Elektro Novak KG"}}


# --- E012 and E002: refused, but the submitter can fix it ------------------------------------

def test_row_8_e012_is_refused_fixable(spec):
    the_job = job(row(8), "rejected", message=E012, data={"dialog_title": "FIBU-EINGANG"})
    case = case_from_job(the_job, spec, SETTINGS)
    assert case["kind"] == "refused_fixable" and case["route"] == "submitter"
    assert case["answer"] == "value" and case["options"] == []
    assert case["text"] == E012 and case["text_source"] == "application" and case["text_en"] is None
    assert case["field"] == "iban" and case["label"] == "IBAN"
    assert case["value"] == "AT483200000012345865"
    assert case["summary"] == "Elektro Novak KG, EN-88240, 310.00"
    relay = decide(case, {"value": "AT483200000012345864", "always": False}, the_job, spec)
    assert relay == Relay("retry", {"record": {**row(8), "iban": "AT483200000012345864"}})


def test_row_9_e002_matches_the_rule_seen_with_another_number(spec):
    message = "Fehler E002: Lieferant 9999 nicht im Stamm."
    the_job = job(row(9), "rejected", message=message)
    case = case_from_job(the_job, spec, SETTINGS)
    assert case["kind"] == "refused_fixable" and case["field"] == "supplier_no"
    assert case["value"] == "9999" and case["text"] == message
    assert case["summary"] == "XX-1, 100.00"  # the empty name is left out
    relay = decide(case, {"value": "4712"}, the_job, spec)
    assert relay.body["record"]["supplier_no"] == "4712"


@pytest.mark.parametrize("n, message", [
    (10, "Fehler E013: Beleg EN-88213 für Lieferant 4712 bereits gebucht."),  # rule names no field
    (11, "Fehler E015: Lieferant 4799 gesperrt - keine Buchung möglich."),   # no rule seen
])
def test_rejections_that_are_not_fixable_give_no_case(spec, n, message):
    assert case_from_job(job(row(n), "rejected", message=message), spec, SETTINGS) is None


def test_a_rule_on_a_check_field_or_unknown_field_gives_no_case(spec):
    spec["rules"] = [
        {"outcome": "rejected", "field": "gross_amount", "app_says": E012},
        {"outcome": "rejected", "field": "nope", "app_says": E012},
        {"outcome": "asks", "field": "iban", "app_says": E012},
        {"outcome": "rejected", "field": "iban", "app_says": ""},
    ]
    assert case_from_job(job(row(8), "rejected", message=E012), spec, SETTINGS) is None


# --- missing ---------------------------------------------------------------------------------

def test_missing_value_goes_to_the_submitter(spec):
    record = {**row(1), "iban": ""}
    the_job = intake_job(spec, record)
    case = case_from_job(the_job, spec, SETTINGS)
    assert case["kind"] == "missing" and case["route"] == "submitter" and case["answer"] == "value"
    assert case["field"] == "iban" and case["value"] == ""
    relay = decide(case, {"value": "AT483200000012345864"}, the_job, spec)
    assert relay.body == {"record": {**row(1), "iban": "AT483200000012345864"}}


def test_missing_field_absent_from_the_record(spec):
    record = {k: v for k, v in row(1).items() if k != "iban"}
    case = case_from_job(intake_job(spec, record), spec, SETTINGS)
    assert case["kind"] == "missing" and case["value"] is None


# --- jobs that give no case ------------------------------------------------------------------

@pytest.mark.parametrize("status", ["queued", "running", "ok", "error", "dismissed"])
def test_jobs_not_waiting_for_a_person_give_no_case(spec, status):
    assert case_from_job(job(row(1), status, message=E012), spec, SETTINGS) is None


def test_problems_only_the_review_page_can_sort_out_give_no_case(spec):
    unknown = intake_job(spec, {**row(13), "po_number": "4500012"})
    assert {p["kind"] for p in unknown["problems"]} == {"unknown_field", "unmapped"}
    assert case_from_job(unknown, spec, SETTINGS) is None
    incomplete = job(row(1), "needs_review", stage="intake",
                     problems=[{"field": None, "kind": "incomplete", "message": "x"}])
    assert case_from_job(incomplete, spec, SETTINGS) is None
    option = job(row(1), "needs_review", stage="intake", problems=[
        {"field": "payment_terms", "kind": "option", "value": "NET99", "message": "x",
         "options": ["sofort netto"]}])
    assert case_from_job(option, spec, SETTINGS) is None


def test_app_stage_review_without_question_or_mismatch_gives_no_case(spec):
    expected = job(row(1), "needs_review", message="Expected the app to ask ... but it did not",
                   data={"expected_dialog": "Beleg buchen?"})
    assert case_from_job(expected, spec, SETTINGS) is None
    no_buttons = question_job(row(15), buttons=())
    assert case_from_job(no_buttons, spec, SETTINGS) is None


def test_unmapped_without_options_gives_no_case(spec):
    the_job = job(row(13), "needs_review", stage="intake", problems=[
        {"field": "payment_terms", "kind": "unmapped", "value": "NET14", "message": "x",
         "options": []}])
    assert case_from_job(the_job, spec, SETTINGS) is None


def test_bad_input_gives_no_case(spec):
    assert case_from_job(None, spec, SETTINGS) is None
    assert case_from_job(job(row(1), "needs_review"), None, SETTINGS) is None


# --- refusals --------------------------------------------------------------------------------

@pytest.fixture
def row13(spec):
    the_job = intake_job(spec, row(13))
    return case_from_job(the_job, spec, SETTINGS), the_job


@pytest.mark.parametrize("decision, say", [
    ({"option": "15 Tage netto"}, NOT_OFFERED),
    ({"option": "14 tage netto"}, NOT_OFFERED),
    ({"option": "14 Tage netto", "always": True}, NO_ALWAYS),
    ({"option": "14 Tage netto", "always": "no"}, NOT_A_DECISION),
    ({"value": "14 Tage netto"}, NEED_OPTION),
    ({"option": 14}, NEED_OPTION),
    ({}, NEED_OPTION),
    ("14 Tage netto", NOT_A_DECISION),
])
def test_option_refusals(spec, row13, decision, say):
    case, the_job = row13
    with pytest.raises(Refused) as refused:
        decide(case, decision, the_job, spec)
    assert refused.value.status == 422 and refused.value.say == say == str(refused.value)


@pytest.mark.parametrize("decision, say", [
    ({"value": ""}, NEED_VALUE),
    ({"value": "   "}, NEED_VALUE),
    ({"value": 4712}, NEED_VALUE),
    ({"option": "AT48"}, NEED_VALUE),
    ({"value": "AT48", "always": True}, NO_ALWAYS),
])
def test_value_refusals(spec, decision, say):
    the_job = job(row(8), "rejected", message=E012)
    case = case_from_job(the_job, spec, SETTINGS)
    with pytest.raises(Refused) as refused:
        decide(case, decision, the_job, spec)
    assert refused.value.status == 422 and refused.value.say == say


@pytest.mark.parametrize("status", ["queued", "running", "ok", "error", "dismissed"])
def test_a_record_no_longer_waiting_is_409(spec, row13, status):
    case, the_job = row13
    with pytest.raises(Refused) as refused:
        decide(case, {"option": "14 Tage netto"}, {**the_job, "status": status}, spec)
    assert refused.value.status == 409 and refused.value.say == ALREADY_DECIDED


def test_the_job_record_is_not_changed(spec):
    the_job = job(row(8), "rejected", message=E012)
    before = copy.deepcopy(the_job)
    case = case_from_job(the_job, spec, SETTINGS)
    decide(case, {"value": "AT483200000012345864"}, the_job, spec)
    assert the_job == before


# --- settings and an English application -----------------------------------------------------

def test_without_settings_the_defaults_apply(spec):
    case = case_from_job(intake_job(spec, row(12)), spec, {})
    assert case["app_language"] == "unknown"
    assert case["summary"] == "4720, PD-2026-0431, 03/12/2026"  # first three required inputs


def test_an_english_application_needs_no_rendering(spec):
    settings = {"book_invoice": {"app_language": "en", "never_always": []}}
    question = "Amount above approval limit (10,000.00).\r\nBook anyway?"
    case = case_from_job(question_job(row(15), question, ("Yes", "No")), spec, settings)
    assert case["app_language"] == "en" and case["text_source"] == "application"
    assert case["text"] == question and case["text_en"] is None
    assert [(o["say"], o["say_en"], o["send"]) for o in case["options"]] == [
        ("Yes", None, "Yes"), ("No", None, "No")]
    assert case["may_always"] is True  # this skill lists no never_always pattern
    assert case["summary"] == "4733, AL-55090, 2026-12-11"  # no summary_fields: defaults
