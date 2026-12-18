"""The join page and its two network parts, tested on 127.0.0.1 with fakes: no LiveKit, no
gateway, no internet."""

from __future__ import annotations

import asyncio
import base64
import logging
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from livekit import api

sys.path.insert(0, str(Path(__file__).resolve().parent))

import join_page  # noqa: E402
from join_link import make_link  # noqa: E402
from rooms import Rooms, Unreachable  # noqa: E402
from test_rooms import FakeGateway, FakeLiveKit, livekit_settings  # noqa: E402,F401

KEY = "test-voice-key"


def offered_rooms() -> Rooms:
    gateway = FakeGateway()
    rooms = Rooms(gateway, FakeLiveKit(), make_link, clock=lambda: 10.0)
    gateway.add("expert", "a1", "a2")
    asyncio.run(rooms.tick(0))
    asyncio.run(rooms.tick(10))
    assert rooms.offer is not None
    return rooms


async def _page(rooms: Rooms, host: str | None = None, path: str = "/"):
    app = join_page.create_app(rooms, 8771)
    async with TestClient(TestServer(app)) as client:
        headers = {"Host": host or "127.0.0.1:8771"}
        response = await client.get(path, headers=headers)
        text = await response.text()
        return response.status, dict(response.headers), text


def test_page_and_state(caplog):
    rooms = offered_rooms()
    with caplog.at_level(logging.DEBUG):
        status, headers, html = asyncio.run(_page(rooms))
        assert status == 200 and "Apprentice calls" in html and "AudioContext" in html
        assert headers["Cache-Control"] == "no-store"
        assert headers["Referrer-Policy"] == "no-referrer"
        status, headers, body = asyncio.run(_page(rooms, path="/state"))
    assert status == 200 and headers["Cache-Control"] == "no-store"
    import json

    view = json.loads(body)
    expert = view["routes"]["expert"]
    assert expert["count"] == 2 and expert["cases"] == ["Invoice a1", "Invoice a2"]
    assert expert["offer"]["link"] == rooms.offer.link
    assert expert["offer"]["expires_in"] == 15 * 60
    assert expert["offer"]["qr"].startswith("data:image/svg+xml;base64,")
    svg = base64.b64decode(expert["offer"]["qr"].split(",", 1)[1])
    assert svg.startswith(b"<svg")
    assert view["routes"]["submitter"] == {
        "offer": None, "count": 0, "cases": [], "status": "Nothing needs you."
    }
    token = parse_qs(urlparse(rooms.offer.link).query)["token"][0]
    for record in caplog.records:
        assert token not in record.getMessage()


@pytest.mark.parametrize("host", ["evil.example:8771", "127.0.0.1:9999", "192.168.1.5:8771"])
def test_other_host_names_are_refused(host):
    status, _, text = asyncio.run(_page(offered_rooms(), host=host, path="/state"))
    assert status == 403 and "meet.livekit.io" not in text


def test_localhost_is_allowed():
    status, _, _ = asyncio.run(_page(offered_rooms(), host="localhost:8771", path="/state"))
    assert status == 200


def test_qr_code_holds_a_long_link():
    link = "https://meet.livekit.io/custom?token=" + "x" * 1100
    assert join_page.qr_data_url(link).startswith("data:image/svg+xml;base64,")


# --- settings -------------------------------------------------------------------------------

def test_settings_name_what_is_missing():
    with pytest.raises(RuntimeError, match="APPRENTICE_VOICE_KEY, LIVEKIT_API_SECRET"):
        join_page.settings({"LIVEKIT_URL": "x", "LIVEKIT_API_KEY": "y", "LIVEKIT_API_SECRET": " "})


def test_settings_defaults_and_ports():
    env = {name: "v" for name in join_page.NEEDED}
    values = join_page.settings(env)
    assert values["VOICE_PORT"] == 8770 and values["JOIN_PORT"] == 8771
    values = join_page.settings({**env, "VOICE_PORT": "9001", "JOIN_PORT": "9002"})
    assert values["VOICE_PORT"] == 9001 and values["JOIN_PORT"] == 9002
    with pytest.raises(RuntimeError, match="port numbers"):
        join_page.settings({**env, "VOICE_PORT": "eighty"})


def test_main_refuses_without_settings(monkeypatch, capsys):
    monkeypatch.setattr(join_page, "load_env", lambda: None)
    for name in join_page.NEEDED:
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(SystemExit) as stop:
        join_page.main([])
    assert stop.value.code == 2
    assert "APPRENTICE_VOICE_KEY" in capsys.readouterr().err


# --- the gateway client, against a fake gateway on 127.0.0.1 --------------------------------

def _fake_gateway(seen: list) -> web.Application:
    async def cases(request: web.Request):
        seen.append(("cases", request.headers.get("X-Voice-Key"), request.query.get("route")))
        if request.headers.get("X-Voice-Key") != KEY:
            return web.json_response({"ok": False, "say": "The voice key is missing."}, status=401)
        if request.query.get("route") == "submitter":
            return web.json_response(
                {"ok": False, "say": "The service is not running."}, status=503
            )
        return web.json_response({"ok": True, "say": "1 case.", "cases": [{"id": "a1"}]})

    async def calls(request: web.Request):
        seen.append(("calls", request.headers.get("X-Voice-Key"), await request.json()))
        return web.json_response({"ok": True, "say": "The call is logged as ended."})

    app = web.Application()
    app.router.add_get("/voice/cases", cases)
    app.router.add_post("/voice/calls", calls)
    return app


def test_gateway_client():
    seen: list = []

    async def go():
        async with TestServer(_fake_gateway(seen)) as server:
            client = join_page.GatewayClient(server.port, KEY)
            await client.start()
            try:
                assert await client.cases("expert") == [{"id": "a1"}]
                with pytest.raises(Unreachable, match="The voice gateway says: The service is not running."):
                    await client.cases("submitter")
                await client.log_call({"event": "end", "session": "r"})
                wrong = join_page.GatewayClient(server.port, "wrong")
                await wrong.start()
                with pytest.raises(Unreachable, match="voice key is missing"):
                    await wrong.cases("expert")
                await wrong.stop()
            finally:
                await client.stop()

    asyncio.run(go())
    assert seen[0] == ("cases", KEY, "expert")
    assert ("calls", KEY, {"event": "end", "session": "r"}) in seen


def test_gateway_client_when_nothing_listens():
    async def go():
        client = join_page.GatewayClient(1, KEY, timeout=2)
        await client.start()
        try:
            with pytest.raises(Unreachable, match="does not answer at 127.0.0.1:1"):
                await client.cases("expert")
        finally:
            await client.stop()

    asyncio.run(go())


# --- the LiveKit part, with a fake server API ---------------------------------------------------

class _FakeRoomService:
    def __init__(self, error: str | None = None):
        self.error = error
        self.deleted: list[str] = []

    async def list_participants(self, request):
        if self.error:
            raise api.TwirpError(self.error, "x", status=404)
        return api.ListParticipantsResponse(
            participants=[api.ParticipantInfo(identity="expert"), api.ParticipantInfo(identity="agent-1")]
        )

    async def delete_room(self, request):
        if self.error:
            raise api.TwirpError(self.error, "x", status=404)
        self.deleted.append(request.room)


def _livekit(error: str | None = None) -> join_page.LiveKitRooms:
    rooms = join_page.LiveKitRooms("wss://example.test", "k", "s")
    rooms.client = type("Client", (), {"room": _FakeRoomService(error)})()
    return rooms


def test_livekit_people_and_close():
    rooms = _livekit()
    assert asyncio.run(rooms.people("r")) == {"expert", "agent-1"}
    asyncio.run(rooms.close("r"))
    assert rooms.client.room.deleted == ["r"]


def test_livekit_missing_room_is_none_and_closing_it_is_fine():
    rooms = _livekit("not_found")
    assert asyncio.run(rooms.people("r")) is None
    asyncio.run(rooms.close("r"))


def test_livekit_refusal_is_unreachable():
    rooms = _livekit("unauthenticated")
    with pytest.raises(Unreachable, match="unauthenticated"):
        asyncio.run(rooms.people("r"))
    with pytest.raises(Unreachable, match="unauthenticated"):
        asyncio.run(rooms.close("r"))


# --- the clock check --------------------------------------------------------------------------

def test_clock_problem_sentence():
    assert join_page.clock_problem(None) is None
    assert join_page.clock_problem(-59) is None and join_page.clock_problem(59) is None
    behind = join_page.clock_problem(-3600)
    assert behind.startswith("This computer's clock is 60 minutes behind LiveKit's")
    assert "ahead of LiveKit's" in join_page.clock_problem(600)


def _dated(offset: float) -> web.Application:
    import email.utils
    import time

    async def head(_request):
        return web.Response(headers={"Date": email.utils.formatdate(time.time() - offset, usegmt=True)})

    app = web.Application()
    app.router.add_route("HEAD", "/", head)
    return app


@pytest.mark.parametrize("offset", [-3600, 0, 900])
def test_clock_offset_reads_the_server_date(offset):
    async def go():
        async with TestServer(_dated(offset)) as server:
            return await join_page.clock_offset(f"ws://127.0.0.1:{server.port}")

    assert abs(asyncio.run(go()) - offset) < 3


def test_clock_offset_without_a_server():
    assert asyncio.run(join_page.clock_offset("ws://127.0.0.1:1", timeout=2)) is None
