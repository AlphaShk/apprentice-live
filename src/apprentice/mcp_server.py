"""The connector: every learned skill as an MCP tool, over stdio.

A thin, deterministic proxy over the running HTTP service on 127.0.0.1. It calls no model
and has no second path to the Windows worker: a tool call is the same queued record a web
shop would send. Nothing but protocol goes to stdout; logging goes to stderr.
docs/knowledge/SERVICE.md section 6.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
from typing import Any

import httpx
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from apprentice.config import Settings, load_settings

log = logging.getLogger("apprentice.mcp")

DESCRIPTION_LIMIT = 1950
RULE_LINES = 12
SHORTEST_RULE_LINE = 80
RUN_TIMEOUT = 90
CLIENT_TIMEOUT = 120
ANSWER_WAIT = 90
TERMINAL = ("ok", "rejected", "needs_review", "error", "dismissed")

SCREEN_SENTENCE = (
    "Each record is typed into the application's own screen, so every check the application "
    "makes still applies; one record takes several seconds."
)
OUTCOME_LINES = (
    "Outcomes:",
    "- ok: the application confirmed the record; tell the caller its message and reference.",
    "- rejected: the application refused it in its own words; do not send it again unchanged.",
    "- needs_review: it waits for a person; do not guess or retry, report it.",
    "- error: a technical failure; report it, do not retry blindly.",
)
RULES_HEADER = "What the application was seen to do (each observed, with a recorded example):"
VERBS = {
    "rejected": "refused",
    "asks": "asks a person",
    "differs": "shows something else",
    "stopped": "stops",
}
NEXT = {
    "ok": "Done: tell the caller the reference.",
    "rejected": (
        "The application refused this record in its own words; tell the caller why and do "
        "not send it again unchanged."
    ),
    "needs_review": (
        "The record waits in the review queue for a person; do not guess and do not retry it."
    ),
    "error": "A technical failure; report it and do not retry blindly.",
    "queued": "It is still waiting to be entered; check it later with apprentice_record.",
    "running": "It is being entered now; check it later with apprentice_record.",
    "dismissed": "A person put this record aside; nothing more happens to it.",
}
RELAY = " A person decides; relay their choice with apprentice_answer."
WORKER_GONE = " The Windows worker is not connected; nothing can be entered until it is."

FIXED_TOOLS = (
    {
        "name": "apprentice_review_queue",
        "description": (
            "The records that wait for a person (read-only). Report them; do not try to "
            "resolve these yourself."
        ),
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "apprentice_record",
        "description": "The current state of one record, by its id (record_id in a result).",
        "input_schema": {
            "type": "object",
            "properties": {"id": {"type": "string", "description": "The record id."}},
            "required": ["id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "apprentice_answer",
        "description": (
            "Relay the answer a person chose to the question the application asked about a "
            "record, then wait for the outcome. Send only the choice a person made; never "
            "decide yourself. always=true only when the person said to answer this question "
            "this way from now on."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "The record id."},
                "press": {
                    "type": "string",
                    "description": "The button the person chose, exactly as offered.",
                },
                "always": {
                    "type": "boolean",
                    "default": False,
                    "description": "Remember this answer for the same question.",
                },
            },
            "required": ["id", "press"],
            "additionalProperties": False,
        },
    },
)
FIXED_NAMES = frozenset(tool["name"] for tool in FIXED_TOOLS)


# --- talking to the service ----------------------------------------------------------------


class Unavailable(Exception):
    """The service could not be asked. The message is the sentence for the agent."""


class Backend:
    """The running HTTP service on 127.0.0.1. No proxy, no other address."""

    def __init__(self, port: int, transport: httpx.AsyncBaseTransport | None = None):
        self.port = port
        self._client = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}",
            trust_env=False,
            transport=transport,
            timeout=30,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def get(self, path: str, **params: Any) -> Any:
        return await self._send("GET", path, params=params or None)

    async def post(self, path: str, body: Any = None, timeout: float = 30, **params: Any) -> Any:
        """POST; a run's own wait goes in the query (wait, and timeout as `RUN_TIMEOUT`)."""
        if params.get("wait"):
            params.setdefault("timeout", RUN_TIMEOUT)
        return await self._send("POST", path, body=body, params=params or None, timeout=timeout)

    async def _send(
        self,
        method: str,
        path: str,
        body: Any = None,
        params: dict | None = None,
        timeout: float = 30,
    ) -> Any:
        try:
            response = await self._client.request(
                method,
                path,
                json=body,
                params=params,
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise Unavailable("The service did not answer in time.") from exc
        except httpx.TransportError as exc:
            raise Unavailable(
                f"The Apprentice service is not running on port {self.port}; start it with "
                "`apprentice serve`."
            ) from exc
        if response.status_code >= 400:
            raise Refused(response.status_code, _detail(response))
        return response.json()


class Refused(Unavailable):
    def __init__(self, status: int, detail: str):
        self.status = status
        self.detail = detail
        super().__init__(f"The service refused the request (HTTP {status}): {detail}")


def _detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text.strip()
    if isinstance(payload, dict) and isinstance(payload.get("detail"), str):
        return payload["detail"]
    return response.text.strip()


# --- what an agent reads -------------------------------------------------------------------


def _sentence(text: object) -> str:
    text = " ".join(str(text or "").split())
    if text and text[-1] not in ".!?":
        text += "."
    return text


def _rule_line(rule: dict) -> str:
    verb = VERBS.get(str(rule.get("outcome") or ""), "was seen")
    what = " ".join(str(rule.get("meaning") or "").split())
    if not what:
        what = '"' + " ".join(str(rule.get("app_says") or "").split()) + '"'
    return f"- {rule.get('id')}, {verb}: {what}"


def _shorter(line: str) -> str | None:
    """The line one word shorter, ending in ' ...', or None below the shortest allowed."""
    base = line[:-4] if line.endswith(" ...") else line
    words = base.split(" ")
    if len(words) < 2:
        return None
    candidate = " ".join(words[:-1]) + " ..."
    if len(candidate) < SHORTEST_RULE_LINE or len(candidate) >= len(line):
        return None
    return candidate


def describe_skill(spec: dict) -> str:
    """The tool description: what it does, how it behaves, what the application refuses."""
    head = [s for s in (_sentence(spec.get("title")), _sentence(spec.get("description"))) if s]
    lines = [" ".join(head), SCREEN_SENTENCE, *OUTCOME_LINES] if head else [SCREEN_SENTENCE, *OUTCOME_LINES]
    rules = [r for r in spec.get("rules") or [] if isinstance(r, dict)][:RULE_LINES]
    rule_lines = [_rule_line(rule) for rule in rules]

    def text() -> str:
        if not rule_lines:
            return "\n".join(lines)
        return "\n".join([*lines, RULES_HEADER, *rule_lines])

    while len(text()) > DESCRIPTION_LIMIT and rule_lines:
        order = sorted(range(len(rule_lines)), key=lambda i: len(rule_lines[i]), reverse=True)
        for index in order:
            shorter = _shorter(rule_lines[index])
            if shorter is not None:
                rule_lines[index] = shorter
                break
        else:
            rule_lines.pop()
    return text()[:DESCRIPTION_LIMIT]


def summarize(job: dict, connected: bool = True) -> dict:
    """One record's outcome, as an agent should read it."""
    status = str(job.get("status") or "")
    data = job.get("data") if isinstance(job.get("data"), dict) else {}
    out: dict[str, Any] = {
        "status": status,
        "message": job.get("message") or "",
        "reference": job.get("reference") or "",
        "record_id": job.get("id") or "",
    }
    if job.get("problems"):
        out["problems"] = job["problems"]
    question = data.get("question")
    if question:
        out["question"] = question
        out["buttons"] = list(data.get("buttons") or [])
    elif data.get("field"):
        out["mismatch"] = {
            "field": data.get("field"),
            "application_shows": data.get("app_value"),
            "record_says": data.get("sent_value"),
        }
    next_step = NEXT.get(status, "Check it later with apprentice_record.")
    if status == "needs_review" and question:
        next_step += RELAY
    if status == "error" and not connected:
        next_step += WORKER_GONE
    out["next"] = next_step
    return out


# --- tools ---------------------------------------------------------------------------------


async def list_tools(backend: Backend) -> list[dict]:
    """One tool per skill, then the three fixed ones. A down service leaves only those."""
    tools: list[dict] = []
    try:
        skills = await backend.get("/api/skills")
        for item in skills:
            name = item.get("name")
            if not name or name in FIXED_NAMES:
                continue
            detail = await backend.get(f"/api/skills/{name}")
            tools.append(
                {
                    "name": name,
                    "description": describe_skill(detail.get("spec") or {}),
                    "input_schema": detail.get("schema") or {"type": "object"},
                }
            )
    except Unavailable as exc:
        log.warning("tools/list: %s", exc)
    return tools + [dict(tool) for tool in FIXED_TOOLS]


async def call_tool(backend: Backend, name: str, args: dict | None) -> tuple[Any, bool]:
    """(result, is_error). Refusals an agent can act on are normal results."""
    args = args or {}
    try:
        if name == "apprentice_review_queue":
            return await _review_queue(backend), False
        if name == "apprentice_record":
            return await _record(backend, str(args.get("id") or ""))
        if name == "apprentice_answer":
            return await _answer(backend, args)
        skills = await backend.get("/api/skills")
        if name not in {item.get("name") for item in skills}:
            return f"No tool named '{name}'. Call tools/list to see the skills.", True
        job = await backend.post(
            f"/api/skills/{name}/run",
            body=args,
            timeout=CLIENT_TIMEOUT,
            wait="true",
        )
        return await _outcome(backend, job)
    except Unavailable as exc:
        return str(exc), True


async def _outcome(backend: Backend, job: dict) -> tuple[dict, bool]:
    if job.get("status") != "error":
        return summarize(job), False
    connected = True
    try:
        state = await backend.get("/api/state")
        connected = bool((state.get("guest") or {}).get("connected"))
    except Unavailable:
        connected = False
    return summarize(job, connected), True


async def _review_queue(backend: Backend) -> dict:
    jobs = await backend.get("/api/jobs", status="needs_review", limit=50)
    records = [summarize(job) for job in jobs]
    return {
        "count": len(records),
        "records": records,
        "next": (
            "These wait for a person. Report them; do not try to resolve them yourself."
            if records
            else "Nothing waits for a person."
        ),
    }


async def _record(backend: Backend, record_id: str) -> tuple[Any, bool]:
    try:
        job = await backend.get(f"/api/jobs/{record_id}")
    except Refused as exc:
        if exc.status == 404:
            return f"There is no record '{record_id}'.", True
        raise
    return await _outcome(backend, job)


async def _answer(backend: Backend, args: dict) -> tuple[Any, bool]:
    record_id = str(args.get("id") or "")
    press = str(args.get("press") or "")
    try:
        job = await backend.get(f"/api/jobs/{record_id}")
    except Refused as exc:
        if exc.status == 404:
            return f"There is no record '{record_id}'.", True
        raise
    data = job.get("data") if isinstance(job.get("data"), dict) else {}
    question = data.get("question")
    if job.get("status") != "needs_review" or not question:
        return {
            "refused": f"Record {record_id} has no open question from the application.",
            "record_id": record_id,
        }, False
    buttons = [str(b) for b in data.get("buttons") or []]
    if press not in buttons:
        return {
            "refused": f"'{press}' is not one of the offered buttons: {', '.join(buttons)}.",
            "record_id": record_id,
        }, False
    await backend.post(
        f"/api/jobs/{record_id}/retry",
        body={"answer": {"question": question, "press": press, "always": bool(args.get("always"))}},
    )
    deadline = time.monotonic() + ANSWER_WAIT
    while True:
        job = await backend.get(f"/api/jobs/{record_id}")
        if job.get("status") in TERMINAL or time.monotonic() >= deadline:
            return await _outcome(backend, job)
        await asyncio.sleep(0.5)


# --- the protocol --------------------------------------------------------------------------


def build_server(backend: Backend) -> Server:
    async def on_list_tools(_ctx, _params) -> types.ListToolsResult:
        found = await list_tools(backend)
        return types.ListToolsResult(
            tools=[
                types.Tool(
                    name=tool["name"],
                    description=tool["description"],
                    input_schema=tool["input_schema"],
                )
                for tool in found
            ]
        )

    async def on_call_tool(_ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
        result, is_error = await call_tool(backend, params.name, params.arguments)
        text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, indent=1)
        return types.CallToolResult(content=[types.TextContent(text=text)], is_error=is_error)

    return Server(
        "apprentice",
        version="1",
        instructions=(
            "Each tool enters records into a Windows application through its own screen. "
            "Rejected and needs_review are normal outcomes: report them, never guess."
        ),
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


async def serve(settings: Settings | None = None) -> None:
    settings = settings or load_settings()
    backend = Backend(settings.port)
    server = build_server(backend)
    try:
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())
    finally:
        await backend.close()


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    asyncio.run(serve())


# --- the same protocol from the other side ----------------------------------------------------


async def _ask(port: int, tool: str | None, args: dict | None) -> Any:
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "apprentice.mcp_server"],
        env={"APPRENTICE_PORT": str(port), "PYTHONIOENCODING": "utf-8"},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            if tool is None:
                listed = await session.list_tools()
                return [
                    {
                        "name": item.name,
                        "description": item.description or "",
                        "input_schema": item.input_schema,
                    }
                    for item in listed.tools
                ]
            called = await session.call_tool(tool, args or {}, read_timeout_seconds=CLIENT_TIMEOUT + 30)
            text = "".join(getattr(block, "text", "") for block in called.content)
            try:
                parsed: Any = json.loads(text)
            except json.JSONDecodeError:
                parsed = text
            return {"result": parsed, "is_error": bool(called.is_error)}


def ask(settings: Settings, tool: str | None = None, args: dict | None = None) -> Any:
    """Start `apprentice mcp` as a subprocess and ask it over the real protocol.

    No tool: the tool list. A tool: {"result", "is_error"}."""
    return asyncio.run(_ask(settings.port, tool, args))


if __name__ == "__main__":
    main()
