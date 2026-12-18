"""understand.py on small hand-made traces: labels, steps, bindings, cross-checks, success, prepare."""

from __future__ import annotations

import pytest

from apprentice import understand
from apprentice.understand import (
    analyze,
    bind_inputs,
    candidate_chains,
    clean_label,
    complete_map,
    derive_steps,
    json_schema,
    label_for,
    prepare,
    success_regex,
    target_of,
)

MAIN = {"key": "main", "title": "App", "class_name": "Form", "main": True}
DIALOG = {"key": "#32770|App", "title": "App", "class_name": "#32770", "main": False}
VAT = ["20 % Normalsatz", "13 % ermaessigt", "10 % ermaessigt", "0 % steuerfrei"]
TERMS = ["sofort netto", "14 Tage netto", "30 Tage netto", "14 Tage 2 % Skonto"]


def ctl(aid, ctype="Edit", name="", rect=(300, 100, 100, 30), window=MAIN, **extra):
    item = {"key": f"{window['key']}/{aid}", "automation_id": aid, "name": name, "control_type": ctype,
            "rect": list(rect)}
    item.update(extra)
    return item


def trace(controls, events):
    return {
        "version": 1,
        "app": {"process": "App", "exe": "C:\\app.exe", "window_title": "App"},
        "initial": {"windows": [dict(MAIN, controls=controls)]},
        "events": events,
    }


def tgt(control, window=MAIN):
    return {"key": control["key"], "automation_id": control["automation_id"], "name": control["name"],
            "control_type": control["control_type"], "window": window}


def change(control, new, by="user", old=""):
    return {"type": "change", "target": tgt(control), "old": old, "new": new, "by": by}


def key(name, control=None, mods=None, window=MAIN):
    event = {"type": "key", "key": name, "mods": mods or []}
    if control is not None:
        event["target"] = tgt(control, window)
    return event


def click(control, window=MAIN):
    return {"type": "click", "button": "left", "target": tgt(control, window)}


def opened(text="Beleg buchen?"):
    return {"type": "window_opened", "window": dict(DIALOG, text=text, buttons=[
        {"name": "Yes", "automation_id": "6"}, {"name": "No", "automation_id": "7"}])}


def closed():
    return {"type": "window_closed", "window": dict(DIALOG)}


# --- labels and targets ------------------------------------------------------------------

def test_clean_label():
    assert clean_label("&LiefNr:") == "LiefNr"
    assert clean_label("Neu   F2") == "Neu F2"
    assert clean_label("&Speichern\tCtrl+S") == "Speichern"
    assert clean_label(None) == ""


def test_label_for_prefers_own_name_then_caption_on_the_row_then_above():
    controls = understand.all_controls(trace([
        ctl("Label1", "Text", "Kunde:", rect=(100, 100, 80, 30)),
        ctl("Text1", rect=(200, 100, 100, 30)),
        ctl("Label2", "Text", "Ort", rect=(400, 50, 80, 20)),
        ctl("Text2", rect=(400, 72, 100, 30)),
        ctl("Text3", name="Betrag:", rect=(200, 200, 100, 30)),
        ctl("Command1", "Button", "&OK", rect=(200, 300, 100, 30)),
    ], []))
    assert label_for(controls["main/Text1"], controls) == "Kunde"
    assert label_for(controls["main/Text2"], controls) == "Ort"
    assert label_for(controls["main/Text3"], controls) == "Betrag"
    assert label_for(controls["main/Command1"], controls) == "OK"


def test_label_for_skips_a_caption_that_belongs_to_an_earlier_field_on_the_row():
    controls = understand.all_controls(trace([
        ctl("Label1", "Text", "PLZ / Ort:", rect=(100, 100, 80, 30)),
        ctl("Text1", rect=(200, 100, 60, 30)),
        ctl("Text2", rect=(280, 100, 150, 30)),
    ], []))
    assert label_for(controls["main/Text1"], controls) == "PLZ / Ort"
    assert label_for(controls["main/Text2"], controls) == ""


def test_target_of_reads_index_and_falls_back_to_type_and_position():
    assert target_of({"key": "main/Text1#2", "automation_id": "Text1", "name": "X", "control_type": "Edit"}) == {
        "key": "main/Text1#2", "automation_id": "Text1", "name": "X", "control_type": "Edit", "index": 2}
    assert target_of({"key": "main/Edit[3]", "automation_id": "", "name": "Kunde", "control_type": "Edit"}) == {
        "key": "main/Edit[3]", "automation_id": "", "name": "", "control_type": "Edit", "index": 3}


# --- derive_steps ------------------------------------------------------------------------

def test_derive_steps_kinds_typos_tab_and_dialog_click():
    text1, combo, check = ctl("Text1", name="Kunde:"), ctl("Combo1", "ComboBox", "USt:", options=VAT), ctl(
        "Check1", "CheckBox", "Sperre", value="off")
    neu, buchen = ctl("Command1", "Button", "Neu   F2"), ctl("Command2", "Button", "Buchen")
    yes = {"key": "#32770|App/6", "automation_id": "6", "name": "Yes", "control_type": "Button"}
    t = trace([text1, combo, check, neu, buchen], [
        click(neu),
        change(text1, "471"),
        key("TAB", text1),
        change(combo, "20 % Normalsatz"),
        change(text1, "4711"),
        key("SPACE", check),
        change(check, "on"),
        click(buchen),
        opened(),
        click(yes, DIALOG),
        closed(),
    ])
    steps, app_changes, last_user = derive_steps(t, understand.all_controls(t))
    assert [s["do"] for s in steps] == ["press", "type", "select", "check", "press", "dialog"]
    assert steps[1]["value"] == "4711" and steps[1]["label"] == "Kunde"
    assert steps[0]["label"] == "Neu F2"
    assert steps[5] == {"do": "dialog", "title": "App", "text": "Beleg buchen?", "event": 9,
                        "press": {"automation_id": "6", "name": "Yes"}, "label": "Yes"}
    assert app_changes == [] and last_user == 9


def test_derive_steps_keys_menu_and_dialog_key_without_target():
    text1 = ctl("Text1", name="Kunde:")
    datei = ctl("Item1", "MenuItem", "&Datei")
    save = ctl("Item2", "MenuItem", "&Speichern\tCtrl+S")
    ok = ctl("Command1", "Button", "OK")
    t = trace([text1, datei, save, ok], [
        click(datei), click(save),
        change(text1, "x"),
        key("S", text1, mods=["ctrl"]),
        key("ENTER", ok),
        opened(),
        key("ENTER"),
        closed(),
    ])
    steps, _, _ = derive_steps(t, understand.all_controls(t))
    assert steps[0] == {"do": "menu", "path": ["Datei", "Speichern*"], "label": "Datei > Speichern", "event": 0}
    assert steps[2] == {"do": "key", "key": "S", "mods": ["ctrl"], "label": "CTRL+S", "event": 3}
    assert steps[3]["do"] == "press" and steps[3]["label"] == "OK"
    assert steps[4]["do"] == "dialog" and steps[4]["key"] == "ENTER" and steps[4]["text"] == "Beleg buchen?"


def test_clicks_in_an_open_drop_down_list_are_ignored():
    item = {"key": "list/1", "automation_id": "", "name": "13 %", "control_type": "ListItem",
            "window": {"key": "list", "class_name": "ComboLBox", "main": False}}
    t = trace([], [{"type": "click", "button": "left", "target": item}])
    steps, _, _ = derive_steps(t, {})
    assert steps == []


def _tab(name):
    return {"key": f"main/TabItem:{name}", "automation_id": "", "name": name, "control_type": "TabItem",
            "rect": [300 + 60 * len(name), 40, 60, 20]}


def _customer_trace():
    name1 = ctl("txtName1", name="Name 1", rect=(300, 100, 200, 24))
    terms = ctl("cboTerms", "ComboBox", "Pmt. Terms", rect=(300, 100, 200, 24),
                options=["N14 - Net 14 days", "N30 - Net 30 days"])
    general, billing = _tab("General"), _tab("Billing")
    return trace([name1, general, billing], [
        change(name1, "Weber KG"),
        click(general),
        click(billing),
        click(billing),
        change(terms, "N30 - Net 30 days"),
        key("F2"),
    ])


def test_a_click_on_a_tab_is_kept_as_a_step_once():
    t = _customer_trace()
    steps, _, _ = derive_steps(t, understand.all_controls(t))
    assert [s["do"] for s in steps] == ["type", "tab", "tab", "select", "key"]
    assert steps[2] == {"do": "tab", "label": "Billing", "event": 2, "target": {
        "key": "main/TabItem:Billing", "automation_id": "", "name": "Billing", "control_type": "TabItem", "index": 1}}
    assert steps[1]["label"] == "General"


def test_a_tab_step_survives_the_analysis_and_does_not_count_as_completing():
    spec = analyze(_customer_trace(), {"company": "Weber KG", "terms": "N30 - Net 30 days"}, "new_customer")
    assert [s["do"] for s in spec["steps"]] == ["type", "tab", "tab", "select", "key"]
    assert {i["name"] for i in spec["inputs"]} == {"company", "terms"}
    assert not understand.completes_something({"steps": [s for s in spec["steps"] if s["do"] == "tab"]})


# --- candidate chains and binding --------------------------------------------------------

def test_candidate_chains_ranks_in_order_tried():
    assert candidate_chains("4711", "4711", "type")[0] == ([{"op": "text"}], 100)
    dates = candidate_chains("03/03/2026", "2026-03-03", "type")
    assert dates[0] == ([{"op": "date", "in": "DD/MM/YYYY", "out": "YYYY-MM-DD"}], 84)
    nbsp = candidate_chains(1481.40, "1\u00a0481,40", "type")
    assert nbsp == [([{"op": "decimal", "decimal_sep": ",", "thousands_sep": "\u00a0", "places": 2}], 84)]
    assert candidate_chains(True, "on", "check") == [([{"op": "bool"}], 90)]
    assert candidate_chains("x", "on", "check") == []


def test_bind_inputs_proves_a_drop_down_code_by_a_shared_number():
    combo = ctl("Combo1", "ComboBox", "USt:", options=VAT)
    t = trace([combo], [change(combo, "20 % Normalsatz")])
    controls = understand.all_controls(t)
    steps, _, _ = derive_steps(t, controls)
    bound = bind_inputs(steps, {"vat": 0.2}, controls)
    assert bound[0]["field"] == "vat" and bound[0]["chain"] == [{"op": "map", "map": {"0.2": "20 % Normalsatz"}}]
    assert complete_map(bound[0]["chain"], VAT) == [{"op": "map", "map": {
        "0.2": VAT[0], "0.13": VAT[1], "0.1": VAT[2], "0": VAT[3]}, "inferred": ["0.13", "0.1", "0"]}]


def test_complete_map_leaves_a_lookup_without_a_number_pattern_alone():
    chain = [{"op": "map", "map": {"NET30": "30 Tage netto"}}]
    assert complete_map(chain, TERMS) == chain
    vat = complete_map([{"op": "map", "map": {"20": VAT[0]}}], VAT)
    assert vat[0]["map"] == {"20": VAT[0], "13": VAT[1], "10": VAT[2], "0": VAT[3]}


def test_last_free_drop_down_is_bound_by_elimination_with_a_note():
    combo = ctl("Combo1", "ComboBox", "Art:", options=["Ware", "Dienstleistung"])
    neu = ctl("Command1", "Button", "Neu")
    t = trace([combo, neu], [change(combo, "Dienstleistung"), click(neu)])
    spec = analyze(t, {"kind": "S"}, "kind_task")
    field = spec["inputs"][0]
    assert field["source"] == "by elimination"
    assert field["transform"] == [{"op": "map", "map": {"S": "Dienstleistung"}}]
    assert any("only one left" in n for n in spec["notes"])


# --- analyze -----------------------------------------------------------------------------

def _invoice_trace(leave="TAB"):
    supplier = ctl("Text1", name="LiefNr:")
    name = ctl("Text2", name="LiefNr:", rect=(420, 100, 200, 30))
    net = ctl("Text5", name="Netto:", rect=(300, 200, 100, 30))
    gross = ctl("Text6", name="Brutto:", rect=(300, 250, 100, 30))
    fixed = ctl("Text7", name="Mandant:", rect=(300, 300, 100, 30))
    buchen = ctl("Command2", "Button", "Buchen")
    status = ctl("StatusBar1", "StatusBar", "Bereit.")
    events = [
        change(supplier, "4711"),
        key(leave, supplier) if leave != "click" else click(net),
        change(name, "Holzbau Maier GmbH", by="app"),
        change(net, "1234,50"),
        change(gross, "1.481,40", by="app"),
        change(fixed, "001"),
        click(buchen),
        change(status, "Beleg 2026-000017 gebucht.", by="app"),
    ]
    return trace([supplier, name, net, gross, fixed, buchen, status], events)


EXAMPLE = {"supplier_no": "4711", "supplier_name": "Holzbau Maier GmbH", "net_amount": 1234.5,
           "gross_amount": 1481.4, "currency": "EUR"}


def test_analyze_cross_checks_fixed_values_ignored_fields_and_success():
    spec = analyze(_invoice_trace(), EXAMPLE, "book_invoice")
    assert [s["do"] for s in spec["steps"]] == ["type", "key", "expect", "type", "expect", "type", "press"]
    assert spec["steps"][1] == {"do": "key", "key": "TAB", "mods": [], "label": "TAB", "why": "leave the field"}
    by_name = {i["name"]: i for i in spec["inputs"]}
    assert by_name["supplier_name"]["role"] == "check" and not by_name["supplier_name"]["required"]
    assert by_name["supplier_name"]["label"] == "LiefNr (filled in by the app)"
    assert spec["steps"][2]["label"] == "LiefNr (filled in by the app)"
    assert by_name["gross_amount"]["transform"] == [
        {"op": "decimal", "decimal_sep": ",", "thousands_sep": ".", "places": 2}]
    assert by_name["net_amount"]["type"] == "number"
    assert spec["steps"][5]["const"] is True and "input" not in spec["steps"][5]
    assert spec["ignored_inputs"] == ["currency"]
    assert spec["success"]["regex"] == r"^Beleg ([\d\-./]+) gebucht\.$"
    assert spec["success"]["target"]["automation_id"] == "StatusBar1"
    assert all("event" not in s for s in spec["steps"])
    assert any("fixed value" in n for n in spec["notes"])
    assert any("accepted and ignored: currency" in n for n in spec["notes"])


def test_a_click_into_the_next_field_is_replayed_as_tab():
    spec = analyze(_invoice_trace(leave="click"), EXAMPLE, "book_invoice")
    assert spec["steps"][1]["key"] == "TAB" and spec["steps"][1]["why"] == "leave the field"


def test_a_user_change_between_leaving_and_the_app_value_means_no_trigger():
    gross = ctl("Text6", name="Brutto:")
    net = ctl("Text5", name="Netto:", rect=(300, 200, 100, 30))
    t = trace([gross, net], [key("TAB", net), change(net, "100,00"), change(gross, "120,00", by="app"),
                             key("F10", net)])
    spec = analyze(t, {"net": 100, "gross": 120}, "x")
    assert [s["do"] for s in spec["steps"]] == ["type", "expect", "key"]


def test_untouched_check_box_is_bound_by_elimination():
    text1 = ctl("Text1", name="Kunde:")
    box = ctl("Check1", "CheckBox", "Zlg.sperre", value="off", rect=(300, 300, 100, 30))
    neu = ctl("Command1", "Button", "Neu")
    t = trace([text1, box, neu], [change(text1, "A"), click(neu)])
    spec = analyze(t, {"customer": "A", "payment_block": False}, "x")
    assert [s["do"] for s in spec["steps"]] == ["type", "check", "press"]
    field = spec["inputs"][1]
    assert (field["name"], field["source"], field["required"], field["transform"]) == (
        "payment_block", "by elimination", False, [{"op": "bool"}])


def test_without_an_example_every_field_is_inferred_from_the_screen():
    date, amount = ctl("Text1", name="Datum:"), ctl("Text2", name="Datum:", rect=(300, 200, 100, 30))
    t = trace([date, amount], [change(date, "03.12.2026"), change(amount, "1.234,5")])
    spec = analyze(t, None, "x")
    first, second = spec["inputs"]
    assert (first["name"], first["type"], first["source"]) == ("datum", "date", "inferred from the screen")
    assert second["name"] == "datum_2"
    assert second["transform"] == [{"op": "decimal", "decimal_sep": ",", "thousands_sep": ".", "places": 1}]
    assert spec["success"] is None
    assert any("may be incomplete" in n for n in spec["notes"])
    assert any("no dialog objects" in n for n in spec["notes"])


def test_success_regex_captures_the_first_number_only():
    assert success_regex("Beleg 2026-000017 gebucht.") == r"^Beleg ([\d\-./]+) gebucht\.$"
    assert success_regex("Auftrag 5 am 03.12.2026 (x)") == r"^Auftrag ([\d\-./]+) am [\d\-./]+ \(x\)$"


# --- prepare and json_schema -------------------------------------------------------------

def _spec():
    return analyze(_invoice_trace(), EXAMPLE, "book_invoice") | {"inputs": [
        {"name": "supplier_no", "label": "LiefNr", "type": "string", "required": True, "role": "input",
         "transform": [{"op": "text"}], "options": None},
        {"name": "invoice_date", "label": "BelDat", "type": "date", "required": True, "role": "input",
         "transform": [{"op": "date", "in": "YYYY-MM-DD", "out": "DD.MM.YYYY"}], "options": None},
        {"name": "vat_rate", "label": "USt", "type": "number", "required": True, "role": "input",
         "transform": [{"op": "map", "map": {"20": VAT[0], "13": VAT[1]}}], "options": VAT, "example": 20},
        {"name": "payment_terms", "label": "ZlgBed", "type": "enum", "required": False, "role": "input",
         "transform": [{"op": "text"}], "options": TERMS},
        {"name": "gross_amount", "label": "Brutto", "type": "number", "required": False, "role": "check",
         "transform": [{"op": "decimal", "decimal_sep": ",", "thousands_sep": ".", "places": 2}], "options": None},
        {"name": "payment_block", "label": "Zlg.sperre", "type": "boolean", "required": False, "role": "input",
         "transform": [{"op": "bool"}], "options": None},
    ]}


def test_prepare_converts_a_good_record():
    values, problems = prepare(_spec(), {"supplier_no": "4711", "invoice_date": "2026-12-03", "vat_rate": 20,
                                         "gross_amount": 1481.4, "payment_block": "nein", "currency": "EUR"})
    assert problems == []
    assert values == {"supplier_no": "4711", "invoice_date": "03.12.2026", "vat_rate": VAT[0],
                      "gross_amount": "1.481,40", "payment_block": False}


def test_prepare_names_every_problem_in_plain_words():
    values, problems = prepare(_spec(), {"invoice_date": "03/12/2026", "vat_rate": 7, "payment_terms": "NET5",
                                         "gross_amount": "viel", "discount": 3})
    by_kind = {p["kind"]: p for p in problems}
    assert by_kind["unknown_field"]["message"] == (
        "Field 'discount' was not part of the taught task; it would be silently dropped.")
    assert by_kind["missing"]["message"] == "Required field 'supplier_no' (LiefNr) is missing."
    assert problems[2]["message"] == (
        "'invoice_date' (BelDat): date '03/12/2026' is not in the taught format YYYY-MM-DD.")
    assert by_kind["unmapped"]["field"] == "vat_rate" and by_kind["unmapped"]["options"] == VAT
    assert by_kind["option"]["message"] == "'payment_terms': the screen offers no option 'NET5' in ZlgBed."
    assert [p["field"] for p in problems if p["kind"] == "format"] == ["invoice_date", "gross_amount"]
    assert "invoice_date" not in values


def test_prepare_refuses_a_task_that_saves_nothing():
    spec = _spec() | {"steps": [{"do": "type", "target": {}, "value": "x"},
                                {"do": "key", "key": "TAB", "mods": [], "why": "leave the field"}]}
    assert prepare(spec, {}) == ({}, [{"field": None, "kind": "incomplete", "message": understand.INCOMPLETE}])


def test_json_schema():
    schema = json_schema(_spec() | {"ignored_inputs": ["currency"]})
    props = schema["properties"]
    assert schema["required"] == ["supplier_no", "invoice_date", "vat_rate"]
    assert schema["additionalProperties"] is False
    assert props["invoice_date"] == {"type": "string", "format": "date", "description": "Screen field 'BelDat'."}
    assert props["vat_rate"]["enum"] == [20, 13] and props["vat_rate"]["example"] == 20
    assert props["payment_terms"]["enum"] == TERMS
    assert props["gross_amount"]["description"].endswith("a mismatch stops the record.")
    assert props["currency"] == {"description": "Accepted and ignored."}


@pytest.mark.parametrize("value", [None, "", "  "])
def test_blank_optional_fields_are_skipped(value):
    values, problems = prepare(_spec(), {"supplier_no": "1", "invoice_date": "2026-01-02", "vat_rate": 13,
                                         "payment_terms": value})
    assert problems == [] and "payment_terms" not in values
