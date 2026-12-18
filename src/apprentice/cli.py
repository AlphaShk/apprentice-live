"""apprentice serve, build, guest and learn."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import replace
from pathlib import Path

from apprentice.api import create_app
from apprentice.config import guest_token, load_settings, repo_root


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="apprentice")
    sub = parser.add_subparsers(dest="command", required=True)

    serve_parser = sub.add_parser("serve", help="start the host service")
    serve_parser.add_argument("--port", type=int)

    sub.add_parser("build", help="compile the Windows programs into guest/dist")

    guest = sub.add_parser("guest", help="talk to the Windows worker through the service")
    guest_sub = guest.add_subparsers(dest="guest_command", required=True)
    guest_sub.add_parser("pair", help="open pairing and print the PowerShell line")
    guest_sub.add_parser("update", help="send the current Windows files and restart the worker")
    exec_parser = guest_sub.add_parser("exec", help="run one PowerShell command in the worker")
    exec_parser.add_argument("powershell", help="the PowerShell to run")
    exec_parser.add_argument("--timeout", type=float, default=None)
    guest_sub.add_parser("status", help="say whether the worker is connected")

    learn_parser = sub.add_parser("learn", help="rebuild a skill from a saved trace")
    learn_parser.add_argument("skill")
    learn_parser.add_argument("--trace", default=None)
    learn_parser.add_argument("--example", default=None)
    learn_parser.add_argument("--title", default="")

    args = parser.parse_args(argv)
    if args.command == "serve":
        serve(args.port)
        return
    if args.command == "build":
        raise SystemExit(build())
    if args.command == "learn":
        raise SystemExit(learn_skill(args))
    if args.guest_command == "pair":
        raise SystemExit(guest_pair())
    if args.guest_command == "update":
        raise SystemExit(guest_update())
    if args.guest_command == "exec":
        raise SystemExit(guest_exec(args.powershell, args.timeout))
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


def build() -> int:
    """Compile guest/legacy_app and guest/recorder. A folder without a project is skipped."""
    if shutil.which("dotnet") is None:
        print(
            "The dotnet SDK is not installed. macOS: brew install dotnet. "
            "Windows: winget install Microsoft.DotNet.SDK.8",
            file=sys.stderr,
        )
        return 1
    guest = repo_root() / "guest"
    for folder in ("legacy_app", "recorder"):
        path = guest / folder
        if not any(path.glob("*.csproj")):
            print(f"guest/{folder}: no project yet, skipped.")
            continue
        result = subprocess.run(
            ["dotnet", "build", "-c", "Release", "-nologo", "-v", "q"],
            cwd=path,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            sys.stderr.write(result.stdout or "")
            sys.stderr.write(result.stderr or "")
            return 1
    dist = guest / "dist"
    names = sorted(item.name for item in dist.glob("*.exe")) if dist.is_dir() else []
    print("built: " + " ".join(names))
    return 0


def guest_update() -> int:
    settings = load_settings()
    token = guest_token(settings)
    status, body = _request(
        "POST",
        f"http://127.0.0.1:{settings.port}/guest/dev/update",
        token=token,
        payload={},
    )
    if status is None:
        _down(settings.port)
        return 1
    if status >= 400:
        _detail(body)
        return 1
    boot = str(json.loads(body).get("boot") or "")
    print(f"Worker updated and back (boot {boot[:8]}).")
    return 0


def guest_exec(command: str, timeout: float | None) -> int:
    settings = load_settings()
    token = guest_token(settings)
    payload: dict = {"command": command}
    client_timeout = 150.0
    if timeout is not None:
        payload["timeout"] = timeout
        client_timeout = float(timeout) + 30
    status, body = _request(
        "POST",
        f"http://127.0.0.1:{settings.port}/guest/dev/exec",
        token=token,
        payload=payload,
        timeout=client_timeout,
    )
    if status is None:
        _down(settings.port)
        return 1
    if status >= 400:
        _detail(body)
        return 1
    output = json.loads(body).get("output")
    text = output if isinstance(output, str) else ""
    print(text, end="" if text.endswith("\n") else "\n")
    return 0


def learn_skill(args) -> int:
    """Rebuild a skill on this machine. A down service does not stop it."""
    import asyncio

    from apprentice.guestlink import GuestLink
    from apprentice.service import Apprentice, ServiceError
    from apprentice.store import Store

    settings = load_settings()
    status, body = _request("GET", f"http://127.0.0.1:{settings.port}/api/state", timeout=5)
    if status == 200:
        payload = json.loads(body)
        if payload.get("current"):
            print(
                "A record is being entered; run learn when the queue is idle.",
                file=sys.stderr,
            )
            return 1
    name = args.skill
    trace_path = Path(args.trace) if args.trace else settings.skills / name / "trace.json"
    if not trace_path.is_file():
        print(
            f"No saved trace for '{name}'. Give one with --trace FILE.",
            file=sys.stderr,
        )
        return 1
    try:
        trace = json.loads(trace_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"The trace could not be read: {exc}", file=sys.stderr)
        return 1
    example = None
    example_path = Path(args.example) if args.example else settings.skills / name / "example.json"
    if args.example or example_path.is_file():
        try:
            example = json.loads(example_path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            print(f"The example could not be read: {exc}", file=sys.stderr)
            return 1
    core = Apprentice(settings, GuestLink(), Store(settings.database))
    try:
        contract = asyncio.run(core.learn(name, trace, example, args.title or ""))
    except ServiceError as exc:
        print(exc.detail, file=sys.stderr)
        return 1
    for field in contract.get("inputs") or []:
        if not isinstance(field, dict):
            continue
        control = field.get("control") if isinstance(field.get("control"), dict) else {}
        chain = field.get("transform") if isinstance(field.get("transform"), list) else []
        print(
            f"{field.get('name')} -> {field.get('label') or ''} "
            f"({control.get('automation_id') or ''}): {_chain_text(chain)}"
        )
    understanding = contract.get("understanding") if isinstance(contract.get("understanding"), dict) else {}
    print(f"steps: {len(contract.get('steps') or [])}")
    print(f"engine: {understanding.get('engine') or ''}")
    for note in contract.get("notes") or []:
        if isinstance(note, str):
            print(f"note: {note}")
    return 0


def _chain_text(chain: list) -> str:
    from apprentice import transforms

    describe = getattr(transforms, "describe_chain", None)
    if callable(describe):
        return describe(chain)
    names = [str(step.get("op")) for step in chain if isinstance(step, dict) and step.get("op")]
    return ", ".join(names)


def _detail(body: str) -> None:
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict) and isinstance(payload.get("detail"), str):
        print(payload["detail"], file=sys.stderr)
        return
    print(body, file=sys.stderr)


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
