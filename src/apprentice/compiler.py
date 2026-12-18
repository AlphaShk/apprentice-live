"""Contract -> run.ps1 (Windows PowerShell 5.1, UTF-8 BOM). No model.

The script is a plain list of calls into guest/LegacyUI.psm1, one per step of the contract,
so a person can read what will happen to the application. The same contract always gives the
same script, except the "# Compiled" line (the service ignores that line when it compares
the script with what the guest already has). docs/knowledge/ANALYSIS.md section 9.
"""

from __future__ import annotations

import re
import textwrap
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import transforms

CRLF = "\r\n"
INDENT = "    "
WRAP = 92

# PowerShell treats the typographic single quotes as quote characters too, so each of them
# has to be doubled inside a single-quoted string, like the ASCII one.
_SINGLE_QUOTES = "'‘’‚‛"
_CONTROL_TYPE = re.compile(r"^[A-Za-z]+$")
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# A number as an application prints it: digits, with separators between digit groups
# (1.234,50  2026-000001  03/12/2026  1 481,40 with a no-break space).
_NUMBER = re.compile(r"\d+(?:[.,'/\-  ]\d+)*")
_LIKE_SPECIAL = "[]*?`"

_ON = {"on", "true"}
_OFF = {"off", "false"}

_INTRO = (
    "Written from one demonstration of the task. No model runs here: the same record always "
    "gives the same keystrokes. Values arrive already converted to what the screen expects; "
    "each write is read back, and a window nobody taught stops the run."
)
_LEAVE_FIELD = "the app fills in other fields when this one is left, and the next step checks them"


def compile_script(spec: dict[str, Any], compiled_at: str | None = None) -> str:
    """The run.ps1 text for a contract, lines joined with CRLF, ending with CRLF.

    Raises ValueError for a contract that cannot be turned into a safe script (unknown step
    kind, a step bound to a field the contract does not have, a control type that is not a
    plain word), so the service never saves a bad contract.
    """
    if compiled_at is None:
        compiled_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    app = spec.get("app") or {}
    process = app.get("process")
    if not process:
        raise ValueError("The contract names no application process to connect to.")
    inputs = {f["name"]: f for f in spec.get("inputs") or []}

    lines = _header(spec, compiled_at)
    lines += [
        "",
        "param([Parameter(Mandatory)][string]$RecordPath, [string]$ResultPath = '')",
        "$ErrorActionPreference = 'Stop'",
        "Import-Module (Join-Path $PSScriptRoot '..\\..\\guest\\LegacyUI.psm1')",
        "$record = Get-Content -Raw -Encoding UTF8 $RecordPath | ConvertFrom-Json ; $v = $record.values",
        "Set-UiAnswers $record.answers",
        "",
        "Invoke-UiRun -ResultPath $ResultPath -Body {",
    ]
    body = []
    connect = "$app = Connect-LegacyApp -ProcessName " + ps_string(process)
    if app.get("exe"):
        connect += " -ExePath " + ps_string(app["exe"])
    body.append(connect)
    body.append("Clear-UiDialogs $app")
    success = spec.get("success")
    if success:
        if not success.get("target"):
            raise ValueError("The success signal names no control.")
        body.append("# The status line before the first step: only a change from it counts as done.")
        body.append("$before = Get-UiValue (Find-UiControl $app %s)" % _selector(success["target"]))
    for number, step in enumerate(spec.get("steps") or [], start=1):
        body.append("")
        body += _step(number, step, inputs)
    body.append("")
    if success:
        body.append("# Done when the app says so where it said so while being taught.")
        body.append("Wait-UiSuccess $app %s -Pattern %s -Before $before"
                    % (_selector(success["target"]), ps_string(success.get("regex") or "")))
    else:
        body.append("# Taught without a confirmation from the app: done when no window appears.")
        body.append("Wait-UiQuiet $app")
    lines += [INDENT + line if line else "" for line in body]
    lines.append("}")
    return CRLF.join(line.rstrip() for line in lines) + CRLF


def write_script(spec: dict[str, Any], path: str | Path, compiled_at: str | None = None) -> str:
    """Compile and write run.ps1 with a UTF-8 BOM (PowerShell 5.1 reads a file without one as
    ANSI and garbles umlauts). Returns the text written."""
    text = compile_script(spec, compiled_at)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
    return text


def ps_like(text: str) -> str:
    """A PowerShell -like pattern for a text the application shows, such as a dialog's
    question: the wildcard characters are escaped and every number becomes *, so the same
    question about another amount or document number still matches. Line breaks become LF,
    as the guest reads dialog text."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    last_wild = False
    pos = 0
    for m in _NUMBER.finditer(text):
        literal = text[pos:m.start()]
        if literal:
            out.append(_like_escape(literal))
            last_wild = False
        if not last_wild:
            out.append("*")
            last_wild = True
        pos = m.end()
    if text[pos:]:
        out.append(_like_escape(text[pos:]))
    return "".join(out)


def ps_string(value: str) -> str:
    """A PowerShell expression for a literal text: single-quoted with quotes doubled. A text
    with line breaks becomes a concatenation with "`n", so no raw newline ends up in the
    script (lines are CRLF, and a CR inside a value would change it)."""
    parts = value.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    quoted = ["'" + "".join(c * 2 if c in _SINGLE_QUOTES else c for c in p) + "'" for p in parts]
    if len(quoted) == 1:
        return quoted[0]
    return "(" + ' + "`n" + '.join(quoted) + ")"


# --- header ------------------------------------------------------------------------------

def _header(spec: dict[str, Any], compiled_at: str) -> list[str]:
    app = spec.get("app") or {}
    name = _one_line(spec.get("name"))
    title = _one_line(spec.get("title")) or name
    out = ["# run.ps1 for '%s': %s" % (name, title), "#"]
    out += _wrapped(_INTRO)
    description = _one_line(spec.get("description"))
    if description:
        out.append("#")
        out += _wrapped(description)
    out.append("#")
    window = _one_line(app.get("window_title"))
    out.append("# Application: %sprocess %s" % (("window '%s', " % window) if window else "",
                                                _one_line(app.get("process"))))
    out.append("# Taught:   %s" % (_one_line(spec.get("created")) or "unknown"))
    out.append("# Compiled: %s" % compiled_at)
    out.append("#")
    rows = [("Incoming field", "Screen field", "Conversion")]
    for f in spec.get("inputs") or []:
        control = f.get("control") or {}
        screen = _one_line(f.get("label")) or _one_line(control.get("name"))
        aid = _one_line(control.get("automation_id"))
        if aid:
            screen = "%s (%s)" % (screen, aid) if screen else aid
        conversion = _describe(f.get("transform"))
        if f.get("role") == "check":
            conversion += " (cross-check, not typed)"
        rows.append((_one_line(f.get("name")), screen, conversion))
    w0 = max(len(r[0]) for r in rows)
    w1 = max(len(r[1]) for r in rows)
    out += ["# %s  %s  %s" % (r[0].ljust(w0), r[1].ljust(w1), r[2]) for r in rows]
    ignored = [_one_line(n) for n in spec.get("ignored_inputs") or []]
    if ignored:
        out.append("# Accepted and ignored: %s" % ", ".join(ignored))
    out.append("#")
    out.append("# Ends as: ok | rejected | needs_review | error")
    return out


def _wrapped(text: str) -> list[str]:
    return ["# " + line for line in textwrap.wrap(text, WRAP, break_long_words=False,
                                                   break_on_hyphens=False)]


def _one_line(value: Any) -> str:
    """Text safe for a comment line: every run of whitespace, line breaks included, becomes
    one space, so a title cannot end its comment and start a command."""
    if value is None:
        return ""
    return " ".join(str(value).split())


def _describe(chain: Any) -> str:
    return _one_line(transforms.describe_chain(list(chain or [])))


# --- steps -------------------------------------------------------------------------------

def _step(number: int, step: dict[str, Any], inputs: dict[str, dict[str, Any]]) -> list[str]:
    kind = step.get("do")
    label = _one_line(step.get("label"))
    head = "# %d. " % number

    if kind in ("type", "select", "check"):
        command = {"type": "Set-UiText", "select": "Select-UiOption", "check": "Set-UiCheck"}[kind]
        sel = _selector(_target(step, number))
        field = step.get("input")
        if field:
            f = _field(inputs, field, number)
            call = "%s $app %s -Value %s -Label %s" % (command, sel, _value_of(field), ps_string(label))
            comment = "%s%s <- %s (%s)" % (head, label, _one_line(field), _describe(f.get("transform")))
            if not f.get("required", True):
                call = "if ($null -ne %s) { %s }" % (_value_of(field), call)
            return [comment, call]
        value = step.get("value")
        literal = _check_literal(value, number) if kind == "check" else ps_string(_text(value))
        call = "%s $app %s -Value %s -Label %s" % (command, sel, literal, ps_string(label))
        return ["%s%s = %s (fixed value)" % (head, label, _one_line(_text(value))), call]

    if kind == "expect":
        field = step.get("input")
        if not field:
            raise ValueError("Step %d (expect) names no field to compare." % number)
        _field(inputs, field, number)
        sel = _selector(_target(step, number))
        call = "if ($null -ne %s) { Assert-UiValue $app %s -Expected %s -Label %s -Field %s }" % (
            _value_of(field), sel, _value_of(field), ps_string(label), ps_string(field))
        return ["%s%s =? %s (cross-check, not typed)" % (head, label, _one_line(field)), call]

    if kind == "press":
        sel = _selector(_target(step, number))
        return ["%spress %s" % (head, label),
                "Invoke-UiButton $app %s -Label %s" % (sel, ps_string(label))]

    if kind == "tab":
        sel = _selector(_target(step, number))
        return ["%stab %s" % (head, label),
                "Select-UiTab $app %s -Label %s" % (sel, ps_string(label))]

    if kind == "key":
        key = step.get("key")
        if not key:
            raise ValueError("Step %d (key) names no key." % number)
        call = "Send-UiKey $app %s" % ps_string(str(key))
        mods = list(step.get("mods") or [])
        if mods:
            call += " -Mods " + ", ".join(ps_string(str(m)) for m in mods)
        why = _one_line(step.get("why"))
        comment = "%skey %s" % (head, label or _one_line(key))
        if why == "leave the field":
            comment += ": leave the field (%s)" % _LEAVE_FIELD
        elif why:
            comment += ": " + why
        return [comment, call]

    if kind == "menu":
        path = [str(p) for p in step.get("path") or []]
        if not path:
            raise ValueError("Step %d (menu) has an empty menu path." % number)
        return ["%smenu %s" % (head, label or " > ".join(_one_line(p) for p in path)),
                "Invoke-UiMenu $app " + ", ".join(ps_string(p) for p in path)]

    if kind == "dialog":
        call = "Confirm-UiDialog $app"
        if step.get("title"):
            call += " -Title " + ps_string(str(step["title"]))
        if step.get("text"):
            call += " -TextLike " + ps_string(ps_like(str(step["text"])))
        press = step.get("press") or {}
        if press.get("automation_id") or press.get("name"):
            if press.get("automation_id"):
                call += " -ButtonId " + ps_string(str(press["automation_id"]))
            if press.get("name"):
                call += " -ButtonName " + ps_string(str(press["name"]))
            answer = _one_line(press.get("name") or press.get("automation_id"))
        elif step.get("key"):
            call += " -Key " + ps_string(str(step["key"]))
            answer = "the key " + _one_line(step["key"])
        else:
            raise ValueError("Step %d (dialog) says neither which button nor which key answers it." % number)
        question = _one_line(step.get("text")) or _one_line(step.get("title"))
        return ["%sthe app asks '%s': answer with %s" % (head, question, answer), call]

    raise ValueError("Step %d has an unknown kind %r." % (number, kind))


def _target(step: dict[str, Any], number: int) -> dict[str, Any]:
    target = step.get("target")
    if not target:
        raise ValueError("Step %d (%s) names no control." % (number, step.get("do")))
    return target


def _field(inputs: dict[str, dict[str, Any]], name: str, number: int) -> dict[str, Any]:
    if name not in inputs:
        raise ValueError("Step %d uses the field %r, which the contract does not list." % (number, name))
    return inputs[name]


def _selector(target: dict[str, Any]) -> str:
    """How Find-UiControl finds the control again: by AutomationId if it has one, else by name;
    the control type is written unquoted, so it must be a plain word (a trace is input, not code)."""
    aid = target.get("automation_id")
    if aid:
        sel = "-Id " + ps_string(str(aid))
    else:
        sel = "-Name " + ps_string(str(target.get("name") or ""))
    ctype = target.get("control_type")
    if ctype:
        if not _CONTROL_TYPE.match(str(ctype)):
            raise ValueError("Control type %r is not a plain word." % ctype)
        sel += " -Type " + str(ctype)
    index = target.get("index") or 1
    if int(index) > 1:
        sel += " -Index %d" % int(index)
    return sel


def _value_of(field: str) -> str:
    if _IDENTIFIER.match(field):
        return "$v." + field
    return "$v." + ps_string(field)


def _check_literal(value: Any, number: int) -> str:
    text = _text(value).strip().lower()
    if text in _ON:
        return "$true"
    if text in _OFF:
        return "$false"
    raise ValueError("Step %d sets a check box to %r, which is neither on nor off." % (number, value))


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _like_escape(text: str) -> str:
    return "".join("`" + c if c in _LIKE_SPECIAL else c for c in text)
