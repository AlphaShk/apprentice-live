"""Per-skill voice settings: the shipped file, and every fallback a skill can hit."""

import json
from pathlib import Path

import pytest

from apprentice.voice.settings import DEFAULT_NEVER_ALWAYS, for_skill, load

ROOT = Path(__file__).resolve().parents[1]
SHIPPED = ROOT / "voice" / "settings.json"

# docs/ARCHITECTURE.md, "Per-skill voice settings", with the two-space indent it shows.
_EXAMPLE = """\
{
  "book_invoice": {
    "app_language": "de",
    "summary_fields": ["supplier_name", "invoice_no", "net_amount"],
    "never_always": ["*Freigabe*"]
  }
}
"""

_BOOK = {
    "app_language": "de",
    "summary_fields": ["supplier_name", "invoice_no", "net_amount"],
    "never_always": ["*Freigabe*"],
}

_THREE = {
    "inputs": [
        {"name": "supplier_no", "required": True},
        {"name": "invoice_no", "required": True},
        {"name": "invoice_date", "required": True},
        {"name": "fourth", "required": True},
    ]
}


def _patterns():
    return ["*Freigabe*", "*approval*", "*limit*"]


def test_the_shipped_file_is_the_book_invoice_example():
    text = SHIPPED.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert text == _EXAMPLE
    loaded = load(SHIPPED)
    assert loaded == {"book_invoice": _BOOK}
    # The file's own fields win over the first-three-required default.
    got = for_skill(loaded, "book_invoice", _THREE)
    assert got == _BOOK
    assert list(got) == ["app_language", "summary_fields", "never_always"]


def test_load_returns_the_whole_file(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        '{"book_invoice": {"app_language": "de"}, "other": {"app_language": "en"}}\n',
        encoding="utf-8",
    )
    assert load(path) == {
        "book_invoice": {"app_language": "de"},
        "other": {"app_language": "en"},
    }


def test_a_skill_with_no_entry_uses_the_defaults():
    got = for_skill({"other": {"app_language": "en"}}, "book_invoice", _THREE)
    assert got == {
        "app_language": "unknown",
        "summary_fields": ["supplier_no", "invoice_no", "invoice_date"],
        "never_always": _patterns(),
    }


@pytest.mark.parametrize("missing", ["app_language", "summary_fields", "never_always"])
def test_a_missing_key_falls_back_on_its_own(missing):
    entry = {
        "app_language": "de",
        "summary_fields": ["kept"],
        "never_always": ["*only*"],
    }
    del entry[missing]
    got = for_skill({"book_invoice": entry}, "book_invoice", _THREE)
    assert got["app_language"] == ("unknown" if missing == "app_language" else "de")
    assert got["summary_fields"] == (
        ["supplier_no", "invoice_no", "invoice_date"] if missing == "summary_fields" else ["kept"]
    )
    assert got["never_always"] == (_patterns() if missing == "never_always" else ["*only*"])


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("app_language", 1),
        ("app_language", None),
        ("app_language", ["de"]),
        ("app_language", True),
        ("summary_fields", "supplier_name"),
        ("summary_fields", {"name": "supplier_name"}),
        ("summary_fields", None),
        ("never_always", "*Freigabe*"),
        ("never_always", {"0": "*Freigabe*"}),
        ("never_always", None),
    ],
)
def test_a_wrong_type_falls_back_on_its_own(key, bad):
    entry = {
        "app_language": "de",
        "summary_fields": ["kept"],
        "never_always": ["*only*"],
    }
    entry[key] = bad
    got = for_skill({"book_invoice": entry}, "book_invoice", _THREE)
    assert got["app_language"] == ("unknown" if key == "app_language" else "de")
    assert got["summary_fields"] == (
        ["supplier_no", "invoice_no", "invoice_date"] if key == "summary_fields" else ["kept"]
    )
    assert got["never_always"] == (_patterns() if key == "never_always" else ["*only*"])


@pytest.mark.parametrize(
    "key",
    ["summary_fields", "never_always"],
)
def test_a_list_with_a_non_string_falls_back(key):
    entry = {
        "app_language": "de",
        "summary_fields": ["kept"],
        "never_always": ["*only*"],
    }
    entry[key] = ["ok", 1]
    got = for_skill({"book_invoice": entry}, "book_invoice", _THREE)
    if key == "summary_fields":
        assert got["summary_fields"] == ["supplier_no", "invoice_no", "invoice_date"]
        assert got["never_always"] == ["*only*"]
    else:
        assert got["summary_fields"] == ["kept"]
        assert got["never_always"] == _patterns()
    assert got["app_language"] == "de"


def test_an_empty_list_of_strings_is_kept():
    got = for_skill(
        {"book_invoice": {"app_language": "", "summary_fields": [], "never_always": []}},
        "book_invoice",
        _THREE,
    )
    assert got == {"app_language": "", "summary_fields": [], "never_always": []}


@pytest.mark.parametrize(
    ("inputs", "names"),
    [
        ([], []),
        ([{"name": "only", "required": True}], ["only"]),
        (
            [
                {"name": "first", "required": True},
                {"name": "second", "required": True},
            ],
            ["first", "second"],
        ),
    ],
)
def test_fewer_than_three_required_inputs(inputs, names):
    got = for_skill({}, "book_invoice", {"inputs": inputs})
    assert got["summary_fields"] == names
    assert got["app_language"] == "unknown"
    assert got["never_always"] == _patterns()


def test_summary_stops_at_the_first_three_required_inputs():
    got = for_skill({}, "book_invoice", _THREE)
    assert got["summary_fields"] == ["supplier_no", "invoice_no", "invoice_date"]


def test_non_required_and_nameless_inputs_are_skipped():
    spec = {
        "inputs": [
            {"name": "optional", "required": False},
            {"name": "also_optional"},
            {"required": True},
            {"name": "", "required": True},
            {"name": None, "required": True},
            {"name": 5, "required": True},
            "not-a-dict",
            None,
            {"name": "not_really", "required": 1},
            {"name": "first", "required": True},
            {"name": "second", "required": True},
            {"name": "third", "required": True},
            {"name": "fourth", "required": True},
        ]
    }
    got = for_skill({}, "skill", spec)
    assert got["summary_fields"] == ["first", "second", "third"]


def test_default_never_always_is_a_copy():
    first = for_skill({}, "book_invoice", {})
    second = for_skill({}, "other", {})
    assert first["never_always"] == _patterns()
    assert first["never_always"] is not DEFAULT_NEVER_ALWAYS
    assert first["never_always"] is not second["never_always"]
    first["never_always"].append("*changed*")
    first["never_always"][0] = "nope"
    assert DEFAULT_NEVER_ALWAYS == _patterns()
    assert second["never_always"] == _patterns()
    assert for_skill({}, "book_invoice", {})["never_always"] == _patterns()


def test_mutating_the_result_does_not_change_the_settings():
    never = ["*Freigabe*"]
    fields = ["supplier_name"]
    settings = {"book_invoice": {"never_always": never, "summary_fields": fields}}
    got = for_skill(settings, "book_invoice", {})
    got["never_always"].append("*limit*")
    got["summary_fields"].append("invoice_no")
    assert never == ["*Freigabe*"]
    assert fields == ["supplier_name"]


@pytest.mark.parametrize(
    ("settings", "spec"),
    [
        (None, None),
        ([], []),
        ("nope", "nope"),
        ({"book_invoice": None}, None),
        ({"book_invoice": "de"}, {"inputs": "nope"}),
        ({"book_invoice": {"app_language": "de"}}, {"inputs": {"name": "a"}}),
    ],
)
def test_settings_or_spec_that_are_not_dicts_do_not_raise(settings, spec):
    got = for_skill(settings, "book_invoice", spec)
    assert got["app_language"] == (
        "de" if isinstance(settings, dict) and isinstance(settings.get("book_invoice"), dict) else "unknown"
    )
    assert got["summary_fields"] == []
    assert got["never_always"] == _patterns()
    assert got["never_always"] is not DEFAULT_NEVER_ALWAYS


def test_a_missing_file_loads_as_empty(tmp_path):
    assert load(tmp_path / "settings.json") == {}
    assert load(tmp_path / "missing" / "settings.json") == {}


def _raises_naming(path):
    with pytest.raises(ValueError) as caught:
        load(path)
    message = str(caught.value)
    assert type(caught.value) is ValueError
    assert path.name in message
    assert "\n" not in message
    # One sentence. The file name itself may contain a dot (settings.json).
    reason = message.split(path.name, 1)[1]
    assert reason.endswith(".")
    assert "." not in reason[:-1]


@pytest.mark.parametrize("text", ["{", "", "   ", "{]", "true true"])
def test_bad_json_names_the_file(tmp_path, text):
    path = tmp_path / "settings.json"
    path.write_text(text, encoding="utf-8")
    _raises_naming(path)


@pytest.mark.parametrize("text", ["[]", "null", "1", '"book_invoice"', "true"])
def test_a_json_value_that_is_not_an_object_names_the_file(tmp_path, text):
    path = tmp_path / "voice-settings.json"
    path.write_text(text, encoding="utf-8")
    _raises_naming(path)


def test_a_bom_is_accepted(tmp_path):
    path = tmp_path / "settings.json"
    body = {
        "book_invoice": {
            "app_language": "de",
            "summary_fields": ["supplier_name", "invoice_no", "net_amount"],
            "never_always": ["*Freigabe*"],
        }
    }
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps(body).encode("utf-8"))
    loaded = load(path)
    assert loaded == body
    assert for_skill(loaded, "book_invoice", _THREE) == body["book_invoice"]
