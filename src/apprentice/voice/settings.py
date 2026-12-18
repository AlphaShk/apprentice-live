"""Per-skill voice settings for the voice gateway.

Language, which fields a caller hears, and which questions are never remembered
live here, so the contract (skill.json) stays free of call-only choices. A skill
with no entry keeps the defaults.
"""

from __future__ import annotations

import json
from pathlib import Path

DEFAULT_NEVER_ALWAYS = ["*Freigabe*", "*approval*", "*limit*"]


def load(path: Path) -> dict:
    """The whole settings file, keyed by skill name.

    A missing file means there is no configuration. A file that is not a JSON
    object is refused with one sentence that names the file.
    """
    file = Path(path)
    if not file.is_file():
        return {}
    try:
        text = file.read_text(encoding="utf-8-sig")
    except UnicodeError as exc:
        raise ValueError(f"{file} is not valid JSON.") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{file} is not valid JSON.") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{file} is not a JSON object.")
    return data


def for_skill(settings: dict, name: str, spec: dict) -> dict:
    """Language, summary fields and never-always patterns for one skill.

    Each key falls back on its own. A value of the wrong type, including a list
    that is not all strings, uses that key's default. This never raises: a caller
    with a bad document still gets a case.
    """
    entry = _entry(settings, name)
    language = entry.get("app_language")
    if not isinstance(language, str):
        language = "unknown"
    summary = _string_list(entry.get("summary_fields"))
    if summary is None:
        summary = _default_summary(spec)
    never = _string_list(entry.get("never_always"))
    if never is None:
        # A new list: a caller may append while building a case.
        never = list(DEFAULT_NEVER_ALWAYS)
    return {
        "app_language": language,
        "summary_fields": summary,
        "never_always": never,
    }


def _entry(settings: object, name: str) -> dict:
    if not isinstance(settings, dict):
        return {}
    entry = settings.get(name)
    if not isinstance(entry, dict):
        return {}
    return entry


def _string_list(value: object) -> list[str] | None:
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return list(value)
    return None


def _default_summary(spec: object) -> list[str]:
    # Spoken back to a person, so only a real name counts, and only the first
    # three the contract marks required.
    if not isinstance(spec, dict):
        return []
    inputs = spec.get("inputs")
    if not isinstance(inputs, list):
        return []
    names: list[str] = []
    for item in inputs:
        if len(names) == 3:
            break
        if not isinstance(item, dict):
            continue
        field_name = item.get("name")
        if not isinstance(field_name, str) or field_name == "":
            continue
        if item.get("required") is not True:
            continue
        names.append(field_name)
    return names
