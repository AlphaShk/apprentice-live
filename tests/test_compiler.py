"""compiler.py: contract (skill.json) -> run.ps1. Contracts here are written by hand in the
skill.json format (docs/knowledge/ANALYSIS.md section 12), so these tests do not depend on
the analysis that produces them."""

import copy
import re

import pytest

from apprentice import compiler, transforms

COMPILED_AT = "2026-12-18T13:00:00Z"


@pytest.fixture(autouse=True)
def _describe_chain(monkeypatch):
    # The compiler places the conversion text; transforms.describe_chain words it. Until that
    # function exists in this checkout, stand in for it so the placement is still tested.
    if not hasattr(transforms, "describe_chain"):
        monkeypatch.setattr(
            transforms, "describe_chain",
            lambda chain: ", ".join(op["op"] for op in chain if op["op"] != "text") or "as is",
            raising=False,
        )


def target(aid, ctype="Edit", name="", index=1):
    return {"key": aid, "automation_id": aid, "name": name, "control_type": ctype, "index": index}


def field(name, label, aid, chain, ctype="Edit", role="input", required=True, source="demonstrated"):
    return {
        "name": name, "label": label, "description": "", "type": "string", "required": required,
        "example": None, "role": role, "control": target(aid, ctype), "transform": chain,
        "options": None, "source": source,
    }


def book_invoice():
    date_chain = [{"op": "date", "in": "YYYY-MM-DD", "out": "DD.MM.YYYY"}]
    return {
        "name": "book_invoice",
        "title": "Book an incoming invoice",
        "description": "Enters one supplier invoice\nand posts it.",
        "version": 1,
        "created": "2026-12-18T12:40:00Z",
        "app": {"process": "FibuEingang", "exe": "C:\\apprentice\\guest\\dist\\FibuEingang.exe",
                "window_title": "FIBU-EINGANG 2.3 - Mandant 001"},
        "inputs": [
            field("supplier_no", "LiefNr", "Text1", []),
            field("invoice_date", "BelDat", "Text4", date_chain),
            field("vat_rate", "USt", "Combo1", [{"op": "map", "map": {"20": "20 %"}}], ctype="ComboBox"),
            field("gross_amount", "Brutto", "Text6", [], role="check", required=False),
            field("payment_block", "Zahlsperre", "Check1", [{"op": "bool"}], ctype="CheckBox",
                  required=False, source="by elimination"),
        ],
        "ignored_inputs": ["currency"],
        "steps": [
            {"do": "press", "target": target("Command1", "Button", "Neu F2"), "label": "Neu F2"},
            {"do": "type", "target": target("Text1"), "input": "supplier_no", "value": "4711", "label": "LiefNr"},
            {"do": "type", "target": target("Text4"), "input": "invoice_date", "value": "03.12.2026", "label": "BelDat"},
            {"do": "select", "target": target("Combo1", "ComboBox"), "input": "vat_rate", "value": "20 %", "label": "USt"},
            {"do": "type", "target": target("Text7"), "value": "3100", "const": True, "label": "KoSt"},
            {"do": "key", "key": "TAB", "mods": [], "label": "TAB", "why": "leave the field"},
            {"do": "expect", "target": target("Text6"), "input": "gross_amount", "value": "1.481,40", "label": "Brutto"},
            {"do": "check", "target": target("Check1", "CheckBox"), "input": "payment_block", "value": "off", "label": "Zahlsperre"},
            {"do": "press", "target": target("Command3", "Button", "Buchen F9"), "label": "Buchen F9"},
            {"do": "dialog", "title": "FIBU-EINGANG", "text": "Beleg buchen?", "label": "Yes",
             "press": {"automation_id": "6", "name": "Yes"}},
        ],
        "success": {"target": target("StatusBar1", "StatusBar"), "example": "Beleg 2026-000001 gebucht.",
                    "regex": r"^Beleg ([\d\-./]+) gebucht\.$"},
        "answers": [],
        "notes": [],
        "rules": [],
    }


def compile_(spec):
    return compiler.compile_script(spec, compiled_at=COMPILED_AT)


def lines(spec):
    return compile_(spec).split("\r\n")


# --- shape of the script -----------------------------------------------------------------

def test_lines_are_joined_with_crlf_and_have_no_bare_newlines():
    text = compile_(book_invoice())
    assert "\r\n" in text
    assert "\n" not in text.replace("\r\n", "")
    assert "\r" not in text.replace("\r\n", "")
    assert text.endswith("\r\n")


def test_same_contract_same_script_except_the_compiled_line():
    a = compiler.compile_script(book_invoice(), compiled_at="2026-12-18T13:00:00Z")
    b = compiler.compile_script(book_invoice(), compiled_at="2026-12-19T09:30:00Z")
    assert a != b
    drop = lambda t: [l for l in t.split("\r\n") if not l.startswith("# Compiled")]
    assert drop(a) == drop(b)


def test_compiled_line_defaults_to_now():
    text = compiler.compile_script(book_invoice())
    assert any(re.fullmatch(r"# Compiled:\s+\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", l) for l in text.split("\r\n"))


def test_prologue_and_body_frame():
    text = compile_(book_invoice())
    assert "param([Parameter(Mandatory)][string]$RecordPath, [string]$ResultPath = '')" in text
    assert "$ErrorActionPreference = 'Stop'" in text
    assert "Import-Module (Join-Path $PSScriptRoot '..\\..\\guest\\LegacyUI.psm1')" in text
    assert "$record = Get-Content -Raw -Encoding UTF8 $RecordPath | ConvertFrom-Json ; $v = $record.values" in text
    assert "Set-UiAnswers $record.answers" in text
    assert "Invoke-UiRun -ResultPath $ResultPath -Body {" in text
    order = [text.index(s) for s in (
        "param(", "Import-Module", "$record =", "Set-UiAnswers", "Invoke-UiRun",
        "Connect-LegacyApp", "Clear-UiDialogs", "$before =", "Invoke-UiButton", "Wait-UiSuccess")]
    assert order == sorted(order)
    assert text.rstrip("\r\n").endswith("}")


def test_connect_with_process_and_exe():
    text = compile_(book_invoice())
    assert ("$app = Connect-LegacyApp -ProcessName 'FibuEingang' "
            "-ExePath 'C:\\apprentice\\guest\\dist\\FibuEingang.exe'") in text
    assert "Clear-UiDialogs $app" in text


def test_connect_without_exe():
    spec = book_invoice()
    del spec["app"]["exe"]
    text = compile_(spec)
    assert "$app = Connect-LegacyApp -ProcessName 'FibuEingang'\r\n" in text


# --- header ------------------------------------------------------------------------------

def header(spec):
    out = []
    for line in lines(spec):
        if not line.startswith("#"):
            break
        out.append(line)
    return out


def test_header_is_comment_lines_only_and_names_the_task():
    head = header(book_invoice())
    assert head and all(l.startswith("#") for l in head)
    joined = "\n".join(head)
    assert "book_invoice" in joined and "Book an incoming invoice" in joined
    assert "no model" in joined.lower()
    assert "Enters one supplier invoice and posts it." in joined  # newline collapsed
    assert "FIBU-EINGANG 2.3 - Mandant 001" in joined and "FibuEingang" in joined
    assert "# Taught:" in joined and "2026-12-18T12:40:00Z" in joined
    assert "# Compiled:" in joined and COMPILED_AT in joined
    assert head[-1] == "# Ends as: ok | rejected | needs_review | error"


def test_header_field_table():
    head = header(book_invoice())
    assert any(re.match(r"^# Incoming field\s+Screen field\s+Conversion$", l) for l in head)
    row = next(l for l in head if l.startswith("# invoice_date"))
    assert "BelDat (Text4)" in row
    assert transforms.describe_chain([{"op": "date", "in": "YYYY-MM-DD", "out": "DD.MM.YYYY"}]) in row
    check = next(l for l in head if l.startswith("# gross_amount"))
    assert "(cross-check, not typed)" in check
    assert any("currency" in l for l in head)  # ignored inputs are listed


def test_header_title_with_newline_cannot_escape_the_comment():
    spec = book_invoice()
    spec["title"] = "Book\r\n$app = evil\ninvoice"
    spec["description"] = "line one\n\nRemove-Item C:\\ -Recurse"
    spec["inputs"][0]["label"] = "Lief\nNr"
    for line in header(spec):
        assert line.startswith("#")
    assert not any(l.startswith("$app = evil") or l.startswith("Remove-Item") for l in lines(spec))


def test_long_description_is_wrapped_into_comment_lines():
    spec = book_invoice()
    spec["description"] = "word " * 60
    head = header(spec)
    assert all(len(l) <= 100 for l in head if "word" in l)
    assert sum("word" in l for l in head) > 1


# --- steps -------------------------------------------------------------------------------

def body(spec):
    return [l.strip() for l in lines(spec)]


def test_each_step_has_a_numbered_comment_before_its_call():
    b = body(book_invoice())
    i = b.index("# 3. BelDat <- invoice_date (%s)" % transforms.describe_chain(
        [{"op": "date", "in": "YYYY-MM-DD", "out": "DD.MM.YYYY"}]))
    assert b[i + 1].startswith("Set-UiText $app -Id 'Text4' -Type Edit -Value $v.invoice_date")
    assert any(l.startswith("# 1. ") and "Neu F2" in l for l in b)
    assert any(l.startswith("# 10. ") for l in b)


def test_bound_value_steps():
    b = body(book_invoice())
    assert "Set-UiText $app -Id 'Text1' -Type Edit -Value $v.supplier_no -Label 'LiefNr'" in b
    assert "Select-UiOption $app -Id 'Combo1' -Type ComboBox -Value $v.vat_rate -Label 'USt'" in b


def test_optional_field_is_wrapped():
    b = body(book_invoice())
    assert ("if ($null -ne $v.payment_block) { Set-UiCheck $app -Id 'Check1' -Type CheckBox "
            "-Value $v.payment_block -Label 'Zahlsperre' }") in b


def test_fixed_values():
    spec = book_invoice()
    spec["steps"].insert(5, {"do": "check", "target": target("Check2", "CheckBox"), "value": "on",
                             "const": True, "label": "Skonto"})
    spec["steps"].insert(5, {"do": "select", "target": target("Combo2", "ComboBox"), "value": "Netto 30 Tage",
                             "const": True, "label": "Zahlungsbed."})
    b = body(spec)
    assert "Set-UiText $app -Id 'Text7' -Type Edit -Value '3100' -Label 'KoSt'" in b
    assert "Select-UiOption $app -Id 'Combo2' -Type ComboBox -Value 'Netto 30 Tage' -Label 'Zahlungsbed.'" in b
    assert "Set-UiCheck $app -Id 'Check2' -Type CheckBox -Value $true -Label 'Skonto'" in b
    assert any(l.startswith("#") and "KoSt" in l and "fixed" in l for l in b)


@pytest.mark.parametrize("value, literal", [
    ("on", "$true"), ("off", "$false"), (True, "$true"), (False, "$false"), ("true", "$true"), ("false", "$false"),
])
def test_fixed_check_values(value, literal):
    spec = book_invoice()
    spec["steps"] = [{"do": "check", "target": target("Check2", "CheckBox"), "value": value, "label": "X"}]
    assert "Set-UiCheck $app -Id 'Check2' -Type CheckBox -Value %s -Label 'X'" % literal in body(spec)


def test_fixed_check_value_that_is_not_on_or_off_fails():
    spec = book_invoice()
    spec["steps"] = [{"do": "check", "target": target("Check2", "CheckBox"), "value": "maybe", "label": "X"}]
    with pytest.raises(ValueError):
        compile_(spec)


def test_expect_is_conditional_cross_check():
    b = body(book_invoice())
    assert ("if ($null -ne $v.gross_amount) { Assert-UiValue $app -Id 'Text6' -Type Edit "
            "-Expected $v.gross_amount -Label 'Brutto' -Field 'gross_amount' }") in b


def test_press_and_leave_the_field_key():
    b = body(book_invoice())
    assert "Invoke-UiButton $app -Id 'Command1' -Type Button -Label 'Neu F2'" in b
    assert "Send-UiKey $app 'TAB'" in b
    i = b.index("Send-UiKey $app 'TAB'")
    assert "leave the field" in b[i - 1] and b[i - 1].startswith("#")


def test_key_with_modifiers():
    spec = book_invoice()
    spec["steps"] = [{"do": "key", "key": "S", "mods": ["CTRL", "SHIFT"], "label": "CTRL+SHIFT+S"}]
    assert "Send-UiKey $app 'S' -Mods 'CTRL', 'SHIFT'" in body(spec)


def test_menu():
    spec = book_invoice()
    spec["steps"] = [{"do": "menu", "path": ["Datei", "Speichern*"], "label": "Datei > Speichern"}]
    assert "Invoke-UiMenu $app 'Datei', 'Speichern*'" in body(spec)


def test_dialog_with_button():
    b = body(book_invoice())
    assert ("Confirm-UiDialog $app -Title 'FIBU-EINGANG' -TextLike 'Beleg buchen`?' "
            "-ButtonId '6' -ButtonName 'Yes'") in b


def test_dialog_with_key_and_multiline_text():
    spec = book_invoice()
    spec["steps"] = [{"do": "dialog", "title": "Hinweis", "text": "Betrag 1.234,50 EUR\r\nweiter?",
                      "key": "ENTER", "label": "ENTER"}]
    b = body(spec)
    call = next(l for l in b if l.startswith("Confirm-UiDialog"))
    # The pattern's line break is a real LF inside the string, written without a raw newline.
    assert call == "Confirm-UiDialog $app -Title 'Hinweis' -TextLike ('Betrag * EUR' + \"`n\" + 'weiter`?') -Key 'ENTER'"


def test_success_reads_the_line_before_and_waits_for_a_change():
    b = body(book_invoice())
    assert "$before = Get-UiValue (Find-UiControl $app -Id 'StatusBar1' -Type StatusBar)" in b
    assert ("Wait-UiSuccess $app -Id 'StatusBar1' -Type StatusBar "
            "-Pattern '^Beleg ([\\d\\-./]+) gebucht\\.$' -Before $before") in b
    assert not any(l.startswith("Wait-UiQuiet") for l in b)


def test_without_success_waits_quiet():
    spec = book_invoice()
    spec["success"] = None
    b = body(spec)
    assert "Wait-UiQuiet $app" in b
    assert not any("$before" in l for l in b)


def test_tab_is_selected_by_name_like_a_person():
    spec = book_invoice()
    spec["steps"] = [{"do": "tab", "label": "Billing", "target": {
        "key": "main/TabItem:Billing", "automation_id": "", "name": "Billing", "control_type": "TabItem", "index": 1}}]
    b = body(spec)
    assert "# 1. tab Billing" in b
    assert "Select-UiTab $app -Name 'Billing' -Type TabItem -Label 'Billing'" in b


def test_tab_without_a_control_fails():
    spec = book_invoice()
    spec["steps"] = [{"do": "tab", "label": "Billing"}]
    with pytest.raises(ValueError):
        compile_(spec)


# --- selectors and quoting ---------------------------------------------------------------

def test_selector_by_name_and_index():
    spec = book_invoice()
    spec["steps"] = [
        {"do": "press", "target": {"key": "x", "automation_id": "", "name": "Speichern", "control_type": "Button", "index": 1}, "label": "Speichern"},
        {"do": "press", "target": {"key": "y", "automation_id": None, "name": "", "control_type": "Button", "index": 3}, "label": "OK"},
        {"do": "press", "target": {"automation_id": "Command9"}, "label": "Neu"},
    ]
    b = body(spec)
    assert "Invoke-UiButton $app -Name 'Speichern' -Type Button -Label 'Speichern'" in b
    assert "Invoke-UiButton $app -Name '' -Type Button -Index 3 -Label 'OK'" in b
    assert "Invoke-UiButton $app -Id 'Command9' -Label 'Neu'" in b


@pytest.mark.parametrize("ctype", ["Edit;Remove-Item", "Edit Box", "", "Edit1", "Ed-it"])
def test_control_type_must_be_letters_only(ctype):
    spec = book_invoice()
    spec["steps"] = [{"do": "press", "target": {"automation_id": "Command1", "control_type": ctype}, "label": "x"}]
    if ctype == "":
        assert "Invoke-UiButton $app -Id 'Command1' -Label 'x'" in body(spec)
    else:
        with pytest.raises(ValueError):
            compile_(spec)


def test_single_quotes_are_doubled_including_typographic_ones():
    spec = book_invoice()
    spec["steps"] = [{"do": "type", "target": target("Text9"), "value": "O'Brien \u2018x\u2019 \u201ay\u201b",
                      "const": True, "label": "Kunde's"}]
    assert ("Set-UiText $app -Id 'Text9' -Type Edit -Value 'O''Brien \u2018\u2018x\u2019\u2019 \u201a\u201ay\u201b\u201b' "
            "-Label 'Kunde''s'") in body(spec)


def test_field_name_that_is_not_an_identifier_is_quoted():
    spec = book_invoice()
    spec["inputs"].append(field("cost-center", "KoSt", "Text7", []))
    spec["steps"] = [{"do": "type", "target": target("Text7"), "input": "cost-center", "label": "KoSt"}]
    assert "Set-UiText $app -Id 'Text7' -Type Edit -Value $v.'cost-center' -Label 'KoSt'" in body(spec)


def test_literal_with_line_break_has_no_raw_newline():
    spec = book_invoice()
    spec["steps"] = [{"do": "type", "target": target("Text9", "Document"), "value": "a\nb", "const": True, "label": "Notiz"}]
    assert "Set-UiText $app -Id 'Text9' -Type Document -Value ('a' + \"`n\" + 'b') -Label 'Notiz'" in body(spec)


# --- refusals ----------------------------------------------------------------------------

def test_unknown_step_kind_is_a_value_error():
    spec = book_invoice()
    spec["steps"].append({"do": "teleport", "label": "x"})
    with pytest.raises(ValueError, match="teleport"):
        compile_(spec)


def test_step_bound_to_an_unknown_field_is_a_value_error():
    spec = book_invoice()
    spec["steps"][1]["input"] = "no_such_field"
    with pytest.raises(ValueError, match="no_such_field"):
        compile_(spec)


def test_missing_target_or_process_is_a_value_error():
    spec = book_invoice()
    del spec["steps"][0]["target"]
    with pytest.raises(ValueError):
        compile_(spec)
    spec = book_invoice()
    spec["app"]["process"] = ""
    with pytest.raises(ValueError):
        compile_(spec)


def test_contract_is_not_modified():
    spec = book_invoice()
    before = copy.deepcopy(spec)
    compile_(spec)
    assert spec == before


# --- ps_like -----------------------------------------------------------------------------

@pytest.mark.parametrize("text, pattern", [
    ("Beleg buchen?", "Beleg buchen`?"),
    ("W101: Betrag über Freigabegrenze (12.500,00).\nTrotzdem buchen?",
     "W*: Betrag über Freigabegrenze (*).\nTrotzdem buchen`?"),
    ("Beleg 2026-000001 gebucht.", "Beleg * gebucht."),
    ("[x] *wichtig* `a`", "`[x`] `*wichtig`* ``a``"),
    ("12 13 Tage", "* * Tage"),
    ("1\u00a0481,40 EUR", "* EUR"),
    ("Zeile\r\nzwei", "Zeile\nzwei"),
    ("", ""),
])
def test_ps_like(text, pattern):
    assert compiler.ps_like(text) == pattern


def test_ps_like_collapses_only_wildcards_not_escaped_stars():
    assert compiler.ps_like("1*2") == "*`**"
    assert compiler.ps_like("**") == "`*`*"


# --- writing the file --------------------------------------------------------------------

def test_write_script_uses_utf8_bom_and_crlf(tmp_path):
    spec = book_invoice()
    spec["title"] = "Rechnung für Lieferant"
    path = tmp_path / "skills" / "book_invoice" / "run.ps1"
    text = compiler.write_script(spec, path, compiled_at=COMPILED_AT)
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert raw[3:].decode("utf-8") == text
    assert "für".encode("utf-8") in raw
    assert b"\n" not in raw.replace(b"\r\n", b"")
