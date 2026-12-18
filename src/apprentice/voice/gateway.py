"""The voice gateway: the only thing the voice agent talks to.

A small HTTP service on 127.0.0.1:VOICE_PORT (default 8770). Every request needs the header
X-Voice-Key; loopback is not exempt. It reads and answers the service only through
`backend.Backend` (the public API and its allow-list), turns jobs into call cases with
`cases.py`, renders the application's words in English for speaking (`render.py`) and keeps
its own call log (`calllog.py`). docs/ARCHITECTURE.md, "Voice gateway", is the contract.

Every answer is JSON with `ok` and `say`, one plain-English sentence the agent can read aloud,
and comes within 40 seconds: Percept-1 gives a tool 55, and the agent needs time to speak.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from apprentice import understand
from apprentice.config import load_settings, read_env_file, repo_root
from apprentice.voice import cases as voice_cases
from apprentice.voice import settings as voice_settings
from apprentice.voice.backend import Backend, NotAllowed, ServiceDown, ServiceRefused
from apprentice.voice.calllog import CallLog
from apprentice.voice.render import Renderer

DEFAULT_PORT = 8770
DECIDE_WAIT = 35.0  # the contract: decide and run wait at most 35 s for the outcome
ANSWER_LIMIT = 39.0  # every answer within 40 s, with a second to spare for the network
POLL = 0.5
TERMINAL = ("ok", "rejected", "needs_review", "error", "dismissed")
ROUTES = ("expert", "submitter")

RUNNING = "It is being entered now; I will check again in a moment."
NO_KEY = "This gateway needs its key."
NO_ROUTE = "There is no such gateway route."
TOO_SLOW = "That took too long, so I stopped waiting; the record stays on the review page."
NO_CHECK = "check is not available yet"
BAD_ROUTE = "Ask for the expert cases or the submitter cases."
NOT_A_RECORD = "A record is a set of field names and values; I did not get one."
NOT_JSON = "I could not read that request."
BROKEN = "Something went wrong in the gateway; the record stays on the review page."


@dataclass
class Gateway:
    """What the routes share. Tests build one with fakes."""

    key: str
    backend: Backend
    renderer: Renderer
    calllog: CallLog
    settings_path: Path
    decide_wait: float = DECIDE_WAIT
    answer_limit: float = ANSWER_LIMIT
    poll: float = POLL


class Answer(Exception):
    """Leave a route early with this status and JSON answer."""

    def __init__(self, status: int, say: str, **extra: Any):
        super().__init__(say)
        self.status = status
        self.body = {"ok": False, "say": say, **extra}


class Deadline:
    """Answer within `limit` seconds whatever the route is doing. A plain ASGI layer: the
    function middleware of Starlette waits for the route to finish before it can answer."""

    def __init__(self, app, limit: float):
        self.app = app
        self.limit = limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        state = {"started": False, "closed": False}

        async def guarded(message):
            if state["closed"]:
                return  # the 504 has gone out; the route's late answer is dropped
            if message["type"] == "http.response.start":
                state["started"] = True
            await send(message)

        task = asyncio.ensure_future(self.app(scope, receive, guarded))
        done, _ = await asyncio.wait({task}, timeout=self.limit)
        if task in done:
            task.result()
            return
        state["closed"] = True
        task.cancel()
        if not state["started"]:
            response = _json(504, {"ok": False, "say": TOO_SLOW})
            await response(scope, receive, send)


def create_app(gateway: Gateway) -> FastAPI:
    if not gateway.key:
        raise ValueError("APPRENTICE_VOICE_KEY is not set, so the voice gateway does not start.")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.gateway = gateway

    @app.middleware("http")
    async def guard(request: Request, call_next):
        given = request.headers.get("x-voice-key", "")
        if not secrets.compare_digest(given.encode(), gateway.key.encode()):
            return _json(401, {"ok": False, "say": NO_KEY})
        return await call_next(request)

    # Added last, so it is the outermost layer and also covers the key check.
    app.add_middleware(Deadline, limit=gateway.answer_limit)

    @app.exception_handler(Answer)
    async def on_answer(_request: Request, exc: Answer):
        return _json(exc.status, exc.body)

    @app.exception_handler(ServiceDown)
    async def on_down(_request: Request, exc: ServiceDown):
        return _json(503, {"ok": False, "say": exc.say})

    @app.exception_handler(NotAllowed)
    async def on_not_allowed(_request: Request, _exc: NotAllowed):
        return _json(500, {"ok": False, "say": BROKEN})

    @app.exception_handler(404)
    async def on_missing(_request: Request, _exc: Exception):
        return _json(404, {"ok": False, "say": NO_ROUTE})

    @app.exception_handler(405)
    async def on_method(_request: Request, _exc: Exception):
        return _json(404, {"ok": False, "say": NO_ROUTE})

    @app.get("/voice/health")
    async def health():
        return {"ok": True, "say": "The voice gateway is up."}

    @app.get("/voice/cases")
    async def list_cases(route: str = ""):
        if route not in ROUTES:
            raise Answer(422, BAD_ROUTE)
        found = await _open_cases(gateway, route)
        if not found:
            say = "Nothing needs you right now."
        elif len(found) == 1:
            say = "One record needs you."
        else:
            say = f"{len(found)} records need you."
        return {"ok": True, "say": say, "cases": found}

    @app.get("/voice/cases/{case_id}")
    async def one_case(case_id: str):
        job = await _job(gateway, case_id)
        spec = await _spec(gateway, job)
        case = voice_cases.case_from_job(job, spec, _voice_settings(gateway))
        if case is None:
            raise Answer(404, "This record does not wait for a call.")
        case = await gateway.renderer.render_case(case)
        return {"ok": True, "say": _case_say(case), "case": case}

    @app.post("/voice/cases/{case_id}/decide")
    async def decide(case_id: str, request: Request):
        decision = await _body(request)
        return await _decide(gateway, case_id, decision)

    @app.get("/voice/records/{record_id}")
    async def record(record_id: str):
        job = await _job(gateway, record_id)
        return await _outcome(gateway, job)

    @app.get("/voice/skills/{name}/schema")
    async def schema(name: str):
        detail = await _skill(gateway, name)
        return {"ok": True, "say": f"These are the fields of {name}.",
                "schema": detail.get("schema") or {}}

    @app.post("/voice/skills/{name}/check")
    async def check(name: str, request: Request):
        record = await _body(request)
        prepare = getattr(understand, "prepare", None)
        if prepare is None:
            raise Answer(501, NO_CHECK)
        if not isinstance(record, dict):
            raise Answer(422, NOT_A_RECORD)
        detail = await _skill(gateway, name)
        _values, problems = prepare(detail.get("spec") or {}, record)
        if not problems:
            say = "Everything fits; it can be sent."
        else:
            first = str(problems[0].get("message") or "") if isinstance(problems[0], dict) else ""
            count = "One thing needs" if len(problems) == 1 else f"{len(problems)} things need"
            say = f"{count} fixing first. {first}".strip()
        return {"ok": True, "say": say, "fits": not problems, "problems": problems}

    @app.post("/voice/skills/{name}/run")
    async def run(name: str, request: Request):
        record = await _body(request)
        if not isinstance(record, dict):
            raise Answer(422, NOT_A_RECORD)
        try:
            job = await gateway.backend.run(name, record, gateway.decide_wait)
        except ServiceRefused as exc:
            raise _refused(exc, name=name) from exc
        return await _outcome(gateway, job)

    @app.post("/voice/calls")
    async def calls(request: Request):
        event = await _body(request)
        try:
            row = gateway.calllog.call_event(event)
        except ValueError as exc:
            raise Answer(422, str(exc)) from exc
        say = "The call is logged as started." if event.get("event") == "start" else \
            "The call is logged as ended."
        return {"ok": True, "say": say, "call": row}

    return app


# --- cases -----------------------------------------------------------------------------------

async def _open_cases(gateway: Gateway, route: str) -> list[dict]:
    jobs = await gateway.backend.jobs("needs_review") + await gateway.backend.jobs("rejected")
    settings = _voice_settings(gateway)
    specs: dict[str, dict | None] = {}
    found = []
    for job in jobs:
        name = str(job.get("skill") or "")
        if name not in specs:
            specs[name] = await _spec_or_none(gateway, name)
        spec = specs[name]
        if spec is None:
            continue
        case = voice_cases.case_from_job(job, spec, settings)
        if case is not None and case["route"] == route:
            found.append(case)
    found.sort(key=lambda c: c["since"])  # the one that has waited longest first
    return list(await asyncio.gather(*(gateway.renderer.render_case(c) for c in found)))


async def _decide(gateway: Gateway, case_id: str, decision: object) -> dict:
    job = await _job(gateway, case_id)
    spec = await _spec(gateway, job)
    case = voice_cases.case_from_job(job, spec, _voice_settings(gateway))
    if case is None:
        raise Answer(409, voice_cases.ALREADY_DECIDED)
    got = decision if isinstance(decision, dict) else {}
    log = {
        "case_id": case_id,
        "call_id": str(got.get("call_id") or ""),
        "kind": case["kind"],
        "option": got.get("option") if isinstance(got.get("option"), str) else None,
        "value": got.get("value") if isinstance(got.get("value"), str) else None,
        "always": got.get("always") is True,
        "heard": str(got.get("heard") or ""),
    }
    try:
        relay = voice_cases.decision_to_retry(case, decision, job, spec)
    except voice_cases.Refused as exc:
        gateway.calllog.decision(**log, outcome=f"refused {exc.status}")
        raise Answer(exc.status, exc.say) from exc
    try:
        if relay.call == "dismiss":
            job = await gateway.backend.dismiss(case_id)
        else:
            job = await gateway.backend.retry(case_id, relay.body or {})
            job = await _wait(gateway, case_id, job)
    except ServiceRefused as exc:
        gateway.calllog.decision(**log, outcome=f"service {exc.status}")
        if exc.status == 409:
            raise Answer(409, voice_cases.ALREADY_DECIDED) from exc
        raise _refused(exc) from exc
    answer = await _outcome(gateway, job)
    gateway.calllog.decision(**log, outcome=answer["status"])
    return answer


async def _wait(gateway: Gateway, job_id: str, job: dict) -> dict:
    deadline = time.monotonic() + gateway.decide_wait
    while job.get("status") not in TERMINAL:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        await asyncio.sleep(min(gateway.poll, left))
        job = await gateway.backend.job(job_id)
    return job


async def _outcome(gateway: Gateway, job: dict) -> dict:
    """What happened to a record, in a sentence, with the application's own words beside it."""
    status = str(job.get("status") or "")
    job_id = str(job.get("id") or "")
    if status not in TERMINAL:
        return {"ok": True, "status": "running", "id": job_id, "say": RUNNING}
    message = str(job.get("message") or "")
    answer: dict[str, Any] = {"ok": True, "status": status, "id": job_id, "message": message}
    if status == "ok":
        reference = str(job.get("reference") or "")
        answer["reference"] = reference
        answer["say"] = f"It is entered; the reference is {reference}." if reference else "It is entered."
    elif status == "rejected":
        answer["message_en"] = await _english(gateway, job, message)
        answer["say"] = "The application refused it; this is what it said."
    elif status == "needs_review":
        spec = await _spec_or_none(gateway, str(job.get("skill") or ""))
        case = voice_cases.case_from_job(job, spec, _voice_settings(gateway)) if spec else None
        if case is not None:
            answer["case"] = await gateway.renderer.render_case(case)
            answer["say"] = "It needs one more decision."
        else:
            answer["say"] = "It still needs a person; it stays on the review page."
    elif status == "dismissed":
        answer["say"] = "It is on hold; nothing was entered."
    else:
        answer["say"] = "A technical problem stopped it; it stays on the review page."
    return answer


async def _english(gateway: Gateway, job: dict, text: str) -> str | None:
    """The English rendering of an application's message, for speaking only."""
    spec = await _spec_or_none(gateway, str(job.get("skill") or ""))
    language = voice_settings.for_skill(
        _voice_settings(gateway), str(job.get("skill") or ""), spec or {})["app_language"]
    return await gateway.renderer.english(text, language)


def _case_say(case: dict) -> str:
    summary = case.get("summary") or "A record"
    return f"{summary} needs a decision."


# --- service reads ---------------------------------------------------------------------------

async def _job(gateway: Gateway, job_id: str) -> dict:
    try:
        return await gateway.backend.job(job_id)
    except ServiceRefused as exc:
        if exc.status == 404:
            raise Answer(404, f"There is no record {job_id}.") from exc
        raise _refused(exc) from exc


async def _skill(gateway: Gateway, name: str) -> dict:
    try:
        return await gateway.backend.skill(name)
    except ServiceRefused as exc:
        raise _refused(exc, name=name) from exc


async def _spec(gateway: Gateway, job: dict) -> dict:
    detail = await _skill(gateway, str(job.get("skill") or ""))
    return detail.get("spec") or {}


async def _spec_or_none(gateway: Gateway, name: str) -> dict | None:
    try:
        detail = await gateway.backend.skill(name)
    except ServiceRefused:
        return None
    spec = detail.get("spec") if isinstance(detail, dict) else None
    return spec if isinstance(spec, dict) else None


def _voice_settings(gateway: Gateway) -> dict:
    # Read on every request, so an edit to voice/settings.json needs no restart.
    try:
        return voice_settings.load(gateway.settings_path)
    except ValueError as exc:
        raise Answer(500, "The voice settings file is broken; the record stays on the review page.",
                     detail=str(exc)) from exc


def _refused(exc: ServiceRefused, name: str = "") -> Answer:
    if exc.status == 404:
        if name:
            return Answer(404, f"There is no skill named {name}.")
        return Answer(404, "The service does not know that record.")
    if exc.status == 409:
        return Answer(409, "The application is busy with this record; try again in a moment.")
    if exc.status in (400, 422):
        return Answer(422, _speakable(exc.detail))
    return Answer(502, "The service could not do that; the record stays on the review page.")


def _speakable(detail: str) -> str:
    text = " ".join(str(detail or "").split())
    if not text:
        return "The service did not accept that."
    return text if text[-1] in ".!?" else text + "."


async def _body(request: Request) -> object:
    raw = await request.body()
    if not raw.strip():
        return None
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Answer(400, NOT_JSON) from exc


def _json(status: int, body: dict) -> JSONResponse:
    return JSONResponse(status_code=status, content=body)


# --- starting it -----------------------------------------------------------------------------

@dataclass(frozen=True)
class VoiceConfig:
    key: str
    port: int
    service_port: int


def voice_config(root: Path | None = None, environ: dict | None = None) -> VoiceConfig:
    """APPRENTICE_VOICE_KEY, VOICE_PORT and APPRENTICE_PORT from the environment or root .env."""
    root = root or repo_root()
    merged = read_env_file(root / ".env")
    merged.update(os.environ if environ is None else environ)
    return VoiceConfig(
        key=str(merged.get("APPRENTICE_VOICE_KEY") or "").strip(),
        port=int(str(merged.get("VOICE_PORT") or "").strip() or DEFAULT_PORT),
        service_port=int(str(merged.get("APPRENTICE_PORT") or "").strip() or 8765),
    )


def main(argv: list[str] | None = None) -> None:
    """`apprentice-voice`: start the gateway on 127.0.0.1, or refuse without a key."""
    config = voice_config()
    if not config.key:
        print("APPRENTICE_VOICE_KEY is not set (in .env or the environment), so the voice "
              "gateway does not start.", file=sys.stderr)
        raise SystemExit(2)
    import uvicorn

    settings = load_settings()
    gateway = Gateway(
        key=config.key,
        backend=Backend(config.service_port),
        renderer=Renderer.from_settings(settings),
        calllog=CallLog(settings.var / "voice.sqlite"),
        settings_path=settings.root / "voice" / "settings.json",
    )
    print(f"Voice gateway on http://127.0.0.1:{config.port} (service on port "
          f"{config.service_port}).", file=sys.stderr)
    uvicorn.run(create_app(gateway), host="127.0.0.1", port=config.port, log_level="warning")
