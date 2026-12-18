"""A worker that speaks HTTP, for tests. It never touches a real machine."""

from __future__ import annotations

import json
import threading
import time

import httpx
import uvicorn
from fastapi import FastAPI


class FakeGuest:
    """Polls the host and posts results, and counts how many commands are out at once."""

    def __init__(self, base: str, token: str):
        self.base = base.rstrip("/")
        self.headers = {"X-Apprentice-Token": token}
        self.client = httpx.Client(timeout=30, trust_env=False)
        self._open: set[str] = set()
        self.max_out = 0
        self.last_body = b""

    def close(self) -> None:
        self.client.close()

    def poll(self, wait: float = 1, boot: str = "boot") -> dict | None:
        response = self.client.get(
            f"{self.base}/guest/poll",
            params={"wait": wait, "boot": boot},
            headers=self.headers,
        )
        response.raise_for_status()
        if response.status_code == 204 or not response.content:
            return None
        self.last_body = response.content
        # The host promised ASCII, even when an argument is not.
        response.content.decode("ascii")
        command = response.json()
        self._open.add(command["id"])
        self.max_out = max(self.max_out, len(self._open))
        return command

    def result(
        self,
        command_id: str,
        ok: bool = True,
        result: dict | None = None,
        error: str | None = None,
        bom: bool = False,
    ) -> httpx.Response:
        body: dict = {"id": command_id, "ok": ok}
        if result is not None:
            body["result"] = result
        if error is not None:
            body["error"] = error
        raw = json.dumps(body).encode("utf-8")
        if bom:
            raw = b"\xef\xbb\xbf" + raw
        response = self.client.post(
            f"{self.base}/guest/result",
            content=raw,
            headers={**self.headers, "Content-Type": "application/json"},
        )
        self._open.discard(command_id)
        return response


class _Server(uvicorn.Server):
    def install_signal_handlers(self) -> None:
        return None


def serve_in_thread(app: FastAPI, port: int) -> _Server:
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", access_log=False)
    server = _Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("The test server did not start.")
        time.sleep(0.01)
    server._thread = thread  # type: ignore[attr-defined]
    return server


def stop_server(server: _Server) -> None:
    server.should_exit = True
    thread = getattr(server, "_thread", None)
    if thread is not None:
        thread.join(timeout=5)


def free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]
