"""Teaching-time only: ask Grok what the screen means; proposals go through the same proof.

Called once after the analysis, while a task is being taught or rebuilt. Nothing that runs a
record calls this module. The model may add words (title, descriptions, field names when the
person gave no example record) and may propose lookup codes for drop-down options. A proposed
code is stored and shown under `proposed_by_model`; it is not used until a person confirms it
at the review queue (AGENTS.md, docs/PLAN.md point 5). docs/knowledge/ANALYSIS.md section 10.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
from typing import Any, Callable

from . import transforms

OFFLINE = "offline matcher"

SYSTEM = """You help turn an old, screen-only business application into a documented service.
A person showed the task once; the mapping from incoming fields to screen controls is already
verified by replaying it, so do not question it. Work out what the data means. Screen captions
are cryptic abbreviations, often German.

Reply with one JSON object only, no other text:
{"title": "...", "description": "...",
 "fields": [{"name": "<draft name>", "rename_to": "snake_case or null", "description": "...",
             "lookup": {"<code>": "<exact option>"}}],
 "summary": ["3 to 6 short bullets"]}

Rules:
- title: what the task does, at most 80 characters. description: at most 400 characters.
- One entry per draft field, using its draft name. Do not invent fields and do not drop any.
- rename_to: an English snake_case name, only when names_from_screen is true; otherwise null.
- lookup: only for fields that have options. Keys follow the pattern of the demonstrated code;
  values are copied exactly from the options. Leave out every option you cannot tell. Never
  change a demonstrated pair.
- summary: what the task does and what the fields mean, for a person who checks the contract."""

_NAME = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
_JSON_SPAN = re.compile(r"\{.*\}", re.S)
_NUMBER = re.compile(r"^[+-]?\d+(\.\d+)?$")
_SCREEN_TYPES = {"Edit", "ComboBox", "CheckBox", "RadioButton", "Button", "StatusBar", "List"}

Ask = Callable[[dict[str, Any], Any], tuple[str, str]]


# --- the whole step ----------------------------------------------------------------------

def enrich(spec: dict[str, Any], trace: dict[str, Any] | None, example: dict[str, Any] | None,
           settings: Any, ask: Ask | None = None) -> dict[str, Any]:
    """The contract with the model's reading applied, or the proven contract unchanged (plus a
    note) when the model is off or anything goes wrong. Teaching never fails because of it."""
    proven = copy.deepcopy(spec)
    if not getattr(settings, "model_enabled", False):
        why = ("The model is switched off (APPRENTICE_LLM=off)" if getattr(settings, "llm", "") == "off"
               else "No model key configured")
        return _offline(proven, why + ": the contract comes from the demonstration alone.")
    names_from_screen = not example
    try:
        context = build_context(spec, trace or {}, example or {}, names_from_screen)
        text, model = (ask or ask_model)(context, settings)
        reading = parse_reply(text)
        return apply_reading(spec, reading, names_from_screen, engine=model)
    except Exception as exc:  # noqa: BLE001 - the demonstration alone is always a valid result
        out = _offline(copy.deepcopy(proven), None)
        detail = " ".join(str(exc).split())[:160]
        out.setdefault("notes", []).append(
            "Model reading skipped (%s: %s); using the demonstration alone." % (type(exc).__name__, detail))
        return out


async def enrich_async(spec: dict[str, Any], trace: dict[str, Any] | None, example: dict[str, Any] | None,
                       settings: Any, ask: Ask | None = None) -> dict[str, Any]:
    """enrich in a worker thread, so the service loop keeps answering while the model thinks."""
    return await asyncio.to_thread(enrich, spec, trace, example, settings, ask)


def _offline(spec: dict[str, Any], sentence: str | None) -> dict[str, Any]:
    understanding = spec.setdefault("understanding", {})
    understanding["engine"] = OFFLINE
    summary = [s for s in understanding.get("summary") or [] if isinstance(s, str)]
    if sentence:
        summary.append(sentence)
    understanding["summary"] = summary
    return spec


# --- what the model is told --------------------------------------------------------------

def build_context(spec: dict[str, Any], trace: dict[str, Any], example: dict[str, Any],
                  names_from_screen: bool) -> dict[str, Any]:
    app = spec.get("app") or {}
    controls = []
    for window in (trace.get("initial") or {}).get("windows") or []:
        for c in window.get("controls") or []:
            if c.get("control_type") not in _SCREEN_TYPES:
                continue
            entry = {"id": c.get("automation_id") or c.get("key"), "type": c.get("control_type"),
                     "caption": _caption(c.get("name"))}
            if c.get("options"):
                entry["options"] = list(c["options"])
            controls.append(entry)

    shown = {s["input"]: s.get("value") for s in spec.get("steps") or [] if s.get("input")}
    fields = []
    for f in spec.get("inputs") or []:
        entry = {
            "name": f.get("name"),
            "screen_caption": f.get("label"),
            "control_id": (f.get("control") or {}).get("automation_id"),
            "role": "filled in by the application itself" if f.get("role") == "check" else "typed by the person",
            "type": f.get("type"),
            "example_incoming": example.get(f.get("name"), f.get("example")),
            "shown_on_screen": shown.get(f.get("name")),
        }
        if f.get("options"):
            entry["options"] = list(f["options"])
            op = _map_op(f)
            if op is not None:
                entry["demonstrated_lookup"] = dict(op.get("map") or {})
        fields.append(entry)

    steps = []
    for s in spec.get("steps") or []:
        what = s.get("label") or s.get("input") or " > ".join(s.get("path") or []) or s.get("text") or ""
        steps.append({"do": s.get("do"), "what": what})

    dialogs = []
    for e in trace.get("events") or []:
        w = e.get("window") or {}
        if e.get("type") == "window_opened" and not w.get("main"):
            dialogs.append({"text": w.get("text"), "buttons": [b.get("name") for b in w.get("buttons") or []]})

    return {
        "application_window": app.get("window_title"),
        "names_from_screen": names_from_screen,
        "example_record": example,
        "screen_controls": controls,
        "draft_fields": fields,
        "steps": steps,
        "dialogs_seen": dialogs,
        "confirmation": (spec.get("success") or {}).get("example"),
    }


def _caption(name: Any) -> str:
    text = str(name or "").replace("&", "").split("\t")[0]
    return " ".join(text.split()).rstrip(":").strip()


# --- transport ---------------------------------------------------------------------------

def ask_model(context: dict[str, Any], settings: Any) -> tuple[str, str]:
    """Send the context, return (reply text, model name). Chat Completions first; on any error
    except a failed connection, the Responses API once (some deployments only offer that one).
    If both fail, the first error is raised. A connection error is raised at once: the other
    endpoint is on the same host and would only double the wait."""
    import openai

    timeout = float(settings.xai_timeout)
    user = json.dumps(context, ensure_ascii=False)
    model = settings.xai_model
    with openai.OpenAI(
        api_key=settings.xai_api_key,
        base_url=settings.xai_base_url,
        max_retries=0,
        timeout=openai.Timeout(timeout, connect=min(5.0, timeout)),
    ) as client:
        try:
            reply = client.chat.completions.create(
                model=model, messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}])
            return reply.choices[0].message.content or "", model
        except openai.APIConnectionError:
            raise
        except Exception as first:
            try:
                reply = client.responses.create(model=model, instructions=SYSTEM, input=user)
                return reply.output_text or "", model
            except Exception:
                raise first from None


def parse_reply(text: str) -> dict[str, Any]:
    """The first {...} span of the reply (greedy, across lines) as JSON."""
    match = _JSON_SPAN.search(text or "")
    if not match:
        raise ValueError("The model's reply holds no JSON object.")
    reading = json.loads(match.group(0))
    if not isinstance(reading, dict):
        raise ValueError("The model's reply is not a JSON object.")
    return reading


# --- what the model may change -----------------------------------------------------------

def apply_reading(spec: dict[str, Any], reading: dict[str, Any], names_from_screen: bool,
                  engine: str | None = None) -> dict[str, Any]:
    """A copy of the contract with the model's words applied. Only descriptions, the title,
    the summary, field names (when no example record was given) and lookup proposals change;
    bindings, conversions, steps, rules and answers never do. A proposed code is stored under
    `proposed_by_model` on the map op, not in `map`, so prepare does not use it."""
    if not isinstance(reading, dict):
        raise ValueError("The model's reading is not a JSON object.")
    fields = reading.get("fields") or []
    if not isinstance(fields, list):
        raise ValueError("The model's 'fields' is not a list.")
    out = copy.deepcopy(spec)
    inputs = {f["name"]: f for f in out.get("inputs") or []}
    taken = set(inputs) | set(out.get("ignored_inputs") or [])

    if _text(reading.get("title")):
        out["title"] = _cut(reading["title"], 80)
    if _text(reading.get("description")):
        out["description"] = _cut(reading["description"], 400)

    renames: dict[str, str] = {}
    for item in fields:
        if not isinstance(item, dict) or item.get("name") not in inputs:
            continue
        name = item["name"]
        field = inputs[name]
        if _text(item.get("description")):
            field["description"] = _cut(item["description"], 400)
        if isinstance(item.get("lookup"), dict) and field.get("options"):
            _propose(out, field, item["lookup"])
        new = item.get("rename_to")
        if names_from_screen and isinstance(new, str) and _NAME.match(new) and new not in taken:
            renames[name] = new
            taken.add(new)
            taken.discard(name)

    for old, new in renames.items():
        inputs[old]["name"] = new
        for step in out.get("steps") or []:
            if step.get("input") == old:
                step["input"] = new

    summary = reading.get("summary")
    understanding = out.setdefault("understanding", {})
    if isinstance(summary, list):
        understanding["summary"] = [_cut(s, 300) for s in summary if _text(s)][:6]
    understanding["engine"] = engine or understanding.get("engine") or OFFLINE
    return out


def _propose(spec: dict[str, Any], field: dict[str, Any], lookup: dict[str, Any]) -> None:
    options = [str(o) for o in field.get("options") or []]
    op = _map_op(field)
    known = {} if op is None else dict(op.get("map") or {})
    proposed = {} if op is None else dict(op.get("proposed_by_model") or {})
    used = {_fold(k) for k in list(known) + list(proposed)}
    added: dict[str, str] = {}
    for code, option in lookup.items():
        if not isinstance(option, str) or option not in options:
            continue  # only what the screen really offers
        key = _code(code)
        if not key or _fold(key) in used:
            continue  # a demonstrated pair, or one already proposed, is never changed
        added[key] = option
        used.add(_fold(key))
    if not added:
        return
    if op is None:
        # A text-only drop-down: its options become an identity lookup, so there is a map op
        # to hold the proposals. Every option still passes as itself.
        op = {"op": "map", "map": {o: o for o in options}}
        field["transform"] = [o for o in field.get("transform") or [] if o.get("op") != "text"] + [op]
    proposed.update(added)
    op["proposed_by_model"] = proposed
    spec.setdefault("notes", []).append(
        "The model proposed %d code%s for %s (%s) that nobody demonstrated: %s. They are not used "
        "until a person confirms them at the review queue."
        % (len(added), "" if len(added) == 1 else "s", field.get("label") or field["name"], field["name"],
           ", ".join("%s = %s" % (k, v) for k, v in added.items())))


def _code(code: Any) -> str:
    # JSON keys are always text: "20.0" from the model is the number 20, as the caller sends it.
    if isinstance(code, str) and _NUMBER.match(code.strip()):
        return transforms.canon(float(code.strip()))
    return transforms.canon(code)


def _map_op(field: dict[str, Any]) -> dict[str, Any] | None:
    for op in field.get("transform") or []:
        if op.get("op") == "map":
            return op
    return None


def _fold(code: str) -> str:
    return str(code).casefold()


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _cut(value: Any, limit: int) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[:limit].rstrip()
