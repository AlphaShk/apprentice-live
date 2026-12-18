"""Throwaway Percept-1 agent for one LiveKit room.

`python spike.py check` only reports whether Percept answers and whether the
LiveKit settings are present. `python spike.py dev` registers the worker.
Nothing here is written to disk, and no setting's value is printed.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from dotenv import load_dotenv
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, ToolError, cli, function_tool
from livekit.plugins import mazed

AGENT_NAME = "apprentice-spike"
MAX_WAIT_SECONDS = 50
MAZED_DEFAULT_URL = "https://percept.mazed.ai"

INSTRUCTIONS = """
You are a voice agent in a short test. Speak English, in short sentences.
When the call starts, greet the person and say that this is a test.
Offer these tests by name:
- wait, using wait_and_answer, for 10, 30, or 50 seconds
- the application's message, using application_message
- read this invoice, using record_reading once for each field you can see
When you use application_message, give a faithful English rendering of its text,
say that the rendering is a translation, and name the options.
When you read an invoice, call record_reading once per field. Only note a value
you can see.
""".strip()


def load_env() -> None:
    """Load the repository root `.env`, two folders above this file."""
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def check() -> int:
    """Print two status lines. Return 0 only when both checks pass."""
    failed = False
    if not _mazed_health():
        failed = True
    if not _livekit_present():
        failed = True
    return 1 if failed else 0


def _mazed_health() -> bool:
    key = os.environ.get("MAZED_API_KEY", "").strip()
    if not key:
        print("Mazed: MAZED_API_KEY is not set")
        return False
    base = os.environ.get("MAZED_API_URL", "").strip() or MAZED_DEFAULT_URL
    # The health route rejects urllib's default user agent.
    request = urllib.request.Request(
        base.rstrip("/") + "/v1/health",
        headers={
            "Authorization": "Bearer " + key,
            "Accept": "application/json",
            "User-Agent": "apprentice-spike",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError):
        print("Mazed: health check failed")
        return False
    if body.get("ok") is True and body.get("model") == "percept-1":
        print("Mazed: ok, model percept-1")
        return True
    print("Mazed: health check failed")
    return False


def _livekit_present() -> bool:
    missing = [
        name
        for name in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")
        if not os.environ.get(name, "").strip()
    ]
    if missing:
        print("LiveKit: missing " + ", ".join(missing))
        return False
    print("LiveKit: settings present")
    return True


def _bounded_seconds(seconds: int) -> int:
    try:
        count = int(seconds)
    except (TypeError, ValueError) as exc:
        raise ToolError("Say how many seconds to wait.") from exc
    if count < 0:
        return 0
    if count > MAX_WAIT_SECONDS:
        return MAX_WAIT_SECONDS
    return count


def _log_tool(name: str, arguments: str, started: float) -> None:
    took = time.perf_counter() - started
    print(f"tool {name} arguments {arguments} seconds {took:.1f}", flush=True)


class SpikeAgent(Agent):
    def __init__(self) -> None:
        super().__init__(instructions=INSTRUCTIONS)
        self.readings: list[str] = []

    @function_tool
    async def wait_and_answer(self, seconds: int) -> str:
        """Wait the given number of seconds, at most 50, then say how long."""
        started = time.perf_counter()
        count = _bounded_seconds(seconds)
        try:
            await asyncio.sleep(count)
            return f"Waited {count} seconds."
        finally:
            _log_tool("wait_and_answer", f"seconds={count}", started)

    @function_tool
    async def application_message(self) -> dict[str, object]:
        """Return the application's message unchanged, for an English rendering."""
        started = time.perf_counter()
        try:
            return {
                "app_language": "de",
                "text": (
                    "W101: Betrag über Freigabegrenze (10.000,00).\r\n"
                    "Trotzdem buchen?"
                ),
                "options": ["Ja", "Nein"],
            }
        finally:
            _log_tool("application_message", "", started)

    @function_tool
    async def record_reading(self, field: str, value: str) -> str:
        """Note one field read from a paper invoice. Call once per field."""
        started = time.perf_counter()
        line = f"{field}={value}"
        try:
            self.readings.append(line)
            print(line, flush=True)
            return "Noted."
        finally:
            _log_tool("record_reading", line, started)


def _text_of(item: object) -> str:
    text = getattr(item, "text_content", None)
    if isinstance(text, str) and text:
        return text
    content = getattr(item, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            else:
                piece = getattr(part, "text", "")
                if piece:
                    parts.append(str(piece))
        return "".join(parts)
    return ""


def _attach_logs(session: AgentSession) -> None:
    @session.on("user_state_changed")
    def _user_state(ev: object) -> None:
        new_state = getattr(ev, "new_state", "")
        old_state = getattr(ev, "old_state", "")
        if new_state == "speaking":
            print("event speech started who=person", flush=True)
        elif old_state == "speaking":
            print("event speech stopped who=person", flush=True)

    @session.on("agent_state_changed")
    def _agent_state(ev: object) -> None:
        new_state = getattr(ev, "new_state", "")
        old_state = getattr(ev, "old_state", "")
        if new_state == "speaking":
            print("event speech started who=agent", flush=True)
        elif old_state == "speaking":
            print("event speech stopped who=agent", flush=True)

    @session.on("user_input_transcribed")
    def _transcribed(ev: object) -> None:
        if getattr(ev, "is_final", False):
            print(
                "event transcription completed who=person text="
                + str(getattr(ev, "transcript", "")),
                flush=True,
            )

    @session.on("conversation_item_added")
    def _agent_said(ev: object) -> None:
        item = getattr(ev, "item", None)
        if getattr(item, "role", "") != "assistant":
            return
        text = _text_of(item)
        if text:
            print(f"event transcription completed who=agent text={text}", flush=True)

    @session.on("error")
    def _error(ev: object) -> None:
        print("event error " + str(getattr(ev, "error", ev)), flush=True)

    @session.on("close")
    def _close(ev: object) -> None:
        print("event close reason=" + str(getattr(ev, "reason", "")), flush=True)


load_env()
server = AgentServer()


@server.rtc_session(agent_name=AGENT_NAME)
async def _session(ctx: JobContext) -> None:
    await ctx.connect()
    session = AgentSession(llm=mazed.realtime.RealtimeModel(voice="sophie"))
    _attach_logs(session)
    await session.start(agent=SpikeAgent(), room=ctx.room)
    session.generate_reply(
        instructions=(
            "Greet the person, say this is a test, and offer the three tests by name."
        )
    )


def main() -> None:
    load_env()
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        raise SystemExit(check())
    cli.run_app(server)


if __name__ == "__main__":
    main()
