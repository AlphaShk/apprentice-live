"""Researcher battery: variations on a test copy, rules quoted from the application with evidence.

A demonstration shows one record that worked. The battery sends that record again with one
typed value changed per experiment and keeps what the application answered, in its own
words, with the record that shows it. No model and no interpretation here: an agent's reading
of a rule goes in `meaning`, and only through check_evidence. The service runs the probes
through its normal queue. docs/knowledge/ANALYSIS.md section 11.
"""

from __future__ import annotations

import copy
import datetime as dt
import os
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from . import transforms

DEMO_APPS = ("FibuEingang",)

_APP_CODE = re.compile(r"\b[A-Z]{1,3}\d{2,4}\b")
_IBAN = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{10,30}$")
_DIGITS = re.compile(r"^\d{2,12}$")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(.*)$")
_PLAIN_NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)$")
LONG_TEXT = 120


class EvidenceRefused(ValueError):
    """A proposed rule does not quote a record that reached the application. The message is a
    sentence for the person or agent who proposed it."""


# --- which application may be experimented on --------------------------------------------

def is_sandbox(spec: dict[str, Any], sandbox_apps: str | None = None) -> bool:
    """True only for a known test copy: the demo application, or a process listed in
    APPRENTICE_SANDBOX_APPS (comma-separated; the service passes settings.sandbox_apps).
    Experiments save test records, so anything else is refused."""
    process = str((spec.get("app") or {}).get("process") or "").strip()
    if not process:
        return False
    if sandbox_apps is None:
        sandbox_apps = os.environ.get("APPRENTICE_SANDBOX_APPS", "")
    allowed = {a.strip().casefold() for a in sandbox_apps.split(",") if a.strip()}
    allowed |= {a.casefold() for a in DEMO_APPS}
    return process.casefold() in allowed


# --- what to try -------------------------------------------------------------------------

def base_record(spec: dict[str, Any], example: dict[str, Any]) -> dict[str, Any]:
    """The example reduced to typed fields. Cross-check fields are left out on purpose: when a
    typed value changes, what the application derives from it changes too."""
    typed = [f["name"] for f in spec.get("inputs") or [] if f.get("role") != "check"]
    return {name: example[name] for name in typed if name in example}


def plan_probes(spec: dict[str, Any], example: dict[str, Any]) -> list[dict[str, Any]]:
    """The experiments, in order: the record as demonstrated (reset first; it must be accepted
    or nothing else means anything), the same record again without a reset (duplicate checks),
    then one variation of one typed field at a time, each after a reset."""
    known = {f["name"] for f in spec.get("inputs") or []}
    demonstrated = {k: v for k, v in example.items() if k in known}
    probes = [
        _probe("as_demonstrated", None, {}, "the record as it was demonstrated", demonstrated, True),
        _probe("sent_twice", None, {}, "the same record a second time", demonstrated, False),
    ]
    base = base_record(spec, example)
    for field in spec.get("inputs") or []:
        name = field["name"]
        if field.get("role") == "check" or name not in base:
            continue
        for suffix, value, why in _variations(field, base[name]):
            record = dict(base)
            record[name] = value
            probes.append(_probe("%s:%s" % (name, suffix), name, {name: value}, why, record, True))
    return probes


def _probe(pid: str, field: str | None, tried: dict, why: str, record: dict, reset: bool) -> dict[str, Any]:
    return {"id": pid, "field": field, "tried": tried, "why": why, "record": record, "reset": reset}


def _variations(field: dict[str, Any], value: Any) -> list[tuple[str, Any, str]]:
    """(id suffix, value, what was tried in plain words) for one typed field. Every variation
    still fits the contract's format, so prepare lets it through and the answer comes from the
    application. The first kind that fits the field decides; codes nobody taught are not
    invented."""
    ops = {op.get("op"): op for op in field.get("transform") or []}
    kind = field.get("type")
    label = field.get("label") or field["name"]

    if "map" in ops:
        out = []
        for code in (ops["map"].get("map") or {}):
            if transforms.canon(code) == transforms.canon(value):
                continue
            out.append(("option_%s" % code, _like_caller(code, value),
                        "another %s the contract knows (%s)" % (label, code)))
        return out

    if kind == "boolean" or "bool" in ops:
        return [("flipped", _flip(value), "the other state of %s" % label)]

    if (kind == "date" or "date" in ops) and isinstance(value, str) and _ISO_DATE.match(value.strip()):
        return [("long_ago", _shift_years(value, -25), "a date 25 years back"),
                ("far_ahead", _shift_years(value, 9), "a date 9 years ahead")]

    number = _number(value)
    if (kind == "number" or "decimal" in ops) and number is not None:
        return [("zero", _like_number(Decimal(0), value), "zero"),
                ("negative", _like_number(-abs(number), value), "a negative amount"),
                ("hundredfold", _like_number((number * 100).quantize(Decimal("0.01")), value, places=2),
                 "a hundred times the amount")]

    if isinstance(value, str):
        text = value.strip()
        if _IBAN.match(text):
            check = "01" if text[2:4] == "00" else "00"
            return [("wrong_check_digits", text[:2] + check + text[4:],
                     "the same account number with wrong check digits")]
        if _DIGITS.match(text):
            filler = "8" if set(text) == {"9"} else "9"
            return [("unknown_number", filler * len(text), "a number of the same length that was never seen")]
        if len(text) >= 3 and not any(c.isdigit() for c in text):
            long = text
            while len(long) <= LONG_TEXT:
                long += " " + text
            return [("very_long", long, "the same text repeated to over %d characters" % LONG_TEXT)]
    return []


def _like_caller(code: str, example: Any) -> Any:
    """A code sent the way the caller sent the example: as a number if they used a number."""
    if isinstance(example, (int, float)) and not isinstance(example, bool):
        n = _number(code)
        if n is not None:
            return int(n) if n == n.to_integral_value() and isinstance(example, int) else float(n)
    return code


def _flip(value: Any) -> Any:
    if isinstance(value, bool):
        return not value
    on = transforms.canon(value).lower() in {"true", "1", "yes", "y", "ja", "j", "on"}
    return not on


def _shift_years(value: str, years: int) -> str:
    y, m, d, rest = _ISO_DATE.match(value.strip()).groups()
    return "%04d-%s-%02d%s" % (int(y) + years, m, min(int(d), 28), rest)


def _number(value: Any) -> Decimal | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    if isinstance(value, str) and _PLAIN_NUMBER.match(value.strip()):
        try:
            return Decimal(value.strip())
        except InvalidOperation:
            return None
    return None


def _like_number(n: Decimal, example: Any, places: int | None = None) -> Any:
    """The number in the example's own type: int stays int, float stays float, text keeps its
    number of decimals (or `places`)."""
    if isinstance(example, int):
        return int(n) if n == n.to_integral_value() else float(n)
    if isinstance(example, float):
        return float(n)
    text = str(example).strip()
    decimals = len(text.split(".", 1)[1]) if "." in text else 0
    if places is not None:
        decimals = max(decimals, places) if decimals else places
    return format(n.quantize(Decimal(1).scaleb(-decimals)) if decimals else n.to_integral_value(), "f")


# --- what the application said -----------------------------------------------------------

def rule_from(probe: dict[str, Any], job: dict[str, Any]) -> dict[str, Any] | None:
    """A rule from one finished experiment, or None when the application accepted the record
    or never saw it (a record stopped before the application is about the contract, not about
    the application)."""
    if job.get("stage") != "app":
        return None
    data = job.get("data") or {}
    status = job.get("status")
    message = _squash(job.get("message"))
    buttons = None
    if data.get("question"):
        outcome, says = "asks", _squash(data["question"])
        buttons = list(data.get("buttons") or [])
    elif status == "rejected":
        outcome, says = "rejected", message
    elif data.get("field"):
        outcome, says = "differs", message
    elif status == "needs_review":
        outcome, says = "stopped", message
    else:
        return None
    code = _APP_CODE.search(says)
    rule = {
        "id": code.group(0) if code else probe["id"],
        "field": probe.get("field"),
        "tried": copy.deepcopy(probe.get("tried") or {}),
        "what": probe.get("why") or "",
        "outcome": outcome,
        "app_says": says,
        "meaning": "",
        "evidence": {"record": job.get("id"), "screenshot": job.get("screenshot") or ""},
        "source": "observed",
    }
    if buttons is not None:
        rule["buttons"] = buttons
    return rule


def merge_rules(existing: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rules with newer observations in. The same rule is the same id with the same field,
    or either has no field. Newer replaces older, but the field stays known and a written
    meaning is kept unless the new rule brings its own. When both cite the same record
    (someone adding a meaning to a battery finding), tried and what stay as observed."""
    out = [copy.deepcopy(r) for r in existing or []]
    for rule in new or []:
        rule = copy.deepcopy(rule)
        at = next((i for i, old in enumerate(out) if _same_rule(old, rule)), None)
        if at is None:
            out.append(rule)
            continue
        old = out[at]
        if not rule.get("field") and old.get("field"):
            rule["field"] = old["field"]
        if not rule.get("meaning") and old.get("meaning"):
            rule["meaning"] = old["meaning"]
        if _record(old) and _record(old) == _record(rule):
            rule["tried"] = old.get("tried", rule.get("tried"))
            rule["what"] = old.get("what", rule.get("what"))
        out[at] = rule
    return out


def _same_rule(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a.get("id") != b.get("id"):
        return False
    return not a.get("field") or not b.get("field") or a.get("field") == b.get("field")


def _record(rule: dict[str, Any]) -> Any:
    return (rule.get("evidence") or {}).get("record")


def check_evidence(rule: dict[str, Any], job: dict[str, Any] | None, skill: str) -> None:
    """Refuse a rule proposed by an agent or a person unless it quotes a record of this skill
    that reached the application. Raises EvidenceRefused with a sentence saying why."""
    record = _record(rule) or "(none given)"
    if job is None:
        raise EvidenceRefused("There is no record %s, so the rule has no evidence." % record)
    if job.get("skill") != skill:
        raise EvidenceRefused("Record %s belongs to the task '%s', not to '%s'." % (record, job.get("skill"), skill))
    if job.get("stage") != "app":
        raise EvidenceRefused("Record %s never reached the application, so it cannot show what the "
                              "application says." % record)
    quote = _squash(rule.get("app_says"))
    if len(quote) < 4:
        raise EvidenceRefused("The rule must quote what the application said, in at least 4 characters.")
    data = job.get("data") or {}
    said = [_squash(job.get("message")), _squash(data.get("question"))]
    said.append(" ".join(s for s in said if s))
    if not any(quote in s for s in said):
        raise EvidenceRefused("Record %s does not show the application saying \"%s\"." % (record, quote))


def _squash(value: Any) -> str:
    return " ".join(str(value or "").split())
