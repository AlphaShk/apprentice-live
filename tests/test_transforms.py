"""The closed transform vocabulary: canon, apply_chain(value, chain), describe_chain."""

import inspect

import pytest

from apprentice.transforms import Unclear, apply_chain, canon, describe_chain


def _one(value, op, **params):
    return apply_chain(value, [{"op": op, **params}])


def _unclear(value, op, **params):
    with pytest.raises(Unclear) as caught:
        _one(value, op, **params)
    return str(caught.value)


def _date(value, src, dst):
    return apply_chain(value, [{"op": "date", "in": src, "out": dst}])


def test_apply_chain_takes_value_then_chain():
    params = list(inspect.signature(apply_chain).parameters)
    assert params[:2] == ["value", "chain"]
    assert apply_chain("  ab  ", [{"op": "trim"}, {"op": "upper"}]) == "AB"


def test_canon_scalars():
    assert canon(None) == ""
    assert canon(True) == "true"
    assert canon(False) == "false"
    assert canon(20) == "20"
    assert canon(20.0) == "20"
    assert canon(1234.50) == "1234.5"
    assert canon(100.0) == "100"
    assert canon(0.0000001) == "0.0000001"
    assert canon(-0.0) == "0"
    assert canon("  hi \u00a0") == "hi"
    assert canon("\u202fhi\u00a0") == "hi"
    with pytest.raises(Unclear) as caught:
        canon(["no"])
    assert "list" in str(caught.value)
    assert "[" not in str(caught.value)


def test_text_does_not_trim_and_empty_chain_keeps_a_string():
    assert apply_chain("  hi  ", []) == "  hi  "
    assert apply_chain("  hi  ", [{"op": "text"}]) == "  hi  "
    assert apply_chain("  hi  ", [{"op": "text"}, {"op": "text"}]) == "  hi  "
    assert apply_chain(4711.0, [{"op": "text"}]) == "4711"
    assert apply_chain(None, []) == ""
    assert apply_chain(True, []) == "true"


def test_trim_upper_lower_and_strip_spaces_canon_non_strings():
    assert _one(4711.0, "trim") == "4711"
    assert _one(True, "trim") == "true"
    assert _one("  ab  ", "upper") == "  AB  "
    assert _one("  Ab  ", "trim") == "Ab"
    assert apply_chain("at61 1904\u00a0300", [{"op": "strip_spaces"}, {"op": "upper"}]) == "AT611904300"
    assert _one("a\u202fb\u00a0c", "strip_spaces") == "abc"


def test_group_iban_and_size():
    assert _one("AT611904300234573201", "group") == "AT61 1904 3002 3457 3201"
    assert _one("AT61 1904\u00a0300234573201", "group") == "AT61 1904 3002 3457 3201"
    assert _one("ABCDE", "group", size=4) == "ABCD E"
    assert _one("AB", "group", size=2) == "AB"
    with pytest.raises(ValueError):
        _one("AB", "group", size=0)


def test_unknown_op_is_value_error():
    with pytest.raises(ValueError) as caught:
        apply_chain("x", [{"op": "foo"}])
    assert str(caught.value) == "unknown transform op 'foo'"
    with pytest.raises(ValueError):
        apply_chain("x", [{"op": "foo"}])


@pytest.mark.parametrize(
    ("out", "expected"),
    [
        ("YYYY-MM-DD", "2026-01-05"),
        ("DD.MM.YYYY", "05.01.2026"),
        ("DD.MM.YY", "05.01.26"),
        ("YYYYMMDD", "20260105"),
        ("DD/MM/YYYY", "05/01/2026"),
        ("MM/DD/YYYY", "01/05/2026"),
        ("DDMMYYYY", "05012026"),
        ("DDMMYY", "050126"),
    ],
)
def test_date_outputs_are_zero_padded(out, expected):
    assert _date("2026-1-5", "YYYY-MM-DD", out) == expected


@pytest.mark.parametrize(
    ("src", "text", "expected"),
    [
        ("YYYY-MM-DD", "2026-1-5", "2026-01-05"),
        ("DD.MM.YYYY", "5.1.2026", "2026-01-05"),
        ("DD.MM.YY", "5.1.26", "2026-01-05"),
        ("DD.MM.YY", "03.12.99", "2099-12-03"),
        ("DD.MM.YY", "03.12.00", "2000-12-03"),
        ("YYYYMMDD", "20260105", "2026-01-05"),
        ("DD/MM/YYYY", "5/1/2026", "2026-01-05"),
        ("MM/DD/YYYY", "1/5/2026", "2026-01-05"),
        ("DDMMYYYY", "05012026", "2026-01-05"),
        ("DDMMYY", "050126", "2026-01-05"),
        ("DDMMYY", "031299", "2099-12-03"),
    ],
)
def test_date_inputs(src, text, expected):
    assert _date(text, src, "YYYY-MM-DD") == expected


def test_date_required_cases_and_messages():
    assert _date(20261203, "YYYYMMDD", "DD.MM.YY") == "03.12.26"
    assert _date("2026-1-5", "YYYY-MM-DD", "DD.MM.YYYY") == "05.01.2026"
    assert _date(" 2026-1-5 ", "YYYY-MM-DD", "DD.MM.YYYY") == "05.01.2026"
    assert _date(20261203.0, "YYYYMMDD", "DD.MM.YYYY") == "03.12.2026"
    message = _unclear("03/12/2026", "date", **{"in": "YYYY-MM-DD", "out": "DD.MM.YYYY"})
    assert message == "date '03/12/2026' is not in the taught format YYYY-MM-DD"
    assert _unclear("2026-02-30", "date", **{"in": "YYYY-MM-DD", "out": "DD.MM.YYYY"}) == (
        "date '2026-02-30' is not in the taught format YYYY-MM-DD"
    )
    assert _unclear("2026-02-29", "date", **{"in": "YYYY-MM-DD", "out": "DD.MM.YYYY"}) == (
        "date '2026-02-29' is not in the taught format YYYY-MM-DD"
    )
    assert _date("2024-02-29", "YYYY-MM-DD", "DD.MM.YYYY") == "29.02.2024"
    leftover = _unclear(
        "2026-12-03T10:00:00Z",
        "date",
        **{"in": "YYYY-MM-DDTHH:MM:SS", "out": "DD.MM.YYYY"},
    )
    assert leftover == "date '2026-12-03T10:00:00Z' is not in the taught format YYYY-MM-DDTHH:MM:SS"
    assert _date("2026-12-03T10:00:00", "YYYY-MM-DDTHH:MM:SS", "DD.MM.YYYY") == "03.12.2026"
    assert _date("2026-1-5T1:2:3", "YYYY-MM-DDTHH:MM:SS", "YYYY-MM-DDTHH:MM:SS") == "2026-01-05T01:02:03"
    with pytest.raises(Unclear) as caught:
        _date("2026-12-03", "YYYY-MM-DD", "YYYY-MM-DDTHH:MM:SS")
    assert "time" in str(caught.value)
    assert _unclear("2026123", "date", **{"in": "YYYYMMDD", "out": "DD.MM.YYYY"}) == (
        "date '2026123' is not in the taught format YYYYMMDD"
    )
    assert _unclear("50126", "date", **{"in": "DDMMYY", "out": "YYYY-MM-DD"}) == (
        "date '50126' is not in the taught format DDMMYY"
    )
    assert _date("03/12/2026", "DD/MM/YYYY", "YYYY-MM-DD") == "2026-12-03"
    assert _date("03/12/2026", "MM/DD/YYYY", "YYYY-MM-DD") == "2026-03-12"
    assert _date("2000-01-02", "YYYY-MM-DD", "DD.MM.YY") == "02.01.00"


def test_date_missing_format_is_unclear_and_unknown_label_is_value_error():
    with pytest.raises(Unclear) as caught:
        apply_chain("2026-12-03", [{"op": "date"}])
    assert str(caught.value) == "a date conversion needs both an input format and an output format"
    with pytest.raises(Unclear) as caught:
        apply_chain("2026-12-03", [{"op": "date", "in": "  ", "out": "DD.MM.YYYY"}])
    assert str(caught.value) == "a date conversion needs both an input format and an output format"
    with pytest.raises(Unclear) as caught:
        apply_chain("2026-12-03", [{"op": "date", "in": "YYYY-MM-DD"}])
    assert str(caught.value) == "a date conversion needs both an input format and an output format"
    with pytest.raises(ValueError) as caught:
        apply_chain("2026-12-03", [{"op": "date", "in": "%B %d, %Y", "out": "DD.MM.YYYY"}])
    assert str(caught.value) == "unknown date format '%B %d, %Y'"


def test_date_accepts_strftime_spellings_of_the_same_labels():
    # docs/ARCHITECTURE.md writes date chains in strftime; they are exact synonyms.
    assert apply_chain("2026-12-03", [{"op": "date", "in": "%Y-%m-%d", "out": "%d.%m.%Y"}]) == "03.12.2026"
    with pytest.raises(Unclear) as caught:
        apply_chain("03/12/2026", [{"op": "date", "in": "%Y-%m-%d", "out": "%d.%m.%Y"}])
    assert str(caught.value) == "date '03/12/2026' is not in the taught format YYYY-MM-DD"


def test_decimal_defaults_and_plain_forms():
    assert _one(86.4, "decimal") == "86,40"
    assert _one("2750.00", "decimal") == "2750,00"
    assert _one("2750.000", "decimal") == "2750,00"
    assert _one("+5", "decimal") == "5,00"
    assert _one(".5", "decimal") == "0,50"
    assert _one("5.", "decimal") == "5,00"
    assert _one(" 12 ", "decimal") == "12,00"
    assert _one("12.3400", "decimal") == "12,34"
    assert _one("12.0", "decimal", places=0) == "12"
    assert _one(12.0, "decimal", places=0) == "12"
    assert _one(-0.0, "decimal") == "0,00"
    assert _one("-0.00", "decimal") == "0,00"
    assert _one("-0", "decimal") == "0,00"
    assert _one(0, "decimal") == "0,00"


def test_decimal_messages():
    assert _unclear(True, "decimal") == "expected a number, got True"
    assert _unclear(False, "decimal") == "expected a number, got False"
    assert _unclear(None, "decimal") == "expected a number, got None"
    assert _unclear(["x"], "decimal") == "expected a number, got a list"
    assert _unclear("1.234,50", "decimal") == "amount '1.234,50' is not a plain number like 1234.50"
    assert _unclear("  1.234,50  ", "decimal") == "amount '1.234,50' is not a plain number like 1234.50"
    assert _unclear("1,234.50", "decimal") == "amount '1,234.50' is not a plain number like 1234.50"
    assert _unclear("1e3", "decimal") == "amount '1e3' is not a plain number like 1234.50"
    assert _unclear("12,50", "decimal") == "amount '12,50' is not a plain number like 1234.50"
    assert _unclear("abc", "decimal") == "amount 'abc' is not a plain number like 1234.50"
    assert _unclear(12.345, "decimal") == "amount 12.345 has more than 2 decimal places"
    assert _unclear("12.345", "decimal") == "amount '12.345' has more than 2 decimal places"
    assert _unclear("12.34500", "decimal") == "amount '12.34500' has more than 2 decimal places"
    assert _unclear(0.1 + 0.2, "decimal") == "amount 0.30000000000000004 has more than 2 decimal places"
    huge = 1e21
    assert _unclear(huge, "decimal") == f"amount {str(huge)} is not a plain number like 1234.50"


def test_decimal_grouping():
    nbsp = "\u00a0"
    assert _one(1481.40, "decimal", thousands_sep=nbsp) == f"1{nbsp}481,40"
    assert _one("12500", "decimal", thousands_sep=nbsp) == f"12{nbsp}500,00"
    assert _one(1481.40, "decimal", decimal_sep=",", thousands_sep=".") == "1.481,40"
    assert _one(-1234.5, "decimal", decimal_sep=",", thousands_sep=".") == "-1.234,50"
    assert _one(1234567, "decimal", decimal_sep=".", thousands_sep="'") == "1'234'567.00"
    assert _one(1234.5, "decimal", places=3, thousands_sep=nbsp, decimal_sep=",") == f"1{nbsp}234,500"
    assert _one("-.5", "decimal") == "-0,50"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (" Yes ", "on"),
        ("JA", "on"),
        ("j", "on"),
        ("y", "on"),
        ("on", "on"),
        ("true", "on"),
        ("1", "on"),
        (True, "on"),
        (1, "on"),
        (1.0, "on"),
        (None, "off"),
        ("", "off"),
        ("  ", "off"),
        ("false", "off"),
        ("no", "off"),
        ("n", "off"),
        ("nein", "off"),
        ("NEIN", "off"),
        ("off", "off"),
        ("0", "off"),
        (False, "off"),
        (0, "off"),
        (0.0, "off"),
    ],
)
def test_bool_accepted(value, expected):
    assert _one(value, "bool") == expected


def test_bool_rejects():
    assert _unclear("maybe", "bool") == "'maybe' is not a yes/no value"
    assert _unclear(" Maybe ", "bool") == "' Maybe ' is not a yes/no value"
    assert _unclear(2, "bool") == "2 is not a yes/no value"
    assert _unclear(2.0, "bool") == "2 is not a yes/no value"


def test_map_lookup():
    one = [{"op": "map", "map": {"NET30": "30 days"}, "inferred": ["X"], "proposed_by_model": ["NET14"], "taught_by_person": ["NET60"]}]
    assert apply_chain("net30", one) == "30 days"
    assert apply_chain("NET30", one) == "30 days"
    assert _unclear("NET14", "map", map={"NET30": "30 days"}) == (
        "'NET14' has no known equivalent on the screen (known: NET30)"
    )
    assert _unclear("NET14", "map", map={}) == (
        "'NET14' has no known equivalent on the screen (known: none)"
    )
    # Insert NET60 first so the assertion checks the sort, not dict order.
    table = {"NET60": "60 days", "NET30": "30 days"}
    assert _unclear("NET14", "map", map=table) == (
        "'NET14' has no known equivalent on the screen (known: NET30, NET60)"
    )
    assert _unclear(14, "map", map={"NET30": "30 days"}) == (
        "14 has no known equivalent on the screen (known: NET30)"
    )
    for key in (20, "20"):
        chain = [{"op": "map", "map": {key: "twenty"}}]
        for value in (20, 20.0, "20"):
            assert apply_chain(value, chain) == "twenty"
    assert apply_chain("A", [{"op": "map", "map": {"A": "  kept  "}}]) == "  kept  "
    with pytest.raises(Unclear):
        apply_chain("Net30", [{"op": "map", "map": {"NET30": "same", "net30": "same"}}])
    assert apply_chain("NET30", [{"op": "map", "map": {"NET30": "a", "net30": "b"}}]) == "a"
    assert apply_chain("net30", [{"op": "map", "map": {"NET30": "a", "net30": "b"}}]) == "b"
    with pytest.raises(Unclear):
        apply_chain(20, [{"op": "map", "map": {20: "twenty", "20": "TWENTY"}}])
    assert apply_chain(20, [{"op": "map", "map": {20: "twenty", "20": "twenty"}}]) == "twenty"


def test_describe_chain():
    assert describe_chain([]) == "as is"
    assert describe_chain([{"op": "text"}]) == "as is"
    assert describe_chain([{"op": "text"}, {"op": "upper"}]) == "upper"
    assert describe_chain([{"op": "strip_spaces"}, {"op": "upper"}]) == "strip spaces, upper"
    assert describe_chain([{"op": "bool"}]) == "yes/no -> check box"
    assert describe_chain([{"op": "group"}]) == "groups of 4"
    assert describe_chain([{"op": "group", "size": 2}]) == "groups of 2"
    assert describe_chain([{"op": "map", "map": {"NET30": "30 days"}}]) == "lookup (1 value)"
    assert describe_chain([{"op": "map", "map": {}}]) == "lookup (0 values)"
    assert describe_chain([{"op": "map", "map": {"A": "a", "B": "b"}}]) == "lookup (2 values)"
    assert describe_chain([{"op": "date", "in": "YYYY-MM-DD", "out": "DD.MM.YYYY"}]) == (
        "date YYYY-MM-DD -> DD.MM.YYYY"
    )
    assert describe_chain([{"op": "date"}]) == "date ? -> ?"
    assert describe_chain([{"op": "date", "in": "YYYY-MM-DD"}]) == "date YYYY-MM-DD -> ?"
    assert describe_chain([{"op": "decimal"}]) == "number -> 1234,50 style"
    assert describe_chain([{"op": "decimal", "decimal_sep": ",", "thousands_sep": "."}]) == (
        "number -> 1.234,50 style"
    )
    nbsp = "\u00a0"
    assert describe_chain([{"op": "decimal", "places": 3, "thousands_sep": nbsp, "decimal_sep": ","}]) == (
        f"number -> 1{nbsp}234,500 style"
    )
    assert describe_chain([{"op": "decimal", "places": 0}]) == "number -> 1234 style"
    assert describe_chain(
        [{"op": "decimal", "places": 0, "thousands_sep": ".", "decimal_sep": ","}]
    ) == "number -> 1.234 style"
