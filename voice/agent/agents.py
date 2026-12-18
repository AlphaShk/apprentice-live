"""The expert and submitter agents on Percept-1, one route per process.

    uv run --project voice/agent python voice/agent/agents.py dev --route expert
    uv run --project voice/agent python voice/agent/agents.py dev --route submitter

One LiveKit AgentServer serves one agent name, so each route is its own process:
`apprentice-expert` speaks with the voice "sophie", `apprentice-submitter` with "derek", so
the two are told apart. A room's token (join_page.py) names the agent; the job's metadata,
`{"route": ..., "cases": [...]}`, names the cases. The tools (tools.py) reach only the voice
gateway on 127.0.0.1. The instructions are instructions/<route>.md.

The call ends when every case is handled (the agent calls end_call), when the person leaves,
or after 10 minutes. The end is logged to the gateway, and the room is closed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

from livekit import rtc
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, cli, function_tool
from livekit.plugins import mazed

sys.path.insert(0, str(Path(__file__).resolve().parent))

from join_link import load_env  # noqa: E402
from tools import CallTools, Gateway  # noqa: E402

ROUTES = {
    "expert": ("apprentice-expert", "sophie"),
    "submitter": ("apprentice-submitter", "derek"),
}
ROUTE_ENV = "APPRENTICE_AGENT_ROUTE"  # how the job processes learn the route main() was given
VOICE_PORT = 8770
CALL_LIMIT_SECONDS = 600
GOODBYE_SECONDS = 8
INSTRUCTIONS = Path(__file__).resolve().parent / "instructions"


def instructions_for(route: str) -> str:
    return (INSTRUCTIONS / f"{route}.md").read_text(encoding="utf-8")


def _log(line: str) -> None:
    print(time.strftime("%H:%M:%S ") + line, flush=True)


def _brief(result: dict) -> str:
    return f"ok={result.get('ok')} status={result.get('status', '-')}"


class CallAgent(Agent):
    """The expert's tools. The submitter adds check_value."""

    def __init__(self, instructions: str, tools: CallTools):
        super().__init__(instructions=instructions)
        self.call = tools  # not "tools": Agent already has a property of that name

    @function_tool
    async def next_case(self) -> dict:
        """The next invoice of this call that needs the person, or done: true when none is left."""
        result = await self.call.next_case()
        _log(f"tool next_case done={result.get('done')} case={(result.get('case') or {}).get('id', '-')}")
        return result

    @function_tool
    async def decide(self, case_id: str, heard: str, option: str | None = None,
                     value: str | None = None, always: bool = False) -> dict:
        """Send the person's confirmed decision for one case. Only after they said yes to your
        read-back. option: the chosen option's send value, for a case whose answer is
        "option". value: the new value, for a case whose answer is "value". always: true only
        if may_always is true and the person said yes to always. heard: the person's own words."""
        result = await self.call.decide(case_id, option=option, value=value, always=always, heard=heard)
        _log(f"tool decide case={case_id} {_brief(result)}")
        return result

    @function_tool
    async def record_status(self, case_id: str) -> dict:
        """What became of a record whose decide answered status "running"."""
        result = await self.call.record_status(case_id)
        _log(f"tool record_status case={case_id} {_brief(result)}")
        return result

    @function_tool
    async def end_call(self, reason: str) -> dict:
        """End the call: when next_case is done, or when the person wants to stop."""
        result = await self.call.end_call(reason)
        _log(f"tool end_call reason={self.call.end_reason}")
        return result


class SubmitterAgent(CallAgent):
    @function_tool
    async def check_value(self, case_id: str, value: str) -> dict:
        """Check a new value the person gave and confirmed, before decide. fits false means:
        read the say and ask again."""
        result = await self.call.check_value(case_id, value)
        _log(f"tool check_value case={case_id} fits={result.get('fits')}")
        return result


def _metadata(raw: str) -> dict:
    try:
        meta = json.loads(raw or "{}")
    except ValueError:
        return {}
    return meta if isinstance(meta, dict) else {}


def _attach_logs(session: AgentSession) -> None:
    @session.on("user_input_transcribed")
    def _heard(ev: object) -> None:
        if getattr(ev, "is_final", False):
            _log("person: " + str(getattr(ev, "transcript", "")))

    @session.on("conversation_item_added")
    def _said(ev: object) -> None:
        item = getattr(ev, "item", None)
        if getattr(item, "role", "") == "assistant":
            text = getattr(item, "text_content", None)
            if text:
                _log("agent: " + str(text))

    @session.on("error")
    def _error(ev: object) -> None:
        _log("error " + str(getattr(ev, "error", ev)))


async def _until_end(tools: CallTools, left: asyncio.Event) -> str:
    """Wait for the call's end. Returns "" when the agent ended it, else the reason."""
    deadline = time.monotonic() + CALL_LIMIT_SECONDS
    while not tools.ended:
        if left.is_set():
            return "the person left"
        if time.monotonic() > deadline:
            return "time limit"
        await asyncio.sleep(0.5)
    return ""


async def _say(session: AgentSession, instructions: str) -> None:
    try:
        await asyncio.wait_for(asyncio.ensure_future(_played(session.generate_reply(instructions=instructions))),
                               timeout=20)
    except (asyncio.TimeoutError, RuntimeError):
        pass


async def _played(handle: object) -> None:
    wait = getattr(handle, "wait_for_playout", None)
    if wait is not None:
        await wait()


async def entry(ctx: JobContext) -> None:
    route = os.environ.get(ROUTE_ENV, "")
    _, voice = ROUTES[route]
    case_ids = _metadata(ctx.job.metadata).get("cases") or []
    await ctx.connect()
    gateway = Gateway(int(os.environ.get("VOICE_PORT") or VOICE_PORT),
                      os.environ.get("APPRENTICE_VOICE_KEY", "").strip())
    tools = CallTools(gateway, ctx.room.name, route, case_ids if isinstance(case_ids, list) else [])
    try:
        count = await tools.start()
        _log(f"call {ctx.room.name} route={route} open cases={count} of {len(tools.case_ids)}")
        left = asyncio.Event()

        @ctx.room.on("participant_disconnected")
        def _gone(participant: rtc.RemoteParticipant) -> None:
            if participant.identity == route:  # join_page.py names the person by the route
                left.set()

        agent_class = SubmitterAgent if route == "submitter" else CallAgent
        session = AgentSession(llm=mazed.realtime.RealtimeModel(voice=voice, keyterms=tools.keyterms()))
        _attach_logs(session)
        await session.start(agent=agent_class(instructions_for(route), tools), room=ctx.room)
        if count == 0:
            await _say(session, 'Say exactly: "Everything has been handled already. Thank you." Then stop.')
            await tools.end_call("nothing open")
            return
        session.generate_reply(instructions=(
            f"There are {count} invoices in this call. Greet the person as your instructions say, "
            f"with {count} for <n>. Then call next_case."))
        reason = await _until_end(tools, left)
        if reason:
            await tools.end_call(reason)
            if reason == "time limit":
                await _say(session, 'Say: "We are out of time. The other invoices stay in the review queue. Goodbye."')
        else:
            await asyncio.sleep(GOODBYE_SECONDS)  # the goodbye after end_call is still being spoken
        _log(f"call {ctx.room.name} ended: {tools.end_reason}")
    finally:
        await gateway.aclose()
        try:
            await asyncio.wait_for(ctx.delete_room(), timeout=10)
        except Exception as exc:  # the room may already be gone; the join page closes it too
            _log(f"closing the room: {type(exc).__name__}")


def main() -> None:
    load_env()
    parser = argparse.ArgumentParser(description="The expert or submitter agent on Percept-1.")
    parser.add_argument("--route", choices=sorted(ROUTES), required=True)
    args, rest = parser.parse_known_args()
    if not os.environ.get("APPRENTICE_VOICE_KEY", "").strip():
        print("APPRENTICE_VOICE_KEY is not set in the root .env, so the agent cannot reach the gateway.")
        raise SystemExit(2)
    os.environ[ROUTE_ENV] = args.route
    server = AgentServer()
    server.rtc_session(agent_name=ROUTES[args.route][0])(entry)
    sys.argv = [sys.argv[0], *rest]  # the LiveKit CLI reads dev/start/console from here
    cli.run_app(server)


if __name__ == "__main__":
    main()
