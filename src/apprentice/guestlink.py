"""One command to the Windows worker at a time.

The worker long-polls. Callers wait for their own turn, then for that one command.
"""

from __future__ import annotations

import asyncio
import secrets
import time
from collections.abc import Callable

# Clock starts once the command is queued, not while a caller waits for the lock.
_TIMEOUTS = {
    "ping": 10,
    "put_file": 20,
    "launch_app": 30,
    "record_start": 30,
    "inspect": 30,
    "screenshot": 30,
    "record_stop": 40,
    "run_script": 120,
    "update": 120,
}


class GuestError(Exception):
    """The worker refused, failed, or did not answer in time."""


def command_timeout(kind: str, args: dict | None = None) -> float:
    """Seconds to wait after the command is queued."""
    payload = args or {}
    if kind == "record_stop" and payload.get("cancelled"):
        return 30
    if kind == "exec":
        given = payload.get("timeout")
        if given is None or given == "":
            return 120
        return float(given)
    return float(_TIMEOUTS.get(kind, 60))


def _seconds(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.3f}".rstrip("0").rstrip(".")


class GuestLink:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._cond = asyncio.Condition()
        self._queue: list[str] = []
        self._cmds: dict[str, dict] = {}
        self._waiters: dict[str, asyncio.Future] = {}
        self._inflight: str | None = None
        self._out = 0
        self._last_seen: float | None = None
        self._boot: str | None = None
        self.info: dict | None = None
        # The orchestrator forgets which scripts the guest already has.
        self.on_boot: Callable[[], None] | None = None

    @property
    def boot(self) -> str | None:
        return self._boot

    @property
    def connected(self) -> bool:
        """Seen in the last 35 seconds, or busy with a command it already took."""
        if self._inflight:
            return True
        if self._last_seen is None:
            return False
        return (time.monotonic() - self._last_seen) < 35

    @property
    def in_flight(self) -> int:
        return self._out

    def seen(self, boot: str | None) -> None:
        """Remember that the worker just spoke.

        An empty boot id does not count as a restart. The first non-empty boot id,
        and any later change of it, clears cached worker info and runs `on_boot`.
        """
        self._last_seen = time.monotonic()
        if not boot:
            return
        if boot == self._boot:
            return
        self._boot = boot
        self.info = None
        if self.on_boot is not None:
            self.on_boot()

    async def call(self, kind: str, args: dict | None = None, timeout: float | None = None) -> dict:
        if not self.connected:
            raise GuestError(_not_connected())
        payload = dict(args or {})
        limit = command_timeout(kind, payload) if timeout is None else float(timeout)
        async with self._lock:
            if not self.connected:
                raise GuestError(_not_connected())
            loop = asyncio.get_running_loop()
            cid = secrets.token_hex(6)
            future: asyncio.Future = loop.create_future()
            command = {"id": cid, "type": kind, "args": payload}
            async with self._cond:
                self._waiters[cid] = future
                self._cmds[cid] = command
                self._queue.append(cid)
                self._cond.notify()
            try:
                return await asyncio.wait_for(future, limit)
            except TimeoutError:
                async with self._cond:
                    self._waiters.pop(cid, None)
                    self._cmds.pop(cid, None)
                    self._queue = [item for item in self._queue if item != cid]
                    if self._inflight == cid:
                        self._inflight = None
                        self._out = max(0, self._out - 1)
                raise GuestError(
                    f"The Windows worker did not answer '{kind}' within {_seconds(limit)} s."
                ) from None

    async def poll(self, wait: float, boot: str = "") -> dict | None:
        """Next command, or None when `wait` seconds pass with nothing to hand out.

        Marks the worker seen when the request arrives and again when the hold ends.
        A command whose caller already gave up is never handed out.
        """
        self.seen(boot)
        try:
            return await self._take(wait)
        finally:
            self.seen(boot)

    async def _take(self, wait: float) -> dict | None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.0, wait)
        async with self._cond:
            while True:
                command = self._pull()
                if command is not None:
                    self._inflight = command["id"]
                    self._out += 1
                    return command
                remaining = deadline - loop.time()
                if remaining <= 0:
                    return None
                try:
                    await asyncio.wait_for(self._cond.wait(), remaining)
                except TimeoutError:
                    return None

    def _pull(self) -> dict | None:
        while self._queue:
            cid = self._queue.pop(0)
            future = self._waiters.get(cid)
            if future is None or future.done():
                self._cmds.pop(cid, None)
                self._waiters.pop(cid, None)
                continue
            return self._cmds[cid]
        return None

    async def resolve(self, body: dict) -> None:
        """Finish the command with this result. An unknown or abandoned id is dropped.

        `ok` true with no result gives the caller {}. `ok` false with no error text
        gives "guest command failed".
        """
        self.seen("")
        cid = str(body.get("id") or "")
        async with self._cond:
            future = self._waiters.pop(cid, None)
            self._cmds.pop(cid, None)
            if self._inflight == cid:
                self._inflight = None
                self._out = max(0, self._out - 1)
        if future is None or future.done():
            return
        if body.get("ok") is True:
            result = body.get("result")
            future.set_result({} if result is None else result)
            return
        text = body.get("error") or "guest command failed"
        future.set_exception(GuestError(str(text)))


def _not_connected() -> str:
    return (
        "The Windows worker is not connected. "
        "Start C:\\apprentice\\start-worker.cmd (first time: apprentice guest pair)."
    )
