"""Call cases: a record that needs a person, as the voice agent sees it, and the way back.

`case_from_job` turns a job of the service into a case (or None: the job stays on the review
page), and `decision_to_retry` turns the person's confirmed decision into the one call the
gateway makes to the service. Both follow docs/ARCHITECTURE.md, "Voice gateway", which is the
whole mapping. Pure functions: no network, no clock, no model.

The application's own words are never rewritten or translated here. `text_en` and every
option's `say_en` are left null; the gateway fills them in (issue #25).
"""

from __future__ import annotations

import re
from calendar import monthrange
from typing import NamedTuple

from apprentice import compiler, transforms
from apprentice.voice import settings as voice_settings

# Problem kinds of `understand.prepare` that a room can clear, with their route and answer.
_INTAKE = {"format": "submitter", "missing": "submitter", "unmapped": "expert"}

USE_APPLICATION = "use_application"
HOLD = "hold"

_ISO_IN = {"YYYY-MM-DD", "%Y-%m-%d"}
_SLASHED_DATE = re.compile(r"\s*(\d{1,2})([/.\-])(\d{1,2})\2(\d{4})\s*")
_AS_IS_OPS = {"text"}

NOT_OFFERED = "That is not one of the choices I offered, so I did not send it."
NO_ALWAYS = "This one cannot be remembered for next time; it is decided for this record only."
NEED_OPTION = "I need one of the choices I offered before I can send it."
NEED_VALUE = "I need the new value before I can send it."
NOT_A_DECISION = "I did not get a decision I can send."
ALREADY_DECIDED = "This record was already decided."


class Refused(Exception):
    """A decision the gateway must not relay. `say` is one sentence the agent can read aloud;
    `status` is the gateway's HTTP status (422 for a bad decision, 409 when the record is no
    longer waiting)."""

    def __init__(self, status: int, say: str):
        super().__init__(say)
        self.status = status
        self.say = say


class Relay(NamedTuple):
    """The one call the gateway makes for a decision: `POST /api/jobs/{id}/<call>` with
    `body` as JSON. `call` is "retry" or "dismiss"; `body` is None for "dismiss"."""

    call: str
    body: dict | None


def case_from_job(job: dict, spec: dict, settings: dict) -> dict | None:
    """The call case for one job, or None when the job is not for a room.

    `job` is the service's job (`GET /api/jobs/{id}`), `spec` the skill's contract
    (`GET /api/skills/{name}`), `settings` the whole of voice/settings.json (keyed by skill).
    """
    if not isinstance(job, dict) or not isinstance(spec, dict):
        return None
    status = job.get("status")
    if status == "needs_review":
        made = _from_problems(job, spec) or _from_question(job) or _from_mismatch(job, spec)
    elif status == "rejected":
        made = _from_rejection(job, spec)
    else:
        made = None
    if made is None:
        return None
    voice = voice_settings.for_skill(settings, str(job.get("skill") or ""), spec)
    case = {
        "id": str(job.get("id") or ""),
        "skill": str(job.get("skill") or ""),
        "kind": made["kind"],
        "route": made["route"],
        "summary": _summary(job.get("record"), voice["summary_fields"]),
        "app_language": voice["app_language"],
        "text": made["text"],
        "text_source": made["text_source"],
        "text_en": None,
        "field": made.get("field"),
        "label": made.get("label"),
        "value": made.get("value"),
        "answer": "option" if made.get("options") else "value",
        "options": [
            {"say": say, "say_en": None, "send": send} for say, send in made.get("options") or []
        ],
        "may_always": made["kind"] == "question"
        and not any(_like(p, made["text"]) for p in voice["never_always"]),
        "since": str(job.get("finished") or job.get("created") or ""),
    }
    return case


def decision_to_retry(case: dict, decision: object, job: dict, spec: dict) -> Relay:
    """The service call for a confirmed decision, or `Refused`.

    `case` must have been made by `case_from_job` from this same `job` and `spec`; the gateway
    reads the job again just before deciding. `heard` and `call_id` are the gateway's to log;
    they do not change what is relayed.
    """
    if job.get("status") not in ("needs_review", "rejected"):
        raise Refused(409, ALREADY_DECIDED)
    if not isinstance(decision, dict):
        raise Refused(422, NOT_A_DECISION)
    always = decision.get("always", False)
    if not isinstance(always, bool):
        raise Refused(422, NOT_A_DECISION)
    if always and not case.get("may_always"):
        raise Refused(422, NO_ALWAYS)
    kind = case["kind"]
    record = dict(job.get("record") or {})
    field = case.get("field")

    if case["answer"] == "option":
        if "value" in decision:
            raise Refused(422, NEED_OPTION)
        option = decision.get("option")
        if not isinstance(option, str):
            raise Refused(422, NEED_OPTION)
        if option not in [o["send"] for o in case["options"]]:
            raise Refused(422, NOT_OFFERED)
        if kind == "question":
            return Relay("retry", {"answer": {"question": case["text"], "press": option,
                                              "always": always}})
        if kind == "unmapped":
            return Relay("retry", {"mapping": {"field": field, "code": record.get(field),
                                               "option": option}})
        if kind == "mismatch":
            if option == HOLD:
                return Relay("dismiss", None)
            back = _back_to_record(spec, field, (job.get("data") or {}).get("app_value"))
            if back is None:  # the case was not made from this job and spec
                raise Refused(422, NOT_OFFERED)
            return Relay("retry", {"record": {**record, field: back}})
        # format with both readings of a date
        return Relay("retry", {"record": {**record, field: option}})

    if "option" in decision:
        raise Refused(422, NEED_VALUE)
    value = decision.get("value")
    if not isinstance(value, str) or not value.strip():
        raise Refused(422, NEED_VALUE)
    return Relay("retry", {"record": {**record, field: value.strip()}})


# --- one maker per kind; each returns the kind's parts or None -------------------------------

def _from_problems(job: dict, spec: dict) -> dict | None:
    problems = [p for p in job.get("problems") or [] if isinstance(p, dict)]
    if not problems or job.get("stage") not in ("intake", "", None):
        return None
    if any(p.get("kind") not in _INTAKE for p in problems):
        return None  # something only the review page can sort out
    first = problems[0]
    kind = first["kind"]
    field = first.get("field")
    item = _input(spec, field)
    if item is None:
        return None
    made = {
        "kind": kind,
        "route": _INTAKE[kind],
        "text": str(first.get("message") or ""),
        "text_source": "service",
        "field": field,
        "label": item.get("label") or field,
        "value": _record_value(job, field, first.get("value")),
    }
    if kind == "unmapped":
        options = [o for o in first.get("options") or [] if isinstance(o, str)]
        if not options:
            return None
        made["options"] = [(o, o) for o in options]
    elif kind == "format":
        readings = _date_readings(made["value"], item)
        if readings:
            made["options"] = [(r, r) for r in readings]
    return made


def _from_question(job: dict) -> dict | None:
    data = job.get("data") or {}
    question = data.get("question")
    buttons = [b for b in data.get("buttons") or [] if isinstance(b, str) and b]
    if not isinstance(question, str) or not question or not buttons:
        return None
    return {
        "kind": "question",
        "route": "expert",
        "text": question,
        "text_source": "application",
        "options": [(b, b) for b in buttons],
    }


def _from_mismatch(job: dict, spec: dict) -> dict | None:
    data = job.get("data") or {}
    field = data.get("field")
    if not isinstance(field, str) or not field or "app_value" not in data:
        return None
    app_value = data.get("app_value")
    item = _input(spec, field)
    options = []
    if _back_to_record(spec, field, app_value) is not None:
        options.append((f"use the application's value, {app_value}", USE_APPLICATION))
    options.append(("hold the record; it is not entered", HOLD))
    return {
        "kind": "mismatch",
        "route": "expert",
        "text": str(job.get("message") or ""),
        "text_source": "service",
        "field": field,
        "label": (item or {}).get("label") or data.get("label") or field,
        "value": _record_value(job, field, data.get("sent_value")),
        "options": options,
    }


def _from_rejection(job: dict, spec: dict) -> dict | None:
    message = job.get("message")
    if not isinstance(message, str) or not message.strip():
        return None
    for rule in spec.get("rules") or []:
        if not isinstance(rule, dict) or rule.get("outcome") != "rejected":
            continue
        field = rule.get("field")
        said = rule.get("app_says")
        item = _input(spec, field)
        if item is None or item.get("role") == "check":
            continue
        if not isinstance(said, str) or not said.strip():
            continue
        if not _like(compiler.ps_like(said.strip()), message.strip()):
            continue
        return {
            "kind": "refused_fixable",
            "route": "submitter",
            "text": message,
            "text_source": "application",
            "field": field,
            "label": item.get("label") or field,
            "value": _record_value(job, field, None),
        }
    return None


# --- helpers ---------------------------------------------------------------------------------

def _input(spec: dict, name: object) -> dict | None:
    if not isinstance(name, str) or not name:
        return None
    for item in spec.get("inputs") or []:
        if isinstance(item, dict) and item.get("name") == name:
            return item
    return None


def _record_value(job: dict, field: str, fallback: object) -> object:
    record = job.get("record") or {}
    if isinstance(record, dict) and field in record:
        return record[field]
    return fallback


def _summary(record: object, fields: list[str]) -> str:
    record = record if isinstance(record, dict) else {}
    parts = []
    for name in fields:
        value = record.get(name)
        if value is None or isinstance(value, bool):
            continue
        text = value if isinstance(value, str) else transforms.canon(value)
        if text.strip():
            parts.append(text.strip())
    return ", ".join(parts)


def _date_readings(value: object, item: dict) -> list[str]:
    """Both ISO readings of a date written as 03/12/2026, when the field's chain reads ISO
    dates and the two readings are different real days. Otherwise nothing: the person gives
    the value."""
    dates = [op for op in item.get("transform") or [] if isinstance(op, dict) and op.get("op") == "date"]
    if len(dates) != 1 or dates[0].get("in") not in _ISO_IN or not isinstance(value, str):
        return []
    m = _SLASHED_DATE.fullmatch(value)
    if m is None:
        return []
    a, b, year = int(m.group(1)), int(m.group(3)), int(m.group(4))
    readings = []
    for day, month in ((a, b), (b, a)):  # day first, as in Europe, then month first
        if 1 <= month <= 12 and 1 <= day <= monthrange(year, month)[1]:
            readings.append(f"{year:04d}-{month:02d}-{day:02d}")
    return readings if len(readings) == 2 and readings[0] != readings[1] else []


def _back_to_record(spec: dict, field: object, app_value: object) -> str | None:
    """The application's value in the record's form, or None when that would need a guess:
    text as it is, or a decimal field with its `decimal` op's separators undone."""
    item = _input(spec, field)
    if item is None or not isinstance(app_value, str) or not app_value.strip():
        return None
    ops = [op for op in item.get("transform") or [] if isinstance(op, dict)]
    rest = [op for op in ops if op.get("op") not in _AS_IS_OPS]
    if not rest:
        return app_value
    if len(rest) == 1 and rest[0].get("op") == "decimal":
        return _undo_decimal(rest[0], app_value.strip())
    return None


def _undo_decimal(step: dict, shown: str) -> str | None:
    decimal_sep = step.get("decimal_sep", ",")
    thousands_sep = step.get("thousands_sep", "")
    places = step.get("places", 2)
    if not isinstance(decimal_sep, str) or not isinstance(thousands_sep, str):
        return None
    if type(places) is not int or places < 0 or decimal_sep == thousands_sep:
        return None
    whole = r"\d+"
    if thousands_sep:
        whole = rf"(?:\d{{1,3}}(?:{re.escape(thousands_sep)}\d{{3}})+|\d+)"
    frac = rf"{re.escape(decimal_sep)}(\d{{{places}}})" if places else ""
    m = re.fullmatch(rf"(-?)({whole}){frac}", shown)
    if m is None:
        return None
    digits = m.group(2).replace(thousands_sep, "") if thousands_sep else m.group(2)
    if len(digits) > 1 and digits.startswith("0"):
        return None
    text = m.group(1) + digits
    return f"{text}.{m.group(3)}" if places else text


def _like(pattern: str, text: str) -> bool:
    """PowerShell `-like`: `*` any text, `?` one character, `[...]` a set, a backtick escapes
    the next character, case ignored. Line breaks count as LF on both sides."""
    pattern = pattern.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out = []
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if c == "`" and i + 1 < len(pattern):
            out.append(re.escape(pattern[i + 1]))
            i += 2
            continue
        if c == "*":
            out.append(".*")
        elif c == "?":
            out.append(".")
        elif c == "[":
            end = pattern.find("]", i + 1)
            if end > i + 1:
                out.append("[" + re.escape(pattern[i + 1:end]).replace(r"\-", "-") + "]")
                i = end + 1
                continue
            out.append(re.escape(c))
        else:
            out.append(re.escape(c))
        i += 1
    return re.fullmatch("".join(out), text, re.IGNORECASE | re.DOTALL) is not None
