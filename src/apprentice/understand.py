"""Demonstration trace -> contract (skill.json): fields, proven bindings, steps, success.

Everything here is deterministic. A binding is kept only if its transform chain reproduces
what the person typed (candidate_chains); the two kinds reached without proof are named in
`source` and get a note for a person. The runtime side (prepare, json_schema) lives here
too, because it reads the same contract. docs/knowledge/ANALYSIS.md sections 1-8.
"""

from __future__ import annotations

import datetime as dt
import difflib
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from . import transforms

OFFLINE = "offline matcher"

VALUE_KINDS = ("type", "select", "check")
TYPE_CONTROLS = ("Edit", "Document", "Spinner")
CHECK_CONTROLS = ("CheckBox", "RadioButton")
OWN_NAME_CONTROLS = ("Button", "CheckBox", "RadioButton", "MenuItem")
INPUT_CONTROLS = TYPE_CONTROLS + ("ComboBox",) + CHECK_CONTROLS
TRANSIENT_CLASSES = ("ComboLBox", "#32768")

FILLED_BY_APP = " (filled in by the app)"


# --- controls and labels (section 2) ----------------------------------------------------

def clean_label(text: object) -> str:
    """'&LiefNr:' -> 'LiefNr', 'Neu   F2' -> 'Neu F2', 'Speichern\\tCtrl+S' -> 'Speichern'."""
    if not isinstance(text, str):
        return ""
    text = text.replace("&", "").split("\t", 1)[0]
    text = " ".join(text.split())
    return text[:-1].rstrip() if text.endswith(":") else text


def _window_of(window: dict) -> dict:
    return {
        "key": window.get("key"),
        "title": window.get("title"),
        "class_name": window.get("class_name"),
        "main": bool(window.get("main")),
    }


def all_controls(trace: dict) -> dict[str, dict]:
    """Every control of the initial snapshot, keyed, each with the window it sits in."""
    out: dict[str, dict] = {}
    for window in (trace.get("initial") or {}).get("windows") or []:
        info = _window_of(window)
        for control in window.get("controls") or []:
            key = control.get("key")
            if not key:
                continue
            item = dict(control)
            item["window"] = info
            out[key] = item
    return out


def _rect(control: dict) -> tuple[float, float, float, float] | None:
    rect = control.get("rect")
    if not isinstance(rect, (list, tuple)) or len(rect) != 4:
        return None
    try:
        x, y, w, h = (float(v) for v in rect)
    except (TypeError, ValueError):
        return None
    return x, y, w, h


def _same_window(a: dict, b: dict) -> bool:
    return (a.get("window") or {}).get("key") == (b.get("window") or {}).get("key")


def label_for(control: dict, controls: dict[str, dict]) -> str:
    """The caption a person reads next to a control."""
    ctype = control.get("control_type")
    name = clean_label(control.get("name"))
    if ctype in OWN_NAME_CONTROLS:
        return name
    value = control.get("value")
    if name and not (isinstance(value, str) and clean_label(value) == name):
        return name
    me = _rect(control)
    if me is None:
        return name
    x, y, w, h = me
    best: tuple[float, str] | None = None
    for other in controls.values():
        if other is control or other.get("control_type") != "Text" or not _same_window(other, control):
            continue
        caption = clean_label(other.get("name") or other.get("value"))
        box = _rect(other)
        if not caption or box is None:
            continue
        ox, oy, ow, oh = box
        distance: float | None = None
        same_row = abs((oy + oh / 2) - (y + h / 2)) <= 0.75 * max(oh, h)
        if same_row and ox + ow <= x + 2:
            if not _input_between(control, other, controls):
                distance = x - (ox + ow)
        elif oy + oh <= y + 2 and ox < x + w and x < ox + ow and y - (oy + oh) < 40:
            distance = 200 + (y - (oy + oh))
        if distance is not None and (best is None or distance < best[0]):
            best = (distance, caption)
    return best[1] if best else name


def _input_between(control: dict, caption: dict, controls: dict[str, dict]) -> bool:
    """True if another input sits on the row between the caption and this control."""
    x, y, w, h = _rect(control)  # type: ignore[misc]
    cx, cy, cw, ch = _rect(caption)  # type: ignore[misc]
    for other in controls.values():
        if other is control or other.get("control_type") not in INPUT_CONTROLS:
            continue
        if not _same_window(other, control):
            continue
        box = _rect(other)
        if box is None:
            continue
        ox, oy, ow, oh = box
        if abs((oy + oh / 2) - (y + h / 2)) > 0.75 * max(oh, h):
            continue
        if ox >= cx + cw - 2 and ox + ow <= x + 2:
            return True
    return False


_TYPE_INDEX = re.compile(r"/([A-Za-z]+)\[(\d+)\]$")
_HASH_INDEX = re.compile(r"#(\d+)$")


def target_of(selector: dict) -> dict:
    """What a replay needs to find the control again."""
    key = str(selector.get("key") or "")
    automation_id = selector.get("automation_id") or ""
    name = selector.get("name") or ""
    index = 1
    found = _HASH_INDEX.search(key)
    if found:
        index = int(found.group(1))
    if not automation_id:
        typed = _TYPE_INDEX.search(key)
        if typed:
            name = ""
            index = int(typed.group(2))
    return {
        "key": key,
        "automation_id": automation_id,
        "name": name,
        "control_type": selector.get("control_type") or "",
        "index": index,
    }


def _is_main(selector: dict | None) -> bool:
    window = (selector or {}).get("window")
    return not window or bool(window.get("main"))


def _is_transient(selector: dict | None) -> bool:
    window = (selector or {}).get("window") or {}
    return bool(window.get("transient")) or window.get("class_name") in TRANSIENT_CLASSES


# --- derive_steps (section 3) -----------------------------------------------------------

def _resolve(target: dict | None, controls: dict[str, dict]) -> dict:
    """The snapshot's control for an event target (it has rect and options), else the target."""
    if not target:
        return {}
    known = controls.get(target.get("key") or "")
    if known is None:
        return dict(target)
    merged = dict(known)
    for k, v in target.items():
        merged.setdefault(k, v)
    return merged


def _in_button(target: dict) -> bool:
    if target.get("control_type") == "Button":
        return True
    for parent in target.get("parents") or []:
        kind = parent.get("control_type") if isinstance(parent, dict) else parent
        if kind == "Button":
            return True
    return False


def _button_of(target: dict) -> dict:
    """The button itself when a picture or caption inside it was clicked."""
    if target.get("control_type") == "Button":
        return target
    for parent in target.get("parents") or []:
        if isinstance(parent, dict) and parent.get("control_type") == "Button":
            item = dict(parent)
            item.setdefault("window", target.get("window"))
            return item
    return target


def _key_label(key: str, mods: list) -> str:
    return "+".join([str(m).upper() for m in mods] + [str(key)])


def _menu_name(name: object) -> str:
    raw = name if isinstance(name, str) else ""
    cleaned = clean_label(raw)
    return cleaned + "*" if "\t" in raw else cleaned


def derive_steps(trace: dict, controls: dict[str, dict]) -> tuple[list[dict], list[dict], int]:
    """Event stream -> (steps, app_changes, last_user_event).

    Every step carries `event`, the index of the event it came from, for ordering.
    """
    steps: list[dict] = []
    app_changes: list[dict] = []
    last_user = -1
    dialogs: dict[str, dict] = {}
    open_stack: list[str] = []
    by_control: dict[str, dict] = {}
    page = ""  # the tab page last clicked; controls are told apart per page
    menu: list[tuple[int, str]] = []

    def flush_menu() -> None:
        if menu:
            path = [name for _, name in menu]
            steps.append({
                "do": "menu", "path": path,
                "label": " > ".join(p.rstrip("*") for p in path), "event": menu[0][0],
            })
            menu.clear()

    def add(step: dict) -> None:
        flush_menu()
        steps.append(step)

    def dialog_step(index: int, window_key: str | None) -> dict:
        known = dialogs.get(window_key or "") or {}
        return {"do": "dialog", "title": known.get("title") or "", "text": known.get("text") or "", "event": index}

    for index, event in enumerate(trace.get("events") or []):
        kind = event.get("type")
        raw_target = event.get("target") or None
        target = _resolve(raw_target, controls) if raw_target else {}

        if kind == "window_opened":
            window = event.get("window") or {}
            key = window.get("key") or ""
            dialogs[key] = window
            open_stack.append(key)
            continue
        if kind == "window_closed":
            key = (event.get("window") or {}).get("key") or ""
            if key in open_stack:
                open_stack.remove(key)
            continue

        if kind == "change":
            if event.get("by") != "user":
                app_changes.append({"event": index, "target": target, "old": event.get("old"),
                                    "new": event.get("new")})
                continue
            last_user = index
            ctype = target.get("control_type")
            if not _is_main(target):
                continue
            if ctype in TYPE_CONTROLS:
                do = "type"
            elif ctype == "ComboBox":
                do = "select"
            elif ctype in CHECK_CONTROLS:
                do = "check"
            else:
                continue
            key = (target.get("key") or "") + "@" + page
            value = event.get("new")
            value = "" if value is None else str(value)
            if key in by_control:
                # A typo corrected later counts once, at the first position.
                by_control[key]["value"] = value
                continue
            step = {"do": do, "target": target_of(target), "value": value,
                    "label": label_for(target, controls), "event": index}
            by_control[key] = step
            add(step)
            continue

        if kind == "click":
            last_user = index
            if not target:
                continue
            if target.get("control_type") == "MenuItem":
                menu.append((index, _menu_name(target.get("name"))))
                continue
            if _is_transient(target):
                continue
            if target.get("control_type") == "TabItem":
                # The fields of a tab page exist on screen only while it is the selected one.
                if _is_main(target):
                    flush_menu()
                    tab = {"do": "tab", "target": target_of(target),
                           "label": clean_label(target.get("name")), "event": index}
                    if not (steps and steps[-1]["do"] == "tab" and steps[-1]["target"] == tab["target"]):
                        steps.append(tab)
                    # Keys count controls of a type among those on screen, so 'ComboBox[1]' on
                    # this page is another control than 'ComboBox[1]' on the page before.
                    page = tab["label"]
                continue
            if _in_button(target):
                button = _button_of(target)
                if _is_main(button):
                    add({"do": "press", "target": target_of(button),
                         "label": label_for(button, controls), "event": index})
                else:
                    step = dialog_step(index, (button.get("window") or {}).get("key"))
                    step["press"] = {"automation_id": button.get("automation_id") or "",
                                     "name": button.get("name") or ""}
                    step["label"] = clean_label(button.get("name")) or str(button.get("automation_id") or "")
                    add(step)
            continue

        if kind == "key":
            last_user = index
            key = str(event.get("key") or "")
            mods = list(event.get("mods") or [])
            if key == "TAB" and not mods:
                continue
            if "CTRL" in mods and (key in ("PGDN", "PGUP") or key == "TAB"):
                # These turn to another tab page: the same keys mean other controls there.
                page += "<" if key == "PGUP" or "SHIFT" in mods else ">"
            in_dialog = (target and not _is_main(target)) or (not target and open_stack)
            if in_dialog:
                window_key = (target.get("window") or {}).get("key") if target else open_stack[-1]
                step = dialog_step(index, window_key)
                if key in ("ENTER", "SPACE") and target and _in_button(target):
                    button = _button_of(target)
                    step["press"] = {"automation_id": button.get("automation_id") or "",
                                     "name": button.get("name") or ""}
                    step["label"] = clean_label(button.get("name")) or str(button.get("automation_id") or "")
                else:
                    step["key"] = key
                    step["label"] = _key_label(key, mods)
                add(step)
                continue
            if key == "SPACE" and target.get("control_type") in CHECK_CONTROLS:
                continue
            if key in ("ENTER", "SPACE") and not mods and target and _in_button(target):
                button = _button_of(target)
                add({"do": "press", "target": target_of(button),
                     "label": label_for(button, controls), "event": index})
                continue
            add({"do": "key", "key": key, "mods": mods, "label": _key_label(key, mods), "event": index})
            continue

    flush_menu()
    return steps, app_changes, last_user


# --- candidate chains (section 5) -------------------------------------------------------

_BOOL_WORDS = {"true", "false", "yes", "no", "0", "1", "ja", "nein"}
_NUMERIC_TEXT = re.compile(r"-?\d+(\.\d+)?")
DATE_LABELS = ("YYYY-MM-DD", "YYYY-MM-DDTHH:MM:SS", "DD.MM.YYYY", "DD.MM.YY", "YYYYMMDD",
               "DD/MM/YYYY", "MM/DD/YYYY", "DDMMYYYY", "DDMMYY")
DECIMAL_STYLES = ((",", "."), (",", ""), (".", ","), (".", ""), (",", " "), (",", " "),
                  (",", " "), (".", " "), (".", " "), (".", "'"))


def _looks_boolean(value: object) -> bool:
    if isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return value in (0, 1)
    return isinstance(value, str) and value.strip().lower() in _BOOL_WORDS


def _is_numeric(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    return isinstance(value, str) and _NUMERIC_TEXT.fullmatch(value.strip()) is not None


def _chains_to_try(value: object, do: str) -> list[tuple[list[dict], int]]:
    if do == "check":
        return [([{"op": "bool"}], 90)] if _looks_boolean(value) else []
    tries: list[tuple[list[dict], int]] = [([{"op": "text"}], 100)]
    if isinstance(value, str):
        tries += [
            ([{"op": "trim"}], 94),
            ([{"op": "upper"}], 92),
            ([{"op": "lower"}], 92),
            ([{"op": "strip_spaces"}], 90),
            ([{"op": "strip_spaces"}, {"op": "upper"}], 90),
            ([{"op": "group", "size": 4}], 88),
        ]
        for date_in in DATE_LABELS:
            for date_out in DATE_LABELS:
                if date_in != date_out:
                    score = 88 if date_in == "YYYY-MM-DD" else 84
                    tries.append(([{"op": "date", "in": date_in, "out": date_out}], score))
    if _is_numeric(value):
        for decimal_sep, thousands_sep in DECIMAL_STYLES:
            for places in (2, 0, 3):
                score = 86 - (2 if thousands_sep else 0) - (3 if places != 2 else 0)
                op = {"op": "decimal", "decimal_sep": decimal_sep, "thousands_sep": thousands_sep,
                      "places": places}
                tries.append(([op], score))
    return tries


def candidate_chains(value: object, shown: str, do: str) -> list[tuple[list[dict], int]]:
    """Every chain that turns the example value into exactly what was shown, with its score.

    In the order tried: ties go to the earlier one. A chain that fails is skipped.
    """
    found: list[tuple[list[dict], int]] = []
    for chain, score in _chains_to_try(value, do):
        try:
            out = transforms.apply_chain(value, chain)
        except (transforms.Unclear, ValueError, TypeError, ArithmeticError):
            continue
        if out == shown:
            found.append((chain, score))
    return found


def _alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def similarity(a: str, b: str) -> float:
    left, right = _alnum(a or ""), _alnum(b or "")
    if not left or not right:
        return 0.0
    return difflib.SequenceMatcher(None, left, right).ratio()


_NUMBER_TOKEN = re.compile(r"\d+(?:[.,]\d+)?")


def _number_tokens(value: object) -> set[Decimal]:
    out: set[Decimal] = set()
    try:
        text = transforms.canon(value)
    except transforms.Unclear:
        return out
    for token in _NUMBER_TOKEN.findall(text):
        try:
            out.add(Decimal(token.replace(",", ".")).normalize())
        except InvalidOperation:
            continue
    return out


def _shares_number(value: object, option: str) -> bool:
    mine = _number_tokens(value)
    mine |= {(n * 100).normalize() for n in mine}
    return bool(mine & _number_tokens(option))


def _is_scalar(value: object) -> bool:
    return value is not None and not isinstance(value, (dict, list))


# --- bind_inputs and complete_map (section 5) -------------------------------------------

def bind_inputs(steps: list[dict], example: dict, controls: dict[str, dict]) -> dict[int, dict]:
    """Proven example field per value step: {step position: {field, chain, score, source}}."""
    proposals: list[tuple[float, int, int, str, list[dict], str]] = []
    order = 0
    fields = [(name, value) for name, value in example.items() if _is_scalar(value)]
    for position, step in enumerate(steps):
        if step["do"] not in VALUE_KINDS:
            continue
        shown = step.get("value") or ""
        options = _options_of(step, controls)
        for name, value in fields:
            closeness = similarity(name, step.get("label") or "")
            for chain, score in candidate_chains(value, shown, step["do"]):
                proposals.append((score + 8 * closeness, order, position, name, chain, "demonstrated"))
                order += 1
            if step["do"] == "select" and options and shown in options:
                try:
                    code = transforms.canon(value)
                except transforms.Unclear:
                    continue
                if code == shown:
                    continue
                evidence = (30 if _shares_number(value, shown) else 0) + 20 * closeness
                if evidence >= 12:
                    chain = [{"op": "map", "map": {code: shown}}]
                    proposals.append((40 + evidence, order, position, name, chain, "demonstrated"))
                    order += 1
    proposals.sort(key=lambda p: (-p[0], p[1]))
    bound: dict[int, dict] = {}
    used: set[str] = set()
    for score, _, position, name, chain, source in proposals:
        if position in bound or name in used:
            continue
        bound[position] = {"field": name, "chain": chain, "score": score, "source": source}
        used.add(name)

    free_selects = [p for p, s in enumerate(steps) if s["do"] == "select" and p not in bound]
    free_fields = [n for n, v in fields if n not in used and not isinstance(v, bool)]
    if len(free_selects) == 1 and len(free_fields) == 1:
        position, name = free_selects[0], free_fields[0]
        try:
            code = transforms.canon(example[name])
        except transforms.Unclear:
            code = None
        if code is not None:
            bound[position] = {"field": name, "chain": [{"op": "map", "map": {code: steps[position]["value"]}}],
                               "score": 35, "source": "by elimination"}
    return bound


def _first_number(text: str) -> Decimal | None:
    found = _NUMBER_TOKEN.search(text)
    if not found:
        return None
    try:
        return Decimal(found.group(0).replace(",", "."))
    except InvalidOperation:
        return None


def _code_text(number: Decimal) -> str:
    text = format(number.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def complete_map(chain: list[dict], options: list[str] | None) -> list[dict]:
    """Widen a one-pair lookup to every option when the code is the number in the label."""
    if len(chain) != 1 or chain[0].get("op") != "map" or not options:
        return chain
    table = chain[0].get("map") or {}
    if len(table) != 1:
        return chain
    (code, shown), = table.items()
    try:
        number = Decimal(str(code))
    except InvalidOperation:
        return chain
    firsts = [_first_number(option) for option in options]
    if any(n is None for n in firsts) or len(set(firsts)) != len(firsts):
        return chain
    first = _first_number(shown)
    if first is None:
        return chain
    if number == first:
        scale = Decimal(1)
    elif number == first / 100:
        scale = Decimal(100)
    else:
        return chain
    widened: dict[str, str] = {}
    inferred: list[str] = []
    for option, value in zip(options, firsts):
        key = _code_text(value / scale)  # type: ignore[operator]
        if option == shown:
            key = str(code)
        else:
            inferred.append(key)
        widened[key] = option
    return [{"op": "map", "map": widened, "inferred": inferred}]


def _options_of(step: dict, controls: dict[str, dict]) -> list[str] | None:
    control = controls.get((step.get("target") or {}).get("key") or "") or {}
    options = control.get("options")
    return list(options) if isinstance(options, list) else None


def _type_of(chain: list[dict], value: object) -> str:
    ops = {op.get("op") for op in chain}
    if "bool" in ops or isinstance(value, bool):
        return "boolean"
    if "date" in ops:
        return "date"
    if "decimal" in ops or _is_numeric(value) and not isinstance(value, str):
        return "number"
    if "map" in ops:
        return "enum"
    return "string"


_DMY = re.compile(r"\d{1,2}\.\d{1,2}\.\d{4}")
_COMMA_NUMBER = re.compile(r"-?\d{1,3}(?:\.\d{3})+,\d+|-?\d+,\d+")


def shape_of(shown: str, do: str) -> tuple[str, list[dict]]:
    """Type and chain guessed from what was typed, for a task taught without an example."""
    if do == "check":
        return "boolean", [{"op": "bool"}]
    if do == "select":
        return "enum", [{"op": "text"}]
    if _DMY.fullmatch(shown):
        return "date", [{"op": "date", "in": "YYYY-MM-DD", "out": "DD.MM.YYYY"}]
    if _COMMA_NUMBER.fullmatch(shown):
        places = len(shown.rsplit(",", 1)[1])
        thousands = "." if "." in shown else ""
        return "number", [{"op": "decimal", "decimal_sep": ",", "thousands_sep": thousands, "places": places}]
    return "string", [{"op": "text"}]


def _slug(label: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
    return slug or "field"


# --- cross-checks (section 6) and success (section 7) -----------------------------------

def _leave_key(trace: dict, change_index: int) -> tuple[int, str, list] | None:
    """The key (or click, replayed as TAB) that made the app compute, if nothing came between."""
    events = trace.get("events") or []
    for index in range(change_index - 1, -1, -1):
        event = events[index]
        kind = event.get("type")
        if kind == "change":
            if event.get("by") == "user":
                return None
            continue
        if kind == "key":
            target = event.get("target")
            if event.get("key") in ("TAB", "ENTER") and not event.get("mods") and _is_main(target):
                return index, str(event["key"]), []
            return None
        if kind == "click":
            return index, "TAB", []
    return None


_NUMBER_RUN = re.compile(r"\d[\d\-./]*\d|\d")


def _escape(text: str) -> str:
    return re.escape(text).replace("\\ ", " ")


def success_regex(text: str) -> str:
    parts: list[str] = []
    position = 0
    first = True
    for found in _NUMBER_RUN.finditer(text):
        parts.append(_escape(text[position:found.start()]))
        parts.append(r"([\d\-./]+)" if first else r"[\d\-./]+")
        first = False
        position = found.end()
    parts.append(_escape(text[position:]))
    return "^" + "".join(parts) + "$"


def find_success(app_changes: list[dict], last_user_event: int) -> dict | None:
    after = [c for c in app_changes
             if c["event"] > last_user_event and _is_main(c["target"]) and str(c.get("new") or "").strip()]
    for kind in ("StatusBar", "Text"):
        found = [c for c in after if c["target"].get("control_type") == kind]
        if found:
            last = found[-1]
            text = str(last["new"])
            return {"target": target_of(last["target"]), "example": text, "regex": success_regex(text)}
    return None


# --- analyze (section 1) ----------------------------------------------------------------

def _input(name: str, step_or_control: dict, label: str, chain: list[dict], example: object,
           options: list[str] | None, source: str, role: str = "input", required: bool = True,
           kind: str | None = None) -> dict:
    return {
        "name": name,
        "label": label,
        "description": "",
        "type": kind or _type_of(chain, example),
        "required": required,
        "example": example,
        "role": role,
        "control": step_or_control,
        "transform": chain,
        "options": options,
        "source": source,
    }


def analyze(trace: dict, example: dict | None, name: str, title: str | None = None) -> dict:
    """The whole deterministic part: trace (+ example record) -> contract dict."""
    controls = all_controls(trace)
    steps, app_changes, last_user = derive_steps(trace, controls)
    notes: list[str] = []
    inputs_by_step: dict[int, dict] = {}
    used: set[str] = set()
    record = example if isinstance(example, dict) else None

    if record is not None:
        bound = bind_inputs(steps, record, controls)
        for position, found in sorted(bound.items()):
            step = steps[position]
            options = _options_of(step, controls)
            chain = complete_map(found["chain"], options) if step["do"] == "select" else found["chain"]
            field = found["field"]
            step["input"] = field
            used.add(field)
            inputs_by_step[id(step)] = _input(
                field, step["target"], step.get("label") or "", chain, record[field], options,
                found["source"], required=step["do"] != "check" or found["source"] != "by elimination")
            if found["source"] == "by elimination":
                notes.append(
                    f"'{field}' was matched to the drop-down '{step.get('label')}' because it was the "
                    f"only one left: please confirm that '{transforms.canon(record[field])}' means "
                    f"'{step['value']}'.")
        for position, step in enumerate(steps):
            if step["do"] in VALUE_KINDS and id(step) not in inputs_by_step:
                step["const"] = True
                notes.append(f"'{step.get('label')}' is always set to '{step['value']}': no field of the "
                             "example record gives that value, so it is kept as a fixed value.")
        _untouched_check_box(steps, record, controls, used, inputs_by_step, notes, last_user)
    else:
        names: set[str] = set()
        for position, step in enumerate(steps):
            if step["do"] not in VALUE_KINDS:
                continue
            kind, chain = shape_of(step.get("value") or "", step["do"])
            base = _slug(step.get("label") or "")
            field, n = base, 1
            while field in names:
                n += 1
                field = f"{base}_{n}"
            names.add(field)
            step["input"] = field
            inputs_by_step[id(step)] = _input(
                field, step["target"], step.get("label") or "", chain, None, _options_of(step, controls),
                "inferred from the screen", required=step["do"] != "check", kind=kind)
        if names:
            notes.append("This task was taught without an example record, so every field was named and "
                         "typed from the screen alone: please check the names and types.")

    checks = _cross_checks(trace, steps, app_changes, last_user, record, used, controls)
    labels = {i["label"] for i in inputs_by_step.values()}

    ordered_inputs: list[dict] = []
    for step in steps:
        if id(step) in inputs_by_step:
            ordered_inputs.append(inputs_by_step[id(step)])
        elif id(step) in checks:
            item = checks[id(step)]
            if item["label"] in labels:
                item["label"] += FILLED_BY_APP
                step["label"] = item["label"]
            ordered_inputs.append(item)

    ignored: list[str] = []
    if record is not None:
        ignored = [field for field in record if field not in used]
        if ignored:
            notes.append("Not used on this screen, accepted and ignored: " + ", ".join(ignored) + ".")

    success = find_success(app_changes, last_user)
    if success is None:
        notes.append("No confirmation from the application was seen after the last action, so a run "
                      "counts as done when no dialog objects.")
    if not any(s["do"] in ("press", "key", "menu", "dialog") for s in steps):
        notes.append("No button, command key or menu was used, so the task may be incomplete.")

    for step in steps:
        step.pop("event", None)
    app = trace.get("app") or {}
    spec = {
        "name": name,
        "title": title or name.replace("_", " ").capitalize(),
        "description": "",
        "version": 1,
        "created": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "app": {"process": app.get("process") or "", "exe": app.get("exe") or "",
                "window_title": app.get("window_title") or ""},
        "inputs": ordered_inputs,
        "ignored_inputs": ignored,
        "steps": steps,
        "success": success,
        "answers": [],
        "notes": notes,
        "understanding": {"engine": OFFLINE, "summary": _summary(ordered_inputs, steps, success)},
        "rules": [],
    }
    return spec


def _summary(inputs: list[dict], steps: list[dict], success: dict | None) -> list[str]:
    typed = [i for i in inputs if i["role"] == "input"]
    checked = [i for i in inputs if i["role"] == "check"]
    lines = [f"{len(inputs)} fields bound: {len(typed)} typed, {len(checked)} compared with what the app fills in."]
    actions = [s.get("label") for s in steps if s["do"] in ("press", "key", "menu", "dialog") and not s.get("why")]
    if actions:
        lines.append("Actions: " + ", ".join(str(a) for a in actions) + ".")
    if success:
        lines.append(f"Done when the app shows '{success['example']}'.")
    return lines


def _untouched_check_box(steps: list[dict], record: dict, controls: dict[str, dict], used: set[str],
                         inputs_by_step: dict[int, dict], notes: list[str], last_user: int) -> None:
    booleans = [f for f, v in record.items() if isinstance(v, bool) and f not in used]
    if len(booleans) != 1:
        return
    field = booleans[0]
    wanted = "on" if record[field] else "off"
    touched = {(s.get("target") or {}).get("key") for s in steps if s["do"] == "check"}
    untouched = [c for c in controls.values()
                 if c.get("control_type") == "CheckBox" and _is_main(c) and c.get("key") not in touched]
    fitting = [c for c in untouched if str(c.get("value") or "").lower() == wanted]
    if len(fitting) != 1:
        return
    box = fitting[0]
    label = label_for(box, controls)
    if len(untouched) != 1 and similarity(field, label) <= 0.3:
        return
    last_value = max((p for p, s in enumerate(steps) if s["do"] in VALUE_KINDS), default=len(steps) - 1)
    step = {"do": "check", "target": target_of(box), "input": field, "value": wanted, "label": label,
            "event": steps[last_value]["event"] if steps else 0}
    steps.insert(last_value + 1, step)
    inputs_by_step[id(step)] = _input(field, step["target"], label, [{"op": "bool"}], record[field],
                                            None, "by elimination", required=False)
    used.add(field)
    notes.append(f"The check box '{label}' was never touched; it was matched to '{field}' because its state "
                 f"('{wanted}') fits the example: please confirm.")


def _cross_checks(trace: dict, steps: list[dict], app_changes: list[dict], last_user: int,
                  record: dict | None, used: set[str], controls: dict[str, dict]) -> dict[int, dict]:
    """Insert expect steps for app-filled fields that match an unused example field."""
    out: dict[int, dict] = {}
    if record is None:
        return out
    latest: dict[str, dict] = {}
    for change in app_changes:
        target = change["target"]
        if change["event"] >= last_user or not _is_main(target):
            continue
        if target.get("control_type") not in ("Edit", "ComboBox"):
            continue
        if not str(change.get("new") or "").strip():
            continue
        latest[target.get("key") or ""] = change
    for change in sorted(latest.values(), key=lambda c: c["event"]):
        target = change["target"]
        shown = str(change["new"])
        do = "select" if target.get("control_type") == "ComboBox" else "type"
        best: tuple[int, str, list[dict]] | None = None
        for field, value in record.items():
            if field in used or not _is_scalar(value):
                continue
            chains = candidate_chains(value, shown, do)
            if chains and (best is None or chains[0][1] > best[0]):
                best = (chains[0][1], field, chains[0][0])
        if best is None:
            continue
        _, field, chain = best
        used.add(field)
        label = label_for(target, controls)
        expect = {"do": "expect", "target": target_of(target), "input": field, "value": shown,
                  "label": label, "event": change["event"]}
        at = 0
        for position, step in enumerate(steps):
            if step["event"] < change["event"]:
                at = position + 1
        trigger = _leave_key(trace, change["event"])
        if trigger is not None and not any(s["event"] == trigger[0] for s in steps):
            key_step = {"do": "key", "key": trigger[1], "mods": trigger[2], "label": trigger[1],
                        "why": "leave the field", "event": trigger[0]}
            steps.insert(at, key_step)
            at += 1
        steps.insert(at, expect)
        out[id(expect)] = _input(field, expect["target"], label, chain, record[field],
                                 _options_of(expect, controls), "demonstrated", role="check", required=False)
    return out


# --- runtime side (section 8) -----------------------------------------------------------

def completes_something(spec: dict) -> bool:
    for step in spec.get("steps") or []:
        kind = step.get("do")
        if kind in ("press", "menu", "dialog") or (kind == "key" and not step.get("why")):
            return True
    return False


INCOMPLETE = ("This task was taught without pressing a button or command key, so running it would "
              "save nothing. Teach it again from start to finish.")


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else text + "."


def _blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def prepare(spec: dict, record: dict) -> tuple[dict, list[dict]]:
    """Record -> screen-ready values, or the problems a person has to look at. Runs before the app."""
    if not completes_something(spec):
        return {}, [{"field": None, "kind": "incomplete", "message": INCOMPLETE}]
    inputs = [i for i in spec.get("inputs") or [] if isinstance(i, dict) and i.get("name")]
    known = {i["name"] for i in inputs} | set(spec.get("ignored_inputs") or [])
    values: dict[str, Any] = {}
    problems: list[dict] = []
    record = record if isinstance(record, dict) else {}
    for field in record:
        if field not in known:
            problems.append({"field": field, "kind": "unknown_field",
                             "message": f"Field '{field}' was not part of the taught task; it would be silently dropped."})
    for item in inputs:
        name = item["name"]
        label = item.get("label") or name
        check = item.get("role") == "check"
        raw = record.get(name)
        if _blank(raw):
            if item.get("required") and not check:
                problems.append({"field": name, "kind": "missing",
                                 "message": f"Required field '{name}' ({label}) is missing."})
            continue
        chain = item.get("transform") or []
        try:
            text = transforms.apply_chain(raw, chain)
        except transforms.Unclear as unclear:
            message = f"'{name}' ({label}): {_sentence(str(unclear))}"
            maps = [op for op in chain if op.get("op") == "map"]
            if maps and not check:
                options = item.get("options") or list((maps[-1].get("map") or {}).values())
                problems.append({"field": name, "kind": "unmapped", "message": message,
                                 "value": raw, "options": options})
            else:
                problems.append({"field": name, "kind": "format", "message": message, "value": raw})
            continue
        options = item.get("options")
        if not check and isinstance(options, list) and options and text not in options:
            problems.append({"field": name, "kind": "option", "value": raw,
                             "message": f"'{name}': the screen offers no option '{text}' in {label}.",
                             "options": options})
            continue
        if any(op.get("op") == "bool" for op in chain) and text in ("on", "off"):
            values[name] = text == "on"
        else:
            values[name] = text
    return values, problems


_SCHEMA_TYPES = {"string": "string", "number": "number", "boolean": "boolean", "date": "string",
                 "enum": "string"}


def json_schema(spec: dict) -> dict:
    """JSON Schema of one record, for OpenAPI and MCP."""
    properties: dict[str, dict] = {}
    required: list[str] = []
    for item in spec.get("inputs") or []:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        name = item["name"]
        kind = item.get("type") or "string"
        prop: dict[str, Any] = {"type": _SCHEMA_TYPES.get(kind, "string")}
        if kind == "date":
            prop["format"] = "date"
        description = item.get("description") or f"Screen field '{item.get('label') or name}'."
        if item.get("role") == "check":
            description += (" Not typed: compared with what the app computes; a mismatch stops the record.")
        prop["description"] = description
        maps = [op for op in item.get("transform") or [] if op.get("op") == "map"]
        if maps:
            codes = list((maps[-1].get("map") or {}).keys())
            if kind != "enum" and codes and all(_NUMERIC_TEXT.fullmatch(str(c)) for c in codes):
                prop["enum"] = [float(c) if "." in str(c) else int(c) for c in codes]
            else:
                prop["enum"] = codes
        elif kind == "enum" and item.get("options"):
            prop["enum"] = list(item["options"])
        if item.get("example") is not None:
            prop["example"] = item["example"]
        properties[name] = prop
        if item.get("required") and item.get("role") != "check":
            required.append(name)
    for name in spec.get("ignored_inputs") or []:
        properties.setdefault(name, {"description": "Accepted and ignored."})
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


