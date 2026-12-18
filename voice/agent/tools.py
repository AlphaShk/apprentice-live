"""What a voice agent can do in a call: the tools, all through the voice gateway on 127.0.0.1.

`agents.py` wraps these methods as Percept-1 function tools. They hold the rules that keep
the decision with the person, so they hold even when the model gets something wrong:

- no default option: an option-case needs one option the person picked, matched exactly;
- no "always" unless the case allows it;
- no decision without the person's own words in `heard`;
- no value relayed that `check_value` has not seen fit first.

Every result is a small JSON-serialisable dict with `ok` and `say`. A refusal, from these
rules or from the gateway, comes back as a normal result whose `say` can be read aloud, never
as an exception, so the call goes on. No model, no LiveKit, nothing written to disk here.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

# The case fields the agent sees. The control's label is left out: the agent never names
# controls, and what it is not given it cannot say.
CASE_FIELDS = (
    "id", "kind", "summary", "app_language", "text", "text_source", "text_en",
    "field", "value", "answer", "options", "may_always",
)
OUTCOME_FIELDS = ("ok", "status", "say", "message", "message_en", "reference")
TERMINAL = {"ok", "rejected", "dismissed", "error"}
HEARD_LIMIT = 200
KEYTERMS = ("IBAN", "Beleg", "NET30", "NET14")

GATEWAY_DOWN = "The voice gateway is not answering, so nothing was sent; the record stays on the review page."
NOT_IN_CALL = "That record is not part of this call."
NO_HEARD = "I need the person's own words before I send anything."
NEED_OPTION = "I need one of the choices I offered before I can send it."
NOT_OFFERED = "That is not one of the choices I offered, so I did not send it."
NEED_VALUE = "I need the new value before I can send it."
NO_ALWAYS = "This one cannot be remembered for next time; it is decided for this record only."
CHECK_FIRST = "I have to check that value before I send it."
NOT_A_VALUE_CASE = "This record needs one of the offered choices, not a new value."
ALL_DONE = "Every record of this call is handled."
FITS = "That value fits."

# An IBAN is checked here before the service sees it (ISO 13616: the length for its country,
# and mod 97). Spoken digits are easily misheard or doubled; the service's check looks at
# the form only, so without this a misheard IBAN reaches the application and is refused.
# It only refuses, it never corrects.
IBAN_LENGTHS = {
    "AT": 20, "BE": 16, "CH": 21, "CZ": 24, "DE": 22, "DK": 18, "ES": 24, "FI": 18, "FR": 27,
    "GB": 22, "HR": 21, "HU": 28, "IE": 22, "IT": 27, "LI": 21, "LU": 20, "NL": 18, "NO": 15,
    "PL": 28, "PT": 25, "SE": 24, "SI": 19, "SK": 24,
}
IBAN_FORM = "That does not look like an IBAN: it starts with two letters and two digits."
IBAN_SUM = "That IBAN does not add up: its check digits do not match. A character was probably misheard."

# "'invoice_date' (BelDat): date ..." -> "date ...": the service's sentence names the
# field and the control; the agent says neither.
_FIELD_PREFIX = re.compile(r"^\s*'[^']*'\s*(\([^)]*\))?\s*:\s*")


class Gateway:
    """The voice gateway, with the X-Voice-Key header. Never raises: a network failure is a
    result with `say` like any other answer."""

    def __init__(self, port: int, key: str, *, transport: httpx.AsyncBaseTransport | None = None,
                 timeout: float = 45.0):
        # 45 s: the gateway answers within 40 s, and a tool has 55 s in all.
        self._client = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}",
            headers={"X-Voice-Key": key},
            timeout=timeout,
            trust_env=False,  # a proxy in the environment must not see the records
            transport=transport,
        )

    async def call(self, method: str, path: str, *, json: Any = None,
                   params: dict | None = None) -> tuple[int, dict]:
        try:
            response = await self._client.request(method, path, json=json, params=params)
            body = response.json()
        except (httpx.HTTPError, ValueError):
            return 0, {"ok": False, "say": GATEWAY_DOWN}
        if not isinstance(body, dict):
            return response.status_code, {"ok": False, "say": GATEWAY_DOWN}
        return response.status_code, body

    async def aclose(self) -> None:
        await self._client.aclose()


class CallTools:
    """One call: its room (the session), its route and the cases it was opened for."""

    def __init__(self, gateway: Gateway, session: str, route: str, case_ids: list[str]):
        self.gateway = gateway
        self.session = session
        self.route = route
        self.case_ids = [c for c in dict.fromkeys(case_ids) if isinstance(c, str) and c]
        self.cases: dict[str, dict] = {}
        self.queue: list[str] = []
        self.checked: dict[str, str] = {}
        self.handled: set[str] = set()
        self.ended = False
        self.end_reason = ""

    # --- the call's start and end, driven by agents.py ------------------------------------

    async def start(self) -> int:
        """Load the room's cases, drop those no longer open, log the start. Returns how many
        are open."""
        for case_id in self.case_ids:
            case = await self._fetch(case_id)
            if case is not None:
                self.cases[case_id] = case
                self.queue.append(case_id)
        await self.gateway.call("POST", "/voice/calls", json={
            "event": "start", "session": self.session, "route": self.route,
            "cases": self.case_ids,
        })
        return len(self.queue)

    def keyterms(self) -> list[str]:
        """Words Percept should hear reliably: the fixed terms plus what the cases offer."""
        terms: list[str] = list(KEYTERMS)
        for case in self.cases.values():
            for option in case.get("options") or []:
                terms += [str(option.get("say") or ""), str(option.get("send") or "")]
            terms.append(str(case.get("value") or ""))
        return [t for t in dict.fromkeys(t.strip() for t in terms) if t and len(t) <= 40]

    # --- the tools ------------------------------------------------------------------------

    async def next_case(self) -> dict:
        """The next open case of this call, or `done`. A case decided elsewhere meanwhile is
        skipped."""
        while self.queue:
            case_id = self.queue.pop(0)
            if case_id in self.handled:
                continue
            case = await self._fetch(case_id)
            if case is None:
                self.handled.add(case_id)
                continue
            self.cases[case_id] = case
            left = len([c for c in self.queue if c not in self.handled])
            return {"ok": True, "done": False, "say": f"{case.get('summary') or 'A record'} needs a decision.",
                    "case": _slim_case(case), "left_after_this": left}
        return {"ok": True, "done": True, "say": ALL_DONE}

    async def decide(self, case_id: str, option: str | None = None, value: str | None = None,
                     always: bool = False, heard: str = "") -> dict:
        """Relay the person's confirmed decision for one case."""
        case = self.cases.get(str(case_id))
        if case is None:
            return _no(NOT_IN_CALL)
        heard = " ".join(str(heard or "").split())[:HEARD_LIMIT]
        if not heard:
            return _no(NO_HEARD)
        if always is True and case.get("may_always") is not True:
            return _no(NO_ALWAYS)
        decision: dict[str, Any] = {"always": always is True, "call_id": self.session, "heard": heard}
        if case.get("answer") == "option":
            send = _offered(case, option)
            if option is None or not str(option).strip():
                return _no(NEED_OPTION)
            if send is None:
                return _no(NOT_OFFERED)
            decision["option"] = send
        else:
            text = str(value or "").strip()
            if not text:
                return _no(NEED_VALUE)
            if "iban" in str(case.get("field") or "").lower():
                text = "".join(text.split()).upper()  # as check_value saw it
            if self.checked.get(case["id"]) != text:
                return _no(CHECK_FIRST)
            decision["value"] = text
        status, body = await self.gateway.call(
            "POST", f"/voice/cases/{case['id']}/decide", json=decision)
        return self._after(case["id"], status, body)

    async def record_status(self, case_id: str) -> dict:
        """What became of a record whose decision answered `running`."""
        case_id = str(case_id)
        if case_id not in self.cases:
            return _no(NOT_IN_CALL)
        status, body = await self.gateway.call("GET", f"/voice/records/{case_id}")
        return self._after(case_id, status, body)

    async def check_value(self, case_id: str, value: str) -> dict:
        """Check a new value for the case's field only, before it is relayed."""
        case = self.cases.get(str(case_id))
        if case is None:
            return _no(NOT_IN_CALL)
        if case.get("answer") != "value" or not case.get("field"):
            return _no(NOT_A_VALUE_CASE)
        text = str(value or "").strip()
        if not text:
            return _no(NEED_VALUE)
        field = str(case["field"])
        if "iban" in field.lower():
            text = "".join(text.split()).upper()  # spaces are only how it is read out
            wrong = iban_problem(text)
            if wrong:
                self.checked.pop(case["id"], None)
                return {"ok": True, "fits": False, "say": wrong}
        status, body = await self.gateway.call(
            "POST", f"/voice/skills/{case.get('skill') or ''}/check", json={field: text})
        if status != 200 or body.get("ok") is not True:
            return _no(str(body.get("say") or GATEWAY_DOWN))
        # The check sees only this one field, so the other fields are reported missing:
        # only what concerns this field (or the whole task) counts.
        mine = [p for p in body.get("problems") or []
                if isinstance(p, dict) and p.get("field") in (field, None)]
        if mine:
            self.checked.pop(case["id"], None)
            said = [_plain(str(p.get("message") or "")) for p in mine[:2]]
            return {"ok": True, "fits": False, "say": " ".join(s for s in said if s) or CHECK_FIRST}
        self.checked[case["id"]] = text
        return {"ok": True, "fits": True, "say": FITS, "value": text}

    async def end_call(self, reason: str) -> dict:
        """Log the end of the call once. agents.py then says goodbye and closes the room."""
        if not self.ended:
            self.ended = True
            self.end_reason = " ".join(str(reason or "").split())[:200] or "ended"
            await self.gateway.call("POST", "/voice/calls", json={
                "event": "end", "session": self.session, "route": self.route,
                "cases": self.case_ids, "reason": self.end_reason,
            })
        return {"ok": True, "say": "The call is ending. Say goodbye."}

    # --- inside ---------------------------------------------------------------------------

    async def _fetch(self, case_id: str) -> dict | None:
        status, body = await self.gateway.call("GET", f"/voice/cases/{case_id}")
        case = body.get("case")
        if status == 200 and body.get("ok") is True and isinstance(case, dict):
            return case
        return None

    def _after(self, case_id: str, status: int, body: dict) -> dict:
        answer = {k: body[k] for k in OUTCOME_FIELDS if k in body}
        answer.setdefault("ok", False)
        answer.setdefault("say", GATEWAY_DOWN)
        if status == 409 or body.get("status") in TERMINAL:
            self.handled.add(case_id)
        follow = body.get("case")
        if isinstance(follow, dict) and follow.get("id"):
            # The record ran again and stopped at a new question: it is next in this call.
            self.cases[str(follow["id"])] = follow
            self.handled.discard(str(follow["id"]))
            self.checked.pop(str(follow["id"]), None)
            self.queue.insert(0, str(follow["id"]))
            answer["next"] = "This record needs one more decision; call next_case."
        return answer


def _slim_case(case: dict) -> dict:
    slim = {k: case.get(k) for k in CASE_FIELDS}
    slim["options"] = [{"say": o.get("say"), "say_en": o.get("say_en"), "send": o.get("send")}
                       for o in case.get("options") or [] if isinstance(o, dict)]
    return slim


def _offered(case: dict, option: str | None) -> str | None:
    """The `send` of the one option the person picked: `option` must equal an option's send,
    say or say_en exactly (case and spacing aside). No partial match, no guess."""
    wanted = " ".join(str(option or "").split()).casefold()
    if not wanted:
        return None
    found = {str(o.get("send")) for o in case.get("options") or [] if isinstance(o, dict)
             and wanted in {" ".join(str(o.get(k) or "").split()).casefold()
                            for k in ("send", "say", "say_en")}}
    return found.pop() if len(found) == 1 else None


def iban_problem(iban: str) -> str | None:
    """A sentence when `iban` (no spaces, upper case) cannot be an IBAN, else None."""
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{8,30}", iban):
        return IBAN_FORM
    want = IBAN_LENGTHS.get(iban[:2])
    if want and len(iban) != want:
        return (f"That IBAN has {len(iban)} characters; one from {iban[:2]} has {want}. "
                "A character was probably misheard or said twice.")
    digits = "".join(str(int(c, 36)) for c in iban[4:] + iban[:4])
    if int(digits) % 97 != 1:
        return IBAN_SUM
    return None


def _plain(message: str) -> str:
    return _FIELD_PREFIX.sub("", message).strip()


def _no(say: str) -> dict:
    return {"ok": False, "say": say}
