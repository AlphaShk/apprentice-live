"""Value conversions used by bindings.

A chain is applied left to right. A value that does not fit raises Unclear.
Nothing here guesses or rounds.
"""

from __future__ import annotations

import math
import re
from datetime import date
from decimal import Decimal


class Unclear(Exception):
    """A value does not fit. The message is one sentence a person can read."""


def canon(value: object) -> str:
    """Comparable text of a scalar, so 20, 20.0 and "20" are the same key."""
    if value is None:
        return ""
    # bool is a subclass of int, so it has to be recognised before numbers.
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _canon_float(value)
    if isinstance(value, str):
        return value.strip()
    raise Unclear(f"a {type(value).__name__} cannot be written as text")


def _canon_float(value: float) -> str:
    # -0.0 compares equal to 0.0; the sign is not a different value.
    if value == 0.0:
        return "0"
    if math.isnan(value) or math.isinf(value):
        word = "nan" if math.isnan(value) else "infinity"
        raise Unclear(f"expected a plain number, got {word}")
    text = format(Decimal(str(value)), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in {"", "-", "-0"}:
        return "0"
    return text


def apply_chain(value: object, chain: list[dict]) -> str:
    """Apply each op to value. A non-string result is passed through canon."""
    current: object = value
    for step in chain:
        current = _apply_op(step, current)
    if isinstance(current, str):
        return current
    return canon(current)


def describe_chain(chain: list[dict]) -> str:
    """One line for the review page, the script header and tool descriptions."""
    parts: list[str] = []
    for step in chain:
        part = _describe_op(step)
        if part is not None:
            parts.append(part)
    if not parts:
        return "as is"
    return ", ".join(parts)


def _apply_op(step: dict, value: object) -> object:
    if not isinstance(step, dict):
        raise ValueError("a transform step must be a dict")
    name = step.get("op")
    if name == "text":
        # A string stays as given, spaces included. A non-string stays as it
        # is, so the chain's final canon is the only conversion.
        return value
    if name == "trim":
        return _as_text(value).strip()
    if name == "upper":
        return _as_text(value).upper()
    if name == "lower":
        return _as_text(value).lower()
    if name == "strip_spaces":
        return "".join(ch for ch in _as_text(value) if not ch.isspace())
    if name == "group":
        return _apply_group(value, step)
    if name == "date":
        return _apply_date(value, step)
    if name == "decimal":
        return _apply_decimal(step, value)
    if name == "bool":
        return _apply_bool(value)
    if name == "map":
        return _apply_map(value, step)
    raise ValueError(f"unknown transform op '{name}'")


def _as_text(value: object) -> str:
    if isinstance(value, str):
        return value
    return canon(value)


def _apply_group(value: object, step: dict) -> str:
    size = step.get("size", 4)
    if type(size) is not int or size < 1:
        raise ValueError(f"group size must be an integer of at least 1, not {size!r}")
    compact = "".join(ch for ch in _as_text(value) if not ch.isspace())
    parts = [compact[i:i + size] for i in range(0, len(compact), size)]
    return " ".join(parts)


# Labels are parsed directly: a separated field may omit a leading zero, and a
# two-digit year is the fixed window 2000-2099.
_DATE_FORMATS: dict[str, dict] = {
    "YYYY-MM-DD": {
        "time": False,
        "fields": ("Y", "M", "D"),
        "pattern": re.compile(r"(\d{1,4})-(\d{1,2})-(\d{1,2})"),
    },
    "YYYY-MM-DDTHH:MM:SS": {
        "time": True,
        "fields": ("Y", "M", "D", "H", "Min", "S"),
        "pattern": re.compile(
            r"(\d{1,4})-(\d{1,2})-(\d{1,2})T(\d{1,2}):(\d{1,2}):(\d{1,2})"
        ),
    },
    "DD.MM.YYYY": {
        "time": False,
        "fields": ("D", "M", "Y"),
        "pattern": re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{1,4})"),
    },
    "DD.MM.YY": {
        "time": False,
        "fields": ("D", "M", "Y2"),
        "pattern": re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{1,2})"),
    },
    "YYYYMMDD": {
        "time": False,
        "fields": ("Y", "M", "D"),
        "pattern": re.compile(r"(\d{4})(\d{2})(\d{2})"),
    },
    "DD/MM/YYYY": {
        "time": False,
        "fields": ("D", "M", "Y"),
        "pattern": re.compile(r"(\d{1,2})/(\d{1,2})/(\d{1,4})"),
    },
    "MM/DD/YYYY": {
        "time": False,
        "fields": ("M", "D", "Y"),
        "pattern": re.compile(r"(\d{1,2})/(\d{1,2})/(\d{1,4})"),
    },
    "DDMMYYYY": {
        "time": False,
        "fields": ("D", "M", "Y"),
        "pattern": re.compile(r"(\d{2})(\d{2})(\d{4})"),
    },
    "DDMMYY": {
        "time": False,
        "fields": ("D", "M", "Y2"),
        "pattern": re.compile(r"(\d{2})(\d{2})(\d{2})"),
    },
}

_DATE_NEEDS_BOTH = "a date conversion needs both an input format and an output format"


# docs/ARCHITECTURE.md and older contracts spell the same formats in strftime. They are exact
# synonyms of the labels above, not a looser parse.
_STRFTIME_LABELS = {
    "%Y-%m-%d": "YYYY-MM-DD",
    "%Y-%m-%dT%H:%M:%S": "YYYY-MM-DDTHH:MM:SS",
    "%d.%m.%Y": "DD.MM.YYYY",
    "%d.%m.%y": "DD.MM.YY",
    "%Y%m%d": "YYYYMMDD",
    "%d/%m/%Y": "DD/MM/YYYY",
    "%m/%d/%Y": "MM/DD/YYYY",
    "%d%m%Y": "DDMMYYYY",
    "%d%m%y": "DDMMYY",
}


def _date_side(step: dict, side: str) -> str | None:
    if side not in step:
        return None
    label = step[side]
    if not isinstance(label, str) or label.strip() == "":
        return None
    return _STRFTIME_LABELS.get(label, label)


def _parse_date(text: str, label: str) -> tuple[int, int, int, int, int, int]:
    spec = _DATE_FORMATS[label]
    match = spec["pattern"].fullmatch(text)
    if match is None:
        raise Unclear(f"date '{text}' is not in the taught format {label}")
    raw = dict(zip(spec["fields"], match.groups()))
    # YY labels always mean 2000-2099. The window does not depend on the value.
    if "Y2" in raw:
        year = 2000 + int(raw["Y2"])
    else:
        year = int(raw["Y"])
    month = int(raw["M"])
    day = int(raw["D"])
    try:
        date(year, month, day)
    except ValueError:
        raise Unclear(f"date '{text}' is not in the taught format {label}") from None
    hour = minute = second = 0
    if spec["time"]:
        hour = int(raw["H"])
        minute = int(raw["Min"])
        second = int(raw["S"])
        if hour > 23 or minute > 59 or second > 59:
            raise Unclear(f"date '{text}' is not in the taught format {label}")
    return year, month, day, hour, minute, second


def _render_date(
    label: str,
    year: int,
    month: int,
    day: int,
    hour: int,
    minute: int,
    second: int,
) -> str:
    yy = year % 100
    rendered = {
        "YYYY-MM-DD": f"{year:04d}-{month:02d}-{day:02d}",
        "YYYY-MM-DDTHH:MM:SS": (
            f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}"
        ),
        "DD.MM.YYYY": f"{day:02d}.{month:02d}.{year:04d}",
        "DD.MM.YY": f"{day:02d}.{month:02d}.{yy:02d}",
        "YYYYMMDD": f"{year:04d}{month:02d}{day:02d}",
        "DD/MM/YYYY": f"{day:02d}/{month:02d}/{year:04d}",
        "MM/DD/YYYY": f"{month:02d}/{day:02d}/{year:04d}",
        "DDMMYYYY": f"{day:02d}{month:02d}{year:04d}",
        "DDMMYY": f"{day:02d}{month:02d}{yy:02d}",
    }
    return rendered[label]


def _apply_date(value: object, step: dict) -> str:
    in_fmt = _date_side(step, "in")
    out_fmt = _date_side(step, "out")
    if in_fmt is None or out_fmt is None:
        raise Unclear(_DATE_NEEDS_BOTH)
    if in_fmt not in _DATE_FORMATS:
        raise ValueError(f"unknown date format '{in_fmt}'")
    if out_fmt not in _DATE_FORMATS:
        raise ValueError(f"unknown date format '{out_fmt}'")
    text = canon(value)
    year, month, day, hour, minute, second = _parse_date(text, in_fmt)
    # A time is written only when the input format carried one.
    if _DATE_FORMATS[out_fmt]["time"] and not _DATE_FORMATS[in_fmt]["time"]:
        raise Unclear(
            f"a date conversion cannot add a time; {in_fmt} has none and {out_fmt} asks for one"
        )
    return _render_date(out_fmt, year, month, day, hour, minute, second)


_PLAIN_NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)")


def _decimal_params(step: dict) -> tuple[str, str, int]:
    decimal_sep = step.get("decimal_sep", ",")
    thousands_sep = step.get("thousands_sep", "")
    places = step.get("places", 2)
    if not isinstance(decimal_sep, str):
        raise ValueError("decimal_sep must be a string")
    if not isinstance(thousands_sep, str):
        raise ValueError("thousands_sep must be a string")
    if type(places) is not int or places < 0:
        raise ValueError("places must be a non-negative integer")
    return decimal_sep, thousands_sep, places


def _parse_plain(text: str) -> tuple[bool, str, str] | None:
    if _PLAIN_NUMBER.fullmatch(text) is None:
        return None
    negative = text.startswith("-")
    body = text[1:] if text[:1] in "+-" else text
    if "." in body:
        whole, frac = body.split(".", 1)
    else:
        whole, frac = body, ""
    whole = whole.lstrip("0") or "0"
    # Trailing zeros are not extra precision, so "2750.000" still has none.
    significant = frac.rstrip("0")
    zero = whole == "0" and significant == ""
    return (negative and not zero), whole, significant


def _group_from_right(digits: str, sep: str) -> str:
    if sep == "":
        return digits
    chunks: list[str] = []
    rest = digits
    while rest:
        chunks.append(rest[-3:])
        rest = rest[:-3]
    return sep.join(reversed(chunks))


def _format_number(
    negative: bool,
    whole: str,
    significant: str,
    decimal_sep: str,
    thousands_sep: str,
    places: int,
) -> str:
    grouped = _group_from_right(whole, thousands_sep)
    sign = "-" if negative else ""
    if places == 0:
        return sign + grouped
    frac = significant.ljust(places, "0")
    return f"{sign}{grouped}{decimal_sep}{frac}"


def _quoted(text: str, quoted: bool) -> str:
    if quoted:
        return f"'{text}'"
    return text


def _apply_decimal(step: dict, value: object) -> str:
    decimal_sep, thousands_sep, places = _decimal_params(step)
    # bool is a subclass of int. Refuse it before the number path.
    if isinstance(value, bool):
        raise Unclear(f"expected a number, got {value}")
    quoted = False
    if isinstance(value, str):
        text = value.strip()
        quoted = True
    elif isinstance(value, int):
        text = str(value)
    elif isinstance(value, float):
        text = str(value)
        lower = text.lower()
        # The shortest form of 0.1+0.2 is not a 2-place decimal, and 1e21 is
        # not a plain number. Both are refused rather than rewritten.
        if "e" in lower or lower in {"nan", "inf", "-inf", "+inf"}:
            raise Unclear(f"amount {text} is not a plain number like 1234.50")
    elif value is None:
        raise Unclear("expected a number, got None")
    else:
        raise Unclear(f"expected a number, got a {type(value).__name__}")
    parsed = _parse_plain(text)
    shown = _quoted(text, quoted)
    if parsed is None:
        raise Unclear(f"amount {shown} is not a plain number like 1234.50")
    negative, whole, significant = parsed
    if len(significant) > places:
        raise Unclear(f"amount {shown} has more than {places} decimal places")
    return _format_number(
        negative, whole, significant, decimal_sep, thousands_sep, places
    )


_YES = {"true", "1", "yes", "y", "ja", "j", "on"}
_NO = {"false", "0", "no", "n", "nein", "off", ""}


def _apply_bool(value: object) -> str:
    text = canon(value).lower()
    if text in _YES:
        return "on"
    if text in _NO:
        return "off"
    if isinstance(value, str):
        shown = f"'{value}'"
    else:
        shown = canon(value)
    raise Unclear(f"{shown} is not a yes/no value")


def _lookup_shown(value: object) -> str:
    if isinstance(value, str):
        return f"'{value}'"
    if value is None:
        return "None"
    return canon(value)


def _known_codes(table: dict) -> str:
    codes = sorted(canon(key) for key in table)
    if not codes:
        return "none"
    return ", ".join(codes)


def _apply_map(value: object, step: dict) -> object:
    table = step.get("map")
    if not isinstance(table, dict):
        raise ValueError("map transform needs a map table")
    wanted = canon(value)
    exact = [screen for key, screen in table.items() if canon(key) == wanted]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        # Same canon and the same screen text is one answer. Differing texts
        # would be a guess.
        if all(screen == exact[0] for screen in exact):
            return exact[0]
        raise Unclear(f"{_lookup_shown(value)} has more than one equivalent on the screen")
    folded = wanted.casefold()
    hits = [screen for key, screen in table.items() if canon(key).casefold() == folded]
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        raise Unclear(
            f"{_lookup_shown(value)} matches more than one code that differs only by case"
        )
    raise Unclear(
        f"{_lookup_shown(value)} has no known equivalent on the screen "
        f"(known: {_known_codes(table)})"
    )


def _side_text(step: dict, side: str) -> str:
    label = step.get(side)
    if isinstance(label, str) and label.strip() != "":
        return label
    return "?"


def _describe_op(step: dict) -> str | None:
    if not isinstance(step, dict):
        raise ValueError("a transform step must be a dict")
    name = step.get("op")
    if name == "text":
        return None
    if name == "date":
        return f"date {_side_text(step, 'in')} -> {_side_text(step, 'out')}"
    if name == "bool":
        return "yes/no -> check box"
    if name == "map":
        table = step.get("map")
        count = len(table) if isinstance(table, dict) else 0
        if count == 1:
            return "lookup (1 value)"
        return f"lookup ({count} values)"
    if name == "group":
        size = step.get("size", 4)
        return f"groups of {size}"
    if name == "decimal":
        # 1234.5 has a decimal place, so a places-0 sample has to be the integer.
        sample: object = 1234 if step.get("places", 2) == 0 else 1234.5
        styled = _apply_decimal(step, sample)
        return f"number -> {styled} style"
    if isinstance(name, str):
        return name.replace("_", " ")
    return str(name).replace("_", " ")
