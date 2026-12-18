"""apprentice serve, and the guest pair and status commands."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from dataclasses import replace

from apprentice.api import create_app
from apprentice.config import guest_token, load_settings


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="apprentice")
    sub = parser.add_subparsers(dest="command", required=True)

    serve_parser = sub.add_parser("serve", help="start the host service")
    serve_parser.add_argument("--port", type=int)

    guest = sub.add_parser("guest", help="talk to the Windows worker through the service")
    guest_sub = guest.add_subparsers(dest="guest_command", required=True)
    guest_sub.add_parser("pair", help="open pairing and print the PowerShell line")
    guest_sub.add_parser("status", help="say whether the worker is connected")

    args = parser.parse_args(argv)
    if args.command == "serve":
        serve(args.port)
        return
    if args.guest_command == "pair":
        raise SystemExit(guest_pair())
    raise SystemExit(guest_status())


def serve(port: int | None = None) -> None:
    import uvicorn

    settings = load_settings()
    if port is not None:
        settings = replace(settings, port=port)
    uvicorn.run(
        create_app(settings),
        host="0.0.0.0",
        port=settings.port,
        log_level="warning",
    )


def guest_pair() -> int:
    settings = load_settings()
    token = guest_token(settings)
    status, body = _request(
        "POST",
        f"http://127.0.0.1:{settings.port}/guest/dev/pairing",
        token=token,
        payload={},
    )
    if status is None:
        _down(settings.port)
        return 1
    if status >= 400:
        print(f"{status}: {body}", file=sys.stderr)
        return 1
    granted = json.loads(body)["minutes"]
    state_status, state_body = _request("GET", f"http://127.0.0.1:{settings.port}/api/state")
    addresses: list[str] = []
    if state_status == 200:
        addresses = json.loads(state_body).get("addresses") or []
    print(pairing_text(granted, addresses, settings.port))
    return 0


def guest_status() -> int:
    settings = load_settings()
    status, body = _request("GET", f"http://127.0.0.1:{settings.port}/api/state")
    if status is None:
        _down(settings.port)
        return 1
    if status >= 400:
        print(f"{status}: {body}", file=sys.stderr)
        return 1
    payload = json.loads(body)
    guest = payload.get("guest") or {}
    if guest.get("connected"):
        print("Worker: connected.")
    else:
        print("Worker: not connected.")
    addresses = payload.get("addresses") or []
    if addresses:
        print("Host addresses: " + ", ".join(addresses))
    return 0


def pairing_text(minutes: int | float, addresses: list[str], port: int) -> str:
    """What `guest pair` prints. One line per network, most recently found first."""
    shown = _minutes(minutes)
    lines = [f"Pairing is open for {shown} minutes, for one use."]
    for index, address in enumerate(addresses):
        lines.append(f"irm http://{address}:{port}/p | iex")
        if index < len(addresses) - 1:
            lines.append("If one line cannot connect, try the next line.")
    lines.append("The worker later starts from start-worker.cmd.")
    return "\n".join(lines)


def _minutes(minutes: int | float) -> str:
    if float(minutes).is_integer():
        return str(int(minutes))
    return str(minutes)


def _down(port: int) -> None:
    print(
        f"The service is not running on port {port}. Start it: apprentice serve",
        file=sys.stderr,
    )


def _request(
    method: str,
    url: str,
    token: str | None = None,
    payload: dict | None = None,
    timeout: float = 300,
) -> tuple[int | None, str]:
    """HTTP to the local service. Every /guest/ path gets the token header."""
    data = None
    headers: dict[str, str] = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token is not None and "/guest/" in url:
        headers["X-Apprentice-Token"] = token
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")
    except urllib.error.URLError:
        return None, ""
