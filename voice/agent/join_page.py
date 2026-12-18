"""The join page: how a person gets into a call, on 127.0.0.1 only.

    uv run --project voice/agent python voice/agent/join_page.py
    uv run --project voice/agent python voice/agent/join_page.py --agent apprentice-spike

It reads the open cases from the voice gateway every 3 seconds and, per route, shows how many
invoices need the person, a QR code and a link to a LiveKit room whose token dispatches the
route's agent. `--agent` sends one agent to both routes, for a test with `spike.py dev`.

Links and tokens are never logged or written to a file: the page's access log is off, its
answers are not cached, and the log lines name rooms and cases only. The settings are read
from the root `.env`; no value is printed.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import email.utils
import logging
import time
import os
import sys
from pathlib import Path

import aiohttp
import qrcode
import qrcode.image.svg
from aiohttp import web
from livekit import api

sys.path.insert(0, str(Path(__file__).resolve().parent))

from join_link import load_env, make_link  # noqa: E402
from rooms import POLL_SECONDS, Rooms, Unreachable, log  # noqa: E402

JOIN_PORT = 8771
VOICE_PORT = 8770
NEEDED = ("APPRENTICE_VOICE_KEY", "LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")

HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "img-src data:; connect-src 'self'; base-uri 'none'; form-action 'none'"
    ),
}


# --- the two network parts -----------------------------------------------------------------

class GatewayClient:
    """The voice gateway on 127.0.0.1, with the X-Voice-Key header."""

    def __init__(self, port: int, key: str, timeout: float = 20.0):
        self.base = f"http://127.0.0.1:{port}"
        self.port = port
        self.key = key
        self.timeout = timeout
        self.session: aiohttp.ClientSession | None = None

    async def start(self) -> None:
        self.session = aiohttp.ClientSession(
            headers={"X-Voice-Key": self.key},
            timeout=aiohttp.ClientTimeout(total=self.timeout),
            trust_env=False,
        )

    async def stop(self) -> None:
        if self.session is not None:
            await self.session.close()

    async def cases(self, route: str) -> list[dict]:
        body = await self._call("GET", "/voice/cases", params={"route": route})
        cases = body.get("cases")
        return cases if isinstance(cases, list) else []

    async def log_call(self, event: dict) -> None:
        await self._call("POST", "/voice/calls", json=event)

    async def _call(self, method: str, path: str, **kwargs) -> dict:
        assert self.session is not None, "start() first"
        down = f"The voice gateway does not answer at 127.0.0.1:{self.port}."
        try:
            async with self.session.request(method, self.base + path, **kwargs) as response:
                body = await response.json(content_type=None)
                status = response.status
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            raise Unreachable(down) from exc
        if not isinstance(body, dict):
            raise Unreachable(down)
        if status != 200 or body.get("ok") is not True:
            raise Unreachable("The voice gateway says: " + str(body.get("say") or status))
        return body


class LiveKitRooms:
    """Who is in a room, and closing it, through LiveKit's server API."""

    def __init__(self, url: str, key: str, secret: str):
        self.url, self.key, self.secret = url, key, secret
        self.client: api.LiveKitAPI | None = None

    async def start(self) -> None:
        self.client = api.LiveKitAPI(self.url, self.key, self.secret)

    async def stop(self) -> None:
        if self.client is not None:
            await self.client.aclose()

    async def people(self, room: str) -> set[str] | None:
        assert self.client is not None, "start() first"
        try:
            answer = await self.client.room.list_participants(api.ListParticipantsRequest(room=room))
        except api.TwirpError as exc:
            if exc.code == "not_found":
                return None
            raise Unreachable(f"LiveKit refused to list the room ({exc.code}).") from exc
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise Unreachable("The LiveKit server does not answer.") from exc
        return {p.identity for p in answer.participants}

    async def close(self, room: str) -> None:
        assert self.client is not None, "start() first"
        try:
            await self.client.room.delete_room(api.DeleteRoomRequest(room=room))
        except api.TwirpError as exc:
            if exc.code != "not_found":
                raise Unreachable(f"LiveKit refused to close the room ({exc.code}).") from exc
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise Unreachable("The LiveKit server does not answer.") from exc


CLOCK_LEEWAY_SECONDS = 60


async def clock_offset(livekit_url: str, timeout: float = 10.0) -> float | None:
    """This computer's clock minus the LiveKit server's, in seconds, from its Date header.
    None when the server does not answer or sends no date."""
    url = livekit_url.replace("wss://", "https://", 1).replace("ws://", "http://", 1)
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
            async with session.head(url, allow_redirects=False) as response:
                date = response.headers.get("Date")
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return None
    try:
        server = email.utils.parsedate_to_datetime(date).timestamp() if date else None
    except (TypeError, ValueError):
        server = None
    return None if server is None else time.time() - server


def clock_problem(offset: float | None) -> str | None:
    """A sentence when the clock is off by more than a minute: LiveKit then refuses the join
    tokens, which are valid for 15 minutes from this computer's time."""
    if offset is None or abs(offset) <= CLOCK_LEEWAY_SECONDS:
        return None
    minutes = round(abs(offset) / 60)
    way = "behind" if offset < 0 else "ahead of"
    return (
        f"This computer's clock is {minutes} minutes {way} LiveKit's, so LiveKit refuses the "
        "join links; set the time and time zone to automatic and sync the clock."
    )


# --- the page --------------------------------------------------------------------------------

def qr_data_url(link: str) -> str:
    """The link's QR code as an SVG data URL. The lowest error correction keeps it scannable."""
    image = qrcode.make(
        link,
        image_factory=qrcode.image.svg.SvgPathImage,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        border=2,
    )
    return "data:image/svg+xml;base64," + base64.b64encode(image.to_string()).decode("ascii")


def create_app(rooms: Rooms, port: int) -> web.Application:
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    codes: dict[str, str] = {}  # room: QR data URL, for the current offer only

    @web.middleware
    async def local_only(request: web.Request, handler):
        # A page elsewhere could point a name at 127.0.0.1; only these host names may ask.
        if request.host not in allowed_hosts:
            raise web.HTTPForbidden(text="This page answers on 127.0.0.1 only.")
        response = await handler(request)
        response.headers.update(HEADERS)
        return response

    async def page(_request: web.Request) -> web.Response:
        return web.Response(text=PAGE, content_type="text/html", charset="utf-8")

    async def state(_request: web.Request) -> web.Response:
        view = rooms.view()
        for entry in view["routes"].values():
            offer = entry["offer"]
            if offer is None:
                continue
            if offer["id"] not in codes:
                codes.clear()
                codes[offer["id"]] = qr_data_url(offer["link"])
            offer["qr"] = codes[offer["id"]]
        return web.json_response(view)

    app = web.Application(middlewares=[local_only])
    app.router.add_get("/", page)
    app.router.add_get("/state", state)
    return app


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Apprentice calls</title>
<style>
 :root{color-scheme:dark}
 body{font:400 16px/1.4 "Onest",ui-sans-serif,system-ui,sans-serif;margin:0;background:#0d0d0f;color:#ededed}
 header{display:flex;justify-content:space-between;align-items:center;padding:14px 22px;background:#161618;color:#ededed;border-bottom:1px solid rgba(237,237,237,.1)}
 header h1{font-size:18px;font-weight:500;margin:0}
 button{font:inherit;padding:6px 12px;border-radius:6px;border:1px solid rgba(237,237,237,.2);background:transparent;color:#ededed;cursor:pointer}
 #sound{font-weight:500;border-radius:999px;border-color:#ededed;background:#ededed;color:#0d0d0f}
 #sound:hover:not(:disabled){background:#d4d4d4;border-color:#d4d4d4}
 #sound:disabled{opacity:.6;cursor:default}
 #problems{margin:12px 22px;color:#f87171}
 main{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:18px;padding:18px 22px}
 section{background:#161618;border:1px solid rgba(237,237,237,.1);border-radius:10px;padding:18px 20px}
 h2{margin:0 0 2px;font-size:14px;font-weight:500;text-transform:uppercase;letter-spacing:.06em;color:rgba(237,237,237,.6)}
 .count{font-size:28px;font-weight:500;margin:4px 0}
 .status{color:rgba(237,237,237,.6)}
 ul{padding-left:18px;margin:8px 0;color:#ededed}
 img{display:block;box-sizing:border-box;width:min(360px,100%);height:auto;margin:12px 0;padding:12px;background:#fff;border-radius:8px;image-rendering:pixelated}
 .offer a{font-weight:500;color:#7cb7ff}
 .ringing{outline:4px solid #fbbf24}
</style></head><body>
<header><h1>Apprentice calls</h1><button id="sound">Turn on the ring</button></header>
<div id="problems"></div>
<main>
 <section id="expert"><h2>Expert</h2><div class="count"></div><div class="status"></div><ul></ul><div class="offer"></div></section>
 <section id="submitter"><h2>Submitter</h2><div class="count"></div><div class="status"></div><ul></ul><div class="offer"></div></section>
</main>
<script>
"use strict";
let audio = null;
const shown = {expert: null, submitter: null};
document.getElementById("sound").onclick = (e) => {
  audio = audio || new AudioContext();
  audio.resume();
  e.target.textContent = "Ring is on";
  e.target.disabled = true;
};
function ring() {
  if (!audio) return;
  const t = audio.currentTime;
  for (let i = 0; i < 3; i++) {
    for (const f of [440, 480]) {
      const o = audio.createOscillator(), g = audio.createGain();
      o.frequency.value = f;
      g.gain.setValueAtTime(0.0001, t + i);
      g.gain.exponentialRampToValueAtTime(0.15, t + i + 0.05);
      g.gain.setValueAtTime(0.15, t + i + 0.55);
      g.gain.exponentialRampToValueAtTime(0.0001, t + i + 0.65);
      o.connect(g).connect(audio.destination);
      o.start(t + i); o.stop(t + i + 0.7);
    }
  }
}
function minutes(s) { const m = Math.floor(s / 60); return m + ":" + String(s % 60).padStart(2, "0"); }
function draw(route, entry) {
  const box = document.getElementById(route);
  const n = entry.count;
  box.querySelector(".count").textContent = n === 1 ? "1 invoice needs you" : n + " invoices need you";
  box.querySelector(".status").textContent = entry.status;
  const list = box.querySelector("ul");
  list.replaceChildren(...entry.cases.filter(Boolean).map((text) => {
    const li = document.createElement("li"); li.textContent = text; return li;
  }));
  const place = box.querySelector(".offer");
  const offer = entry.offer;
  if (!offer) { place.replaceChildren(); shown[route] = null; box.classList.remove("ringing"); return; }
  if (shown[route] !== offer.id) {
    shown[route] = offer.id;
    const img = document.createElement("img"); img.alt = "QR code of the join link"; img.src = offer.qr;
    const a = document.createElement("a"); a.href = offer.link; a.target = "_blank"; a.rel = "noreferrer noopener";
    a.textContent = "Open the call on this computer";
    const left = document.createElement("div"); left.className = "left";
    place.replaceChildren(img, a, left);
    box.classList.add("ringing");
    ring();
  }
  place.querySelector(".left").textContent = "The link works for " + minutes(offer.expires_in) + " more.";
}
async function poll() {
  try {
    const answer = await fetch("/state", {cache: "no-store"});
    const view = await answer.json();
    for (const route of ["expert", "submitter"]) draw(route, view.routes[route]);
    document.getElementById("problems").textContent = view.problems.join(" ");
  } catch (e) {
    document.getElementById("problems").textContent = "The join page does not answer.";
  }
  setTimeout(poll, 1500);
}
poll();
</script></body></html>
"""


# --- running it --------------------------------------------------------------------------------

def settings(environ: dict | None = None) -> dict:
    """The page's settings from the environment. Raises RuntimeError naming what is missing."""
    env = os.environ if environ is None else environ
    missing = [name for name in NEEDED if not str(env.get(name, "")).strip()]
    if missing:
        raise RuntimeError("Set " + ", ".join(missing) + " in the root .env before starting the join page.")
    values = {name: str(env[name]).strip() for name in NEEDED}
    try:
        values["VOICE_PORT"] = int(str(env.get("VOICE_PORT") or VOICE_PORT).strip())
        values["JOIN_PORT"] = int(str(env.get("JOIN_PORT") or JOIN_PORT).strip())
    except ValueError as exc:
        raise RuntimeError("VOICE_PORT and JOIN_PORT must be port numbers.") from exc
    return values


async def serve(values: dict, agent: str | None, port: int) -> None:
    gateway = GatewayClient(values["VOICE_PORT"], values["APPRENTICE_VOICE_KEY"])
    livekit = LiveKitRooms(values["LIVEKIT_URL"], values["LIVEKIT_API_KEY"], values["LIVEKIT_API_SECRET"])
    agents = {"expert": agent, "submitter": agent} if agent else None
    rooms = Rooms(gateway, livekit, make_link, agents=agents)
    runner = web.AppRunner(create_app(rooms, port), access_log=None)
    await gateway.start()
    await livekit.start()
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", port).start()
        print(f"Join page: http://127.0.0.1:{port}", flush=True)
        problem = clock_problem(await clock_offset(values["LIVEKIT_URL"]))
        if problem:
            rooms.problems["clock"] = problem
            log.warning(problem)
        while True:
            try:
                await rooms.tick()
            except Exception as exc:  # one bad step must not stop the page
                log.warning("A step of the join page failed: %s.", type(exc).__name__)
            await asyncio.sleep(POLL_SECONDS)
    finally:
        await rooms.shutdown()
        await runner.cleanup()
        await livekit.stop()
        await gateway.stop()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="The join page for voice calls, on 127.0.0.1.")
    parser.add_argument("--agent", help="dispatch this agent for both routes (a test agent)")
    parser.add_argument("--port", type=int, help=f"the page's port (default JOIN_PORT or {JOIN_PORT})")
    args = parser.parse_args(argv)
    load_env()
    try:
        values = settings()
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(2) from exc
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("aiohttp.access").disabled = True
    try:
        asyncio.run(serve(values, args.agent, args.port or values["JOIN_PORT"]))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
