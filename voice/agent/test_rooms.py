"""Batching, the cool-down, one room at a time, and the room's token. No network: the gateway
and LiveKit are fakes, the clock is passed in, and links come from `make_link` with stand-in
LiveKit settings."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from join_link import make_link  # noqa: E402
from rooms import (  # noqa: E402
    CLOSE_GRACE_SECONDS,
    COOL_DOWN_SECONDS,
    LINK_MINUTES,
    QUIET_SECONDS,
    Rooms,
    Unreachable,
    room_metadata,
)

LIVEKIT_URL = "wss" + "://example.test"
API_KEY = "devkey"
API_SECRET = "test-secret-test-secret-test-secret"
EXPIRY = LINK_MINUTES * 60


class FakeGateway:
    def __init__(self):
        self.open: dict[str, list[str]] = {"expert": [], "submitter": []}
        self.down = False
        self.logged: list[dict] = []

    def add(self, route: str, *case_ids: str) -> None:
        self.open[route].extend(case_ids)

    def done(self, *case_ids: str) -> None:
        for route in self.open:
            self.open[route] = [c for c in self.open[route] if c not in case_ids]

    async def cases(self, route: str) -> list[dict]:
        if self.down:
            raise Unreachable("The voice gateway does not answer at 127.0.0.1:8770.")
        return [{"id": c, "route": route, "summary": f"Invoice {c}"} for c in self.open[route]]

    async def log_call(self, event: dict) -> None:
        self.logged.append(event)


class FakeLiveKit:
    def __init__(self):
        self.rooms: dict[str, set[str]] = {}
        self.closed: list[str] = []

    def join(self, room: str, identity: str) -> None:
        self.rooms.setdefault(room, {"agent"}).add(identity)

    def leave(self, room: str, identity: str) -> None:
        self.rooms.get(room, set()).discard(identity)

    async def people(self, room: str) -> set[str] | None:
        return set(self.rooms[room]) if room in self.rooms else None

    async def close(self, room: str) -> None:
        self.rooms.pop(room, None)
        self.closed.append(room)


@pytest.fixture(autouse=True)
def livekit_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIVEKIT_URL", LIVEKIT_URL)
    monkeypatch.setenv("LIVEKIT_API_KEY", API_KEY)
    monkeypatch.setenv("LIVEKIT_API_SECRET", API_SECRET)


@pytest.fixture
def world():
    gateway, livekit = FakeGateway(), FakeLiveKit()
    rooms = Rooms(gateway, livekit, make_link)
    return gateway, livekit, rooms


def tick(rooms: Rooms, now: float) -> None:
    asyncio.run(rooms.tick(now))


def run_until(rooms: Rooms, start: float, end: float, step: float = 3.0) -> None:
    t = start
    while t <= end:
        tick(rooms, t)
        t += step


def claims(link: str) -> dict:
    token = parse_qs(urlparse(link).query)["token"][0]
    part = token.split(".")[1]
    part += "=" * (-len(part) % 4)
    return json.loads(base64.urlsafe_b64decode(part))


# --- batching ----------------------------------------------------------------------------------

def test_a_batch_waits_for_ten_quiet_seconds(world):
    gateway, _, rooms = world
    gateway.add("expert", "a1")
    tick(rooms, 0)
    gateway.add("expert", "a2")
    tick(rooms, 3)
    tick(rooms, 12.9)
    assert rooms.offer is None
    tick(rooms, 13)
    assert rooms.offer is not None
    assert rooms.offer.case_ids == ("a1", "a2")


def test_a_trickle_keeps_the_batch_open(world):
    gateway, _, rooms = world
    for i, t in enumerate(range(0, 30, 3)):
        gateway.add("expert", f"c{i}")
        tick(rooms, t)
        assert rooms.offer is None
    tick(rooms, 27 + QUIET_SECONDS)
    assert len(rooms.offer.case_ids) == 10


def test_a_csv_batch_is_one_call_per_route_one_room_at_a_time(world):
    gateway, livekit, rooms = world
    gateway.add("expert", "e1", "e2", "e3")
    tick(rooms, 0)
    gateway.add("submitter", "s1", "s2")
    tick(rooms, 1)
    run_until(rooms, 4, 40)
    first = rooms.offer
    assert first.route == "expert" and first.case_ids == ("e1", "e2", "e3")
    view = rooms.view(40)["routes"]
    assert view["submitter"]["status"] == "Waiting for the current call to end."
    assert view["submitter"]["offer"] is None

    livekit.join(first.room, "expert")
    tick(rooms, 43)
    gateway.done("e1", "e2", "e3")
    tick(rooms, 46)
    assert rooms.offer is first  # the agent may say goodbye
    tick(rooms, 46 + CLOSE_GRACE_SECONDS)
    assert first.room in livekit.closed
    assert rooms.offer.route == "submitter"
    assert rooms.offer.case_ids == ("s1", "s2")


def test_the_route_that_waited_longest_goes_first(world):
    gateway, _, rooms = world
    gateway.add("submitter", "s1")
    tick(rooms, 0)
    gateway.add("expert", "e1")
    tick(rooms, 5)
    tick(rooms, 20)
    assert rooms.offer.route == "submitter"


def test_a_room_takes_at_most_twelve_cases(world):
    gateway, livekit, rooms = world
    gateway.add("expert", *[f"c{i:02d}" for i in range(15)])
    tick(rooms, 0)
    tick(rooms, 10)
    first = rooms.offer
    assert len(first.case_ids) == 12
    livekit.join(first.room, "expert")
    tick(rooms, 13)
    gateway.done(*first.case_ids)
    tick(rooms, 16)
    tick(rooms, 30)
    assert rooms.offer.case_ids == ("c12", "c13", "c14")


def test_nothing_is_decided_while_the_gateway_is_down(world, caplog):
    gateway, _, rooms = world
    gateway.add("expert", "a1")
    gateway.down = True
    with caplog.at_level(logging.INFO, logger="apprentice.join"):
        run_until(rooms, 0, 30)
        assert rooms.offer is None
        assert [r.levelname for r in caplog.records].count("WARNING") == 1  # said once
        assert rooms.view(30)["problems"] == ["The voice gateway does not answer at 127.0.0.1:8770."]
        gateway.down = False
        tick(rooms, 33)
    assert "The voice gateway answers again." in caplog.messages
    assert rooms.view(33)["problems"] == []


# --- the cool-down and nobody joining ----------------------------------------------------------

def test_a_case_is_not_offered_again_within_ten_minutes(world):
    gateway, livekit, rooms = world
    gateway.add("expert", "a1", "a2")
    tick(rooms, 0)
    tick(rooms, 10)
    first = rooms.offer
    livekit.join(first.room, "expert")
    tick(rooms, 13)
    gateway.done("a1")
    livekit.leave(first.room, "expert")  # hung up with a2 still open
    tick(rooms, 60)
    assert rooms.offer is None and first.room in livekit.closed
    run_until(rooms, 63, 10 + COOL_DOWN_SECONDS - 1)
    assert rooms.offer is None
    assert rooms.view(300)["routes"]["expert"]["status"].startswith("Offered a short while ago")
    tick(rooms, 10 + COOL_DOWN_SECONDS)
    assert rooms.offer is not None and rooms.offer.case_ids == ("a2",)


def test_a_new_case_during_a_call_waits_for_its_own_room(world):
    gateway, livekit, rooms = world
    gateway.add("expert", "a1")
    tick(rooms, 0)
    tick(rooms, 10)
    first = rooms.offer
    livekit.join(first.room, "expert")
    tick(rooms, 13)
    gateway.add("expert", "b1")
    run_until(rooms, 16, 40)
    assert rooms.offer is first  # one room at a time, and a room's cases are fixed
    livekit.leave(first.room, "expert")
    tick(rooms, 43)
    assert rooms.offer.case_ids == ("b1",)  # a1 is cooling down


def test_nobody_joining_is_logged_once_and_never_retried(world, caplog):
    gateway, livekit, rooms = world
    gateway.add("expert", "a1", "a2")
    tick(rooms, 0)
    with caplog.at_level(logging.INFO, logger="apprentice.join"):
        tick(rooms, 10)
        room = rooms.offer.room
        tick(rooms, 10 + EXPIRY - 1)
        assert rooms.offer is not None
        tick(rooms, 10 + EXPIRY)
    assert rooms.offer is None
    assert gateway.logged == [{
        "event": "end", "session": room, "route": "expert",
        "cases": ["a1", "a2"], "reason": "nobody joined",
    }]
    assert any("Nobody joined room " + room in m for m in caplog.messages)
    assert room in livekit.closed
    # The cases stay on the review page: no offer, however long they stay open.
    run_until(rooms, 10 + EXPIRY + 3, 10 + EXPIRY + 3 * COOL_DOWN_SECONDS, step=30)
    assert rooms.offer is None and len(gateway.logged) == 1
    # Once a case left the review page and came back, it is a new question.
    gateway.done("a1")
    tick(rooms, 5000)
    gateway.add("expert", "a1")
    tick(rooms, 5003)
    tick(rooms, 5013)
    assert rooms.offer.case_ids == ("a1",)


def test_cases_done_elsewhere_withdraw_the_offer(world):
    gateway, livekit, rooms = world
    gateway.add("submitter", "s1")
    tick(rooms, 0)
    tick(rooms, 10)
    room = rooms.offer.room
    gateway.done("s1")
    tick(rooms, 13)
    assert rooms.offer is None and room in livekit.closed and gateway.logged == []


def test_a_room_closes_at_once_when_the_person_left_after_the_last_case(world):
    gateway, livekit, rooms = world
    gateway.add("expert", "a1")
    tick(rooms, 0)
    tick(rooms, 10)
    room = rooms.offer.room
    livekit.join(room, "expert")
    tick(rooms, 13)
    gateway.done("a1")
    livekit.leave(room, "expert")
    tick(rooms, 16)
    assert rooms.offer is None and room in livekit.closed


def test_stopping_closes_the_open_room(world):
    gateway, livekit, rooms = world
    gateway.add("expert", "a1")
    tick(rooms, 0)
    tick(rooms, 10)
    room = rooms.offer.room
    asyncio.run(rooms.shutdown())
    assert room in livekit.closed and rooms.offer is None


# --- the token ---------------------------------------------------------------------------------

@pytest.mark.parametrize("route, agent", [("expert", "apprentice-expert"), ("submitter", "apprentice-submitter")])
def test_token_claims(world, route, agent):
    gateway, _, rooms = world
    gateway.add(route, "0a1b2c3d4e", "5f6a7b8c9d")
    tick(rooms, 0)
    tick(rooms, 10)
    offer = rooms.offer
    parsed = urlparse(offer.link)
    assert (parsed.scheme, parsed.netloc, parsed.path) == ("https", "meet.livekit.io", "/custom")
    assert parse_qs(parsed.query)["liveKitUrl"] == [LIVEKIT_URL]
    c = claims(offer.link)
    assert offer.room.startswith(f"apprentice-{route}-")
    assert c["video"]["roomJoin"] is True and c["video"]["room"] == offer.room
    assert c["sub"] == route and c["iss"] == API_KEY
    assert c["exp"] - c["nbf"] == EXPIRY
    metadata = room_metadata(route, ["0a1b2c3d4e", "5f6a7b8c9d"])
    assert json.loads(metadata) == {"route": route, "cases": ["0a1b2c3d4e", "5f6a7b8c9d"]}
    assert c["roomConfig"]["metadata"] == metadata
    assert c["roomConfig"]["agents"] == [{"agentName": agent, "metadata": metadata}]
    assert c["roomConfig"]["departureTimeout"] == 20
    assert offer.expires - offer.made == EXPIRY


def test_a_test_agent_can_take_both_routes():
    gateway, livekit = FakeGateway(), FakeLiveKit()
    agents = {"expert": "apprentice-spike", "submitter": "apprentice-spike"}
    rooms = Rooms(gateway, livekit, make_link, agents=agents)
    gateway.add("submitter", "s1")
    tick(rooms, 0)
    tick(rooms, 10)
    assert claims(rooms.offer.link)["roomConfig"]["agents"][0]["agentName"] == "apprentice-spike"


def test_missing_livekit_settings_offer_nothing(world, monkeypatch, caplog):
    gateway, _, rooms = world
    monkeypatch.delenv("LIVEKIT_API_SECRET")
    gateway.add("expert", "a1")
    with caplog.at_level(logging.INFO, logger="apprentice.join"):
        tick(rooms, 0)
        tick(rooms, 10)
    assert rooms.offer is None
    assert "LIVEKIT_API_SECRET" in rooms.view(10)["problems"][0]
    assert "a1" not in rooms.offered_at  # it is offered once the settings are there


# --- no link in a log --------------------------------------------------------------------------

def test_no_link_or_token_reaches_a_log(world, caplog, capsys):
    gateway, livekit, rooms = world
    links: list[str] = []
    with caplog.at_level(logging.DEBUG):
        gateway.add("expert", "a1")
        gateway.add("submitter", "s1")
        tick(rooms, 0)
        tick(rooms, 10)
        links.append(rooms.offer.link)
        rooms.view(11)
        repr(rooms.offer), str(rooms.offer)
        livekit.join(rooms.offer.room, "expert")
        tick(rooms, 13)
        gateway.done("a1")
        tick(rooms, 16)
        tick(rooms, 30)
        links.append(rooms.offer.link)
        tick(rooms, 30 + EXPIRY)  # nobody joins the second room
    assert len(links) == 2
    secrets = [p for link in links for p in (link, parse_qs(urlparse(link).query)["token"][0])]
    out = capsys.readouterr()
    written = [r.getMessage() for r in caplog.records] + [out.out, out.err]
    written += [json.dumps(e) for e in gateway.logged]
    assert caplog.records, "the cycle logs what it does"
    for secret in secrets:
        for text in written:
            assert secret not in text


def test_an_offer_repr_leaves_the_link_out(world):
    gateway, _, rooms = world
    gateway.add("expert", "a1")
    tick(rooms, 0)
    tick(rooms, 10)
    token = parse_qs(urlparse(rooms.offer.link).query)["token"][0]
    assert token not in repr(rooms.offer)
    assert "meet.livekit.io" not in repr(rooms.offer)
