"""Which open cases go into which room, and when. No network here: the gateway, LiveKit and
the link maker are passed in, so the tests need none.

The join page asks the gateway for the open cases of each route every 3 seconds. Cases of one
route that arrive close together are one batch: it is complete once no new case has come for
10 seconds, and then one room is offered for it. Only one room exists at a time. A case is
not offered again within 10 minutes of its offer. A case whose link nobody used stays on the
review page, is logged, and is not offered again while it stays open: there is no retry loop.
A room is closed once its cases are done, or once the person has left it.

Join links and tokens live in memory only. They never reach a log line or a file, and an
offer's repr leaves its link out.
"""

from __future__ import annotations

import json
import logging
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

ROUTES = ("expert", "submitter")
AGENTS = {"expert": "apprentice-expert", "submitter": "apprentice-submitter"}

POLL_SECONDS = 3.0
QUIET_SECONDS = 10.0
COOL_DOWN_SECONDS = 600.0
LINK_MINUTES = 15
CLOSE_GRACE_SECONDS = 10.0  # lets the agent say goodbye after the last case is done
DEPARTURE_SECONDS = 20  # LiveKit closes the room this long after the person left
MAX_CASES = 12  # keeps the token, and so the QR code, small enough to scan from a screen

log = logging.getLogger("apprentice.join")


class Unreachable(Exception):
    """The gateway or LiveKit did not answer. The message is one sentence for the log."""


class Gateway(Protocol):
    async def cases(self, route: str) -> list[dict]: ...

    async def log_call(self, event: dict) -> None: ...


class LiveKit(Protocol):
    async def people(self, room: str) -> set[str] | None:
        """The identities in the room, or None when there is no such room."""

    async def close(self, room: str) -> None: ...


LinkMaker = Callable[..., str]


@dataclass
class Offer:
    route: str
    room: str
    identity: str
    case_ids: tuple[str, ...]
    summaries: tuple[str, ...]
    made: float
    expires: float
    link: str = field(repr=False)
    joined: float | None = None
    done: float | None = None  # when the last of its cases was done


def room_metadata(route: str, case_ids: tuple[str, ...] | list[str]) -> str:
    """What the room and the agent's job carry: the route and the case ids, in order."""
    return json.dumps({"route": route, "cases": list(case_ids)}, separators=(",", ":"))


class Rooms:
    def __init__(
        self,
        gateway: Gateway,
        livekit: LiveKit,
        make_link: LinkMaker,
        *,
        agents: dict[str, str] | None = None,
        quiet: float = QUIET_SECONDS,
        cool_down: float = COOL_DOWN_SECONDS,
        link_minutes: int = LINK_MINUTES,
        close_grace: float = CLOSE_GRACE_SECONDS,
        max_cases: int = MAX_CASES,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.gateway = gateway
        self.livekit = livekit
        self.make_link = make_link
        self.agents = dict(agents or AGENTS)
        self.quiet = quiet
        self.cool_down = cool_down
        self.link_minutes = link_minutes
        self.close_grace = close_grace
        self.max_cases = max_cases
        self.clock = clock
        self.open: dict[str, list[dict]] = {route: [] for route in ROUTES}
        self.seen: dict[str, float] = {}  # case id: when it was first seen open
        self.last_new: dict[str, float] = {}  # route: when an offerable case last arrived
        self.offered_at: dict[str, float] = {}  # case id: when it was last offered
        self.left: set[str] = set()  # offered, nobody joined, still open
        self.offer: Offer | None = None
        self.problems: dict[str, str] = {}  # "gateway" or "livekit": the last sentence

    # --- one step -----------------------------------------------------------------------

    async def tick(self, now: float | None = None) -> None:
        """Read the open cases once, follow the current room, and offer a room if one is due."""
        now = self.clock() if now is None else now
        fresh = await self._read_cases()
        if fresh is None:
            return  # without the gateway's answer nothing is decided
        self._see(fresh, now)
        if self.offer is not None:
            await self._follow(self.offer, now)
        if self.offer is None:
            route = self.ready(now)
            if route is not None:
                self._offer(route, now)

    async def shutdown(self) -> None:
        """Close the current room, so a room left open does not use credit."""
        if self.offer is not None:
            await self._close(self.offer, "The join page stopped; room %s is closed.")

    # --- batching and cool-down ---------------------------------------------------------

    def offerable(self, case_id: str, now: float) -> bool:
        if case_id in self.left:
            return False
        if self.offer is not None and case_id in self.offer.case_ids:
            return False
        at = self.offered_at.get(case_id)
        return at is None or now - at >= self.cool_down

    def eligible(self, route: str, now: float) -> list[dict]:
        return [c for c in self.open[route] if self.offerable(c["id"], now)]

    def ready(self, now: float) -> str | None:
        """The route whose batch is complete, the one that has waited longest first."""
        best: tuple[float, int, str] | None = None
        for order, route in enumerate(ROUTES):
            cases = self.eligible(route, now)
            if not cases:
                continue
            if now - self.last_new.get(route, float("-inf")) < self.quiet:
                continue
            first = min(self.seen.get(c["id"], now) for c in cases)
            if best is None or (first, order) < best[:2]:
                best = (first, order, route)
        return None if best is None else best[2]

    def _see(self, fresh: dict[str, list[dict]], now: float) -> None:
        still_open: set[str] = set()
        for route in ROUTES:
            cases = []
            for case in fresh.get(route, []):
                case_id = str(case.get("id") or "") if isinstance(case, dict) else ""
                if not case_id:
                    continue
                cases.append(case)
                still_open.add(case_id)
                if case_id not in self.seen:
                    self.seen[case_id] = now
                    if self.offerable(case_id, now):
                        self.last_new[route] = now
            self.open[route] = cases
        for case_id in [c for c in self.seen if c not in still_open]:
            del self.seen[case_id]
        # A case that left the review page and came back is a new question.
        self.left &= still_open
        for case_id in [c for c, at in self.offered_at.items() if now - at >= self.cool_down]:
            del self.offered_at[case_id]

    # --- rooms --------------------------------------------------------------------------

    def _offer(self, route: str, now: float) -> None:
        cases = self.eligible(route, now)[: self.max_cases]
        case_ids = tuple(c["id"] for c in cases)
        room = f"apprentice-{route}-{secrets.token_hex(3)}"
        identity = route
        try:
            link = self.make_link(
                room,
                identity,
                self.agents[route],
                self.link_minutes,
                metadata=room_metadata(route, case_ids),
                departure_timeout=DEPARTURE_SECONDS,
            )
        except RuntimeError as exc:
            self._problem("livekit", str(exc))
            return
        for case_id in case_ids:
            self.offered_at[case_id] = now
        self.offer = Offer(
            route=route,
            room=room,
            identity=identity,
            case_ids=case_ids,
            summaries=tuple(str(c.get("summary") or "") for c in cases),
            made=now,
            expires=now + self.link_minutes * 60,
            link=link,
        )
        log.info(
            "Offered room %s to the %s for %d case(s): %s.",
            room, route, len(case_ids), ", ".join(case_ids),
        )

    async def _follow(self, offer: Offer, now: float) -> None:
        open_ids = {c["id"] for c in self.open[offer.route]}
        remaining = [c for c in offer.case_ids if c in open_ids]
        try:
            people = await self.livekit.people(offer.room)
        except Unreachable as exc:
            self._problem("livekit", str(exc))
            return
        self._fine("livekit")
        present = people is not None and offer.identity in people

        if offer.joined is None:
            if present:
                offer.joined = now
                log.info("Someone joined room %s.", offer.room)
            elif not remaining:
                await self._close(offer, "The cases of room %s were done elsewhere; the offer is withdrawn.")
                return
            elif now >= offer.expires:
                self.left.update(remaining)
                log.info(
                    "Nobody joined room %s; its %d case(s) stay on the review page: %s.",
                    offer.room, len(remaining), ", ".join(remaining),
                )
                await self._log_unjoined(offer, remaining)
                await self._close(offer, "Room %s is closed; its link has expired.")
                return
            else:
                return

        if not remaining:
            if offer.done is None:
                offer.done = now
                log.info("The cases of room %s are done.", offer.room)
            if not present or now - offer.done >= self.close_grace:
                await self._close(offer, "Room %s is closed; its cases are done.")
            return
        if not present:
            log.info(
                "The person left room %s with %d case(s) still open: %s.",
                offer.room, len(remaining), ", ".join(remaining),
            )
            await self._close(offer, "Room %s is closed.")

    async def _close(self, offer: Offer, sentence: str) -> None:
        self.offer = None
        try:
            await self.livekit.close(offer.room)
        except Unreachable as exc:
            self._problem("livekit", str(exc))
        log.info(sentence, offer.room)

    async def _log_unjoined(self, offer: Offer, remaining: list[str]) -> None:
        event = {
            "event": "end",
            "session": offer.room,
            "route": offer.route,
            "cases": list(remaining),
            "reason": "nobody joined",
        }
        try:
            await self.gateway.log_call(event)
        except Unreachable as exc:
            self._problem("gateway", str(exc))

    # --- the gateway ----------------------------------------------------------------------

    async def _read_cases(self) -> dict[str, list[dict]] | None:
        fresh: dict[str, list[dict]] = {}
        for route in ROUTES:
            try:
                fresh[route] = list(await self.gateway.cases(route))
            except Unreachable as exc:
                self._problem("gateway", str(exc))
                return None
        self._fine("gateway")
        return fresh

    def _problem(self, part: str, sentence: str) -> None:
        if self.problems.get(part) != sentence:
            log.warning(sentence)
        self.problems[part] = sentence

    def _fine(self, part: str) -> None:
        if self.problems.pop(part, None) is not None:
            log.info("The %s answers again.", "voice gateway" if part == "gateway" else "LiveKit server")

    # --- what the page shows ------------------------------------------------------------

    def view(self, now: float | None = None) -> dict[str, Any]:
        """The join page's state. The only place a link leaves this object."""
        now = self.clock() if now is None else now
        routes: dict[str, Any] = {}
        for route in ROUTES:
            offer = self.offer if self.offer is not None and self.offer.route == route else None
            entry: dict[str, Any] = {"offer": None}
            if offer is not None:
                entry["count"] = len(offer.case_ids)
                entry["cases"] = list(offer.summaries)
                if offer.joined is None:
                    entry["status"] = "Scan the code with your phone to join the call."
                    entry["offer"] = {
                        "id": offer.room,
                        "link": offer.link,
                        "expires_in": max(0, int(offer.expires - now)),
                    }
                else:
                    entry["status"] = "In a call now."
            else:
                cases = self.open[route]
                entry["count"] = len(cases)
                entry["cases"] = [str(c.get("summary") or "") for c in cases[: self.max_cases]]
                entry["status"] = self._waiting(route, now)
            routes[route] = entry
        return {"routes": routes, "problems": list(self.problems.values())}

    def _waiting(self, route: str, now: float) -> str:
        if not self.open[route]:
            return "Nothing needs you."
        if not self.eligible(route, now):
            return "Offered a short while ago; they wait on the review page."
        if now - self.last_new.get(route, float("-inf")) < self.quiet:
            return "New cases are still coming in."
        if self.offer is not None:
            return "Waiting for the current call to end."
        return "A call is being set up."
