"""The selftest's own checks, on the real recordings (the run itself needs the VM)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from apprentice import selftest, understand

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = json.loads((ROOT / "data" / "example_record.json").read_text(encoding="utf-8"))


def _contract(style: str) -> dict:
    trace = json.loads((ROOT / "tests" / "traces" / f"real_{style}.json").read_text(encoding="utf-8"))
    return understand.analyze(trace, EXAMPLE, f"selftest_{style}")


def test_the_tab_recording_passes_the_full_check():
    assert selftest.contract_problems(_contract("tab"), full=True) == []


@pytest.mark.parametrize("style", selftest.OTHER_STYLES)
def test_every_other_way_of_working_binds_the_twelve_fields(style):
    assert selftest.contract_problems(_contract(style), full=False) == []


def test_a_wrong_binding_is_named():
    contract = _contract("tab")
    for item in contract["inputs"]:
        if item["name"] == "iban":
            item["control"]["automation_id"] = "Text9"
    contract["inputs"] = [i for i in contract["inputs"] if i["name"] != "payment_block"]
    contract["steps"] = contract["steps"][1:-1]
    assert selftest.contract_problems(contract, full=True) == [
        "the field 'iban' is bound to 'Text9', not 'Text8'",
        "the field 'payment_block' was not found",
        "the first step is not pressing a button",
        "the last step is not answering the confirmation",
    ]


def test_one_expected_outcome_per_csv_row():
    with (ROOT / "data" / "invoices.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == len(selftest.EXPECTED_ROWS) == 16
    statuses = [status for status, _ in selftest.EXPECTED_ROWS]
    assert statuses.count("ok") == 7
    assert statuses.count("rejected") == 4
    assert statuses.count("needs_review") == 5


def test_row_problem_reads_message_problems_and_question():
    assert selftest.row_problem(1, {"status": "ok"}, ("ok", "")) == ""
    rejected = {"status": "rejected", "message": "Fehler E012: IBAN ungueltig (Pruefziffer)."}
    assert selftest.row_problem(8, rejected, ("rejected", "E012")) == ""
    unclear = {"status": "needs_review", "problems": [{"field": "payment_terms", "message": "no code NET14"}]}
    assert selftest.row_problem(13, unclear, ("needs_review", "NET14")) == ""
    asked = {"status": "needs_review", "data": {"question": "W101: Betrag ueber Freigabegrenze"}}
    assert selftest.row_problem(15, asked, ("needs_review", "W101")) == ""
    assert selftest.row_problem(1, {"status": "error", "message": "boom"}, ("ok", "")) == (
        "row 1: expected ok, got error (boom)"
    )
    assert "'E013' is not in" in selftest.row_problem(10, {"status": "rejected", "message": "E012"}, ("rejected", "E013"))
