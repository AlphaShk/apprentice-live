"""The five real recordings in tests/traces with data/example_record.json (issue #2's "done when")."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from apprentice import compiler, understand

ROOT = Path(__file__).resolve().parent.parent
TRACES = sorted((ROOT / "tests" / "traces").glob("real_*.json"))
EXAMPLE = json.loads((ROOT / "data" / "example_record.json").read_text(encoding="utf-8"))

# name -> (control, role, source)
EXPECTED = {
    "supplier_no": ("Text1", "input", "demonstrated"),
    "supplier_name": ("Text2", "check", "demonstrated"),
    "invoice_no": ("Text3", "input", "demonstrated"),
    "invoice_date": ("Text4", "input", "demonstrated"),
    "net_amount": ("Text5", "input", "demonstrated"),
    "gross_amount": ("Text6", "check", "demonstrated"),
    "vat_rate": ("Combo1", "input", "demonstrated"),
    "payment_terms": ("Combo2", "input", "demonstrated"),
    "cost_center": ("Text7", "input", "demonstrated"),
    "iban": ("Text8", "input", "demonstrated"),
    "description": ("Text9", "input", "demonstrated"),
    "payment_block": ("Check1", "input", "by elimination"),
}


def _analyze(path: Path) -> dict:
    return understand.analyze(json.loads(path.read_text(encoding="utf-8")), EXAMPLE, "book_invoice")


def test_all_five_traces_are_there():
    assert [p.stem for p in TRACES] == ["real_hasty", "real_keys", "real_mouse", "real_tab", "real_typos"]


@pytest.mark.parametrize("path", TRACES, ids=lambda p: p.stem)
def test_twelve_proven_bindings(path):
    spec = _analyze(path)
    found = {i["name"]: (i["control"]["automation_id"], i["role"], i["source"]) for i in spec["inputs"]}
    assert found == EXPECTED
    assert spec["ignored_inputs"] == ["currency"]
    by_name = {i["name"]: i for i in spec["inputs"]}
    assert by_name["invoice_date"]["transform"] == [{"op": "date", "in": "YYYY-MM-DD", "out": "DD.MM.YYYY"}]
    assert by_name["net_amount"]["transform"] == [
        {"op": "decimal", "decimal_sep": ",", "thousands_sep": "", "places": 2}]
    assert by_name["gross_amount"]["transform"] == [
        {"op": "decimal", "decimal_sep": ",", "thousands_sep": ".", "places": 2}]
    vat = by_name["vat_rate"]["transform"][0]
    assert list(vat["map"]) == ["20", "13", "10", "0"] and vat["inferred"] == ["13", "10", "0"]
    assert by_name["vat_rate"]["type"] == "number"
    assert by_name["payment_terms"]["transform"] == [{"op": "map", "map": {"NET30": "30 Tage netto"}}]
    # Every demonstrated binding reproduces what the person typed or the app showed.
    for step in spec["steps"]:
        if step.get("input") and by_name[step["input"]]["source"] == "demonstrated":
            from apprentice import transforms
            assert transforms.apply_chain(EXAMPLE[step["input"]], by_name[step["input"]]["transform"]) == step["value"]


@pytest.mark.parametrize("path", TRACES, ids=lambda p: p.stem)
def test_dialog_and_success_line(path):
    spec = _analyze(path)
    dialogs = [s for s in spec["steps"] if s["do"] == "dialog"]
    assert len(dialogs) == 1 and dialogs[0]["text"] == "Beleg buchen?"
    answer = dialogs[0].get("press") or {}
    assert answer.get("automation_id") == "6" or dialogs[0].get("key") == "ENTER"
    assert spec["steps"][-1] is dialogs[0]
    assert spec["success"]["target"]["automation_id"] == "StatusBar1"
    assert spec["success"]["example"] == "Beleg 2026-000001 gebucht."
    assert spec["success"]["regex"] == r"^Beleg ([\d\-./]+) gebucht\.$"


@pytest.mark.parametrize("path", TRACES, ids=lambda p: p.stem)
def test_the_contract_compiles_and_the_example_prepares(path):
    spec = _analyze(path)
    script = compiler.compile_script(spec, compiled_at="2026-12-18T00:00:00Z")
    assert "Wait-UiSuccess" in script
    values, problems = understand.prepare(spec, EXAMPLE)
    assert problems == []
    assert values["invoice_date"] == "03.12.2026"
    assert values["gross_amount"] == "1.481,40"
    assert values["payment_block"] is False
