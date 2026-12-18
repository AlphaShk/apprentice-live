"""apprentice serve, build, guest, learn, mcp, connect and lab."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import replace
from pathlib import Path

from apprentice import apps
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

    mcp_parser = sub.add_parser("mcp", help="the connector: every skill as an MCP tool (stdio)")
    mcp_parser.add_argument("--list", action="store_true", help="list the tools as an agent sees them")
    mcp_parser.add_argument("--call", nargs="+", metavar=("TOOL", "ARGS"), help="call one tool: JSON, @file or a file path")

    connect_parser = sub.add_parser("connect", help="everything a caller needs for one skill")
    connect_parser.add_argument("skill")

    lab = sub.add_parser("lab", help="look at and experiment with the application")
    lab_sub = lab.add_subparsers(dest="lab_command", required=True)
    lab_open = lab_sub.add_parser("open", help="start the application")
    lab_open.add_argument("--reset", action="store_true", help="empty its data first")
    _app_switch(lab_open)
    _app_switch(lab_sub.add_parser("look", help="the controls on screen now"))
    _app_switch(lab_sub.add_parser("shot", help="a screenshot, saved under var/lab/"), "bring it to the front first")
    watch = lab_sub.add_parser("watch", help="record a demonstration and learn it")
    watch_sub = watch.add_subparsers(dest="watch_command", required=True)
    watch_start = watch_sub.add_parser("start")
    watch_start.add_argument("name")
    watch_start.add_argument("--example", default=None)
    watch_start.add_argument("--title", default="")
    _app_switch(watch_start)
    watch_sub.add_parser("stop")
    watch_sub.add_parser("cancel")
    person = lab_sub.add_parser("person", help="rehearsal: a scripted person keys in the example")
    person.add_argument("--style", choices=["tab", "mouse", "keys"], default="tab")
    try_parser = lab_sub.add_parser("try", help="send the example with changes (test copy only)")
    try_parser.add_argument("skill")
    try_parser.add_argument("--set", action="append", default=[], metavar="FIELD=VALUE")
    try_parser.add_argument("--without", action="append", default=[], metavar="FIELD")
    try_parser.add_argument("--reset", action="store_true")
    try_parser.add_argument("--keep", action="store_true", help="leave a needs_review or error result open")
    research_parser = lab_sub.add_parser("research", help="run the battery of experiments")
    research_parser.add_argument("skill")
    research_parser.add_argument("--only", default=None)
    rules_parser = lab_sub.add_parser("rules", help="what the application was seen to do")
    rules_parser.add_argument("skill")
    rule_parser = lab_sub.add_parser("rule", help="add or annotate a rule, with evidence")
    rule_parser.add_argument("skill")
    rule_parser.add_argument("--record", required=True)
    rule_parser.add_argument("--says", required=True)
    rule_parser.add_argument("--meaning", default=None)
    rule_parser.add_argument("--id", default=None)
    rule_parser.add_argument("--field", default=None)
    rule_parser.add_argument("--what", default=None)
    describe_parser = lab_sub.add_parser("describe", help="change the words only")
    describe_parser.add_argument("skill")
    describe_parser.add_argument("--title", default=None)
    describe_parser.add_argument("--description", default=None)
    describe_parser.add_argument("--set", action="append", default=[], metavar='FIELD="meaning"')

    selftest_parser = sub.add_parser(
        "selftest", help="scripted people teach, replay, bulk and review on the real guest"
    )
    selftest_parser.add_argument("--no-deploy", action="store_true")
    selftest_parser.add_argument(
        "--style", choices=["tab", "mouse", "keys", "hasty", "typos"], default=None
    )

    args = parser.parse_args(argv)
    if args.command == "mcp":
        raise SystemExit(mcp_command(args))
    if args.command == "connect":
        raise SystemExit(connect(args.skill))
    if args.command == "lab":
        raise SystemExit(lab_command(args))
    if args.command == "serve":
        serve(args.port)
        return
    if args.command == "build":
        raise SystemExit(build())
    if args.command == "learn":
        raise SystemExit(learn_skill(args))
    if args.command == "selftest":
        from apprentice import selftest

        raise SystemExit(selftest.run(deploy=not args.no_deploy, style=args.style))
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
    """Compile guest/legacy_app and guest/recorder, and publish demo_apps/ACME2003 into
    guest/dist. A folder without a project is skipped."""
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
    if publish_acme(repo_root() / ACME_PROJECT, dist) != 0:
        return 1
    names = sorted(item.name for item in dist.glob("*.exe")) if dist.is_dir() else []
    print("built: " + " ".join(names))
    return 0


ACME_PROJECT = Path("demo_apps") / "ACME2003" / "src"


def publish_acme(project: Path, dist: Path) -> int:
    """The second demo application as one self-contained exe for Windows on Arm, as its
    publish.ps1 builds it; EnableWindowsTargeting lets the SDK on macOS build it too."""
    csproj = sorted(project.glob("*.csproj")) if project.is_dir() else []
    if not csproj:
        print("demo_apps/ACME2003: no project, skipped.")
        return 0
    with tempfile.TemporaryDirectory() as out:
        result = subprocess.run(
            ["dotnet", "publish", str(csproj[0]), "-c", "Release", "-r", "win-arm64",
             "-p:EnableWindowsTargeting=true", "-o", out, "-nologo", "-v", "q"],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            sys.stderr.write(result.stdout or "")
            sys.stderr.write(result.stderr or "")
            return 1
        dist.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(out) / "AcmeBM2003.exe", dist / "AcmeBM2003.exe")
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


# --- the connector, for a caller --------------------------------------------------------------


class _Stop(Exception):
    """Already printed; exit with this code."""

    def __init__(self, code: int = 1):
        self.code = code


def _api(method: str, path: str, payload: object = None, timeout: float = 300) -> object:
    """The service's JSON. Down or refused: the sentence is printed and the command stops."""
    settings = load_settings()
    status, body = _request(
        method,
        f"http://127.0.0.1:{settings.port}{path}",
        token=guest_token(settings) if path.startswith("/guest/") else None,
        payload=payload,  # type: ignore[arg-type]
        timeout=timeout,
    )
    if status is None:
        _down(settings.port)
        raise _Stop()
    if status >= 400:
        _detail(body)
        raise _Stop()
    return json.loads(body) if body.strip() else None


def _guarded(run) -> int:
    try:
        result = run()
    except _Stop as stop:
        return stop.code
    return 0 if result is None else int(result)


def _read_args(given: list[str]) -> dict:
    if not given:
        return {}
    raw = given[0]
    path = Path(raw[1:]) if raw.startswith("@") else Path(raw)
    if raw.startswith("@") or (not raw.lstrip().startswith("{") and path.is_file()):
        raw = path.read_text(encoding="utf-8-sig")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("The arguments are a JSON object.")
    return value


def _print_tools(tools: list[dict]) -> None:
    for tool in tools:
        print(f"== {tool['name']}")
        print(tool.get("description") or "")
        schema = tool.get("input_schema") or {}
        required = set(schema.get("required") or [])
        for name, prop in (schema.get("properties") or {}).items():
            need = "required" if name in required else "optional"
            if isinstance(prop, dict) and prop.get("enum"):
                kind = "one of " + ", ".join(json.dumps(v, ensure_ascii=False) for v in prop["enum"])
            else:
                kind = str(prop.get("type") or "any") if isinstance(prop, dict) else "any"
            print(f"  {name} ({need}): {kind}")
        print()


def mcp_command(args) -> int:
    from apprentice import mcp_server

    if not args.list and not args.call:
        mcp_server.main()
        return 0

    def run() -> int:
        _api("GET", "/api/state", timeout=5)
        settings = load_settings()
        if args.list:
            _print_tools(mcp_server.ask(settings))
            return 0
        try:
            arguments = _read_args(args.call[1:])
        except (OSError, ValueError) as exc:
            print(f"The arguments could not be read: {exc}", file=sys.stderr)
            return 1
        answer = mcp_server.ask(settings, args.call[0], arguments)
        result = answer["result"]
        print(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if answer["is_error"] else 0

    return _guarded(run)


def connect(skill: str) -> int:
    from apprentice.mcp_server import OUTCOME_LINES, _rule_line

    def run() -> None:
        detail = _api("GET", f"/api/skills/{skill}")
        spec = detail.get("spec") or {}
        port = load_settings().port
        base = f"http://127.0.0.1:{port}"
        example = json.dumps(detail.get("example") or {}, ensure_ascii=False)
        print(f"{skill}: {spec.get('title') or ''}")
        if spec.get("description"):
            print(spec["description"])
        print()
        print("One record, waiting for the outcome (up to 90 s):")
        print(
            f'  curl -s -X POST "{base}/api/skills/{skill}/run?wait=true" '
            f"-H \"Content-Type: application/json\" -d '{example}'"
        )
        print("Many records from a CSV file (the answer lists the queued records):")
        print(
            f'  curl -s -X POST "{base}/api/skills/{skill}/batch" '
            '-H "Content-Type: text/csv" --data-binary @data/invoices.csv'
        )
        print(f"OpenAPI: {base}/api/skills/{skill}/openapi.json")
        print()
        print("MCP, as in .grok/config.toml of this repository:")
        print("  [mcp_servers.apprentice]")
        print('  command = "uv"')
        print('  args = ["run", "apprentice", "mcp"]')
        print(f"  tool: {skill}")
        print()
        for line in OUTCOME_LINES:
            print(line)
        rules = [r for r in spec.get("rules") or [] if isinstance(r, dict)]
        if rules:
            print()
            print("Known rules:")
            for rule in rules:
                print(_rule_line(rule))

    return _guarded(run)


# --- lab ------------------------------------------------------------------------------------


def lab_command(args) -> int:
    command = args.lab_command
    handlers = {
        "open": lambda: _lab_open(args.reset, args.app),
        "look": lambda: _lab_look(args.app),
        "shot": lambda: _lab_shot(args.app),
        "watch": lambda: _lab_watch(args),
        "person": lambda: _lab_person(args.style),
        "try": lambda: _lab_try(args),
        "research": lambda: _lab_research(args.skill, args.only),
        "rules": lambda: _print_rules(args.skill),
        "rule": lambda: _lab_rule(args),
        "describe": lambda: _lab_describe(args),
    }
    return _guarded(handlers[command])


def _app_switch(parser, what: str = "") -> None:
    names = ", ".join(apps.APPS)
    parser.add_argument(
        "--app", choices=list(apps.APPS), default=None,
        help=f"which application ({names}; default {apps.DEFAULT})" + (f"; {what}" if what else ""),
    )


def _launch(reset: bool, app: str | None) -> None:
    payload: dict = {"reset": bool(reset)}
    if app:
        payload["app"] = app
    _api("POST", "/api/app/launch", payload, timeout=60)


def _lab_open(reset: bool, app: str | None = None) -> None:
    _launch(reset, app)
    print("The application is open" + (", with its data emptied." if reset else "."))


def _lab_look(app: str | None = None) -> None:
    screen = _api("GET", "/api/lab/screen" + (f"?app={app}" if app else ""), timeout=60)
    for window in screen.get("windows") or []:
        print(f"Window: {window.get('title') or window.get('key')}" + (" (main)" if window.get("main") else ""))
        for control in window.get("controls") or []:
            line = f"  {control.get('id') or '-'}  {control.get('type')}  {control.get('label')}"
            value = control.get("value")
            if value not in (None, ""):
                line += f" = {value}"
            if not control.get("enabled", True):
                line += " (disabled)"
            if control.get("options"):
                line += "  options: " + " | ".join(str(o) for o in control["options"])
            print(line)


def _lab_shot(app: str | None = None) -> None:
    if app:
        _launch(False, app)
    settings = load_settings()
    blob = str(_api("POST", "/api/lab/screenshot", timeout=60).get("blob") or "")
    request = urllib.request.Request(f"http://127.0.0.1:{settings.port}/api/blobs/{blob}")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=60) as response:
            data = response.read()
    except (urllib.error.URLError, OSError):
        print("The screenshot could not be fetched from the service.", file=sys.stderr)
        raise _Stop()
    folder = settings.var / "lab"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / blob
    path.write_bytes(data)
    try:
        shown = path.resolve().relative_to(settings.root.resolve()).as_posix()
    except ValueError:
        shown = f"var/lab/{blob}"
    print(shown)


def _lab_watch(args) -> None:
    if args.watch_command == "start":
        example = None
        if args.example:
            example = json.loads(Path(args.example).read_text(encoding="utf-8-sig"))
        payload = {"name": args.name, "example": example, "title": args.title}
        if args.app:
            payload["app"] = args.app
        _api("POST", "/api/teach/start", payload, timeout=90)
        print(f"Watching '{args.name}'. Do the task in the application, then: apprentice lab watch stop")
        return
    if args.watch_command == "cancel":
        _api("POST", "/api/teach/cancel", {}, timeout=60)
        print("Stopped watching; nothing was learned.")
        return
    contract = _api("POST", "/api/teach/stop", {}, timeout=180)
    _print_contract(contract)


def _print_contract(contract: dict) -> None:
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


PERSON_SCRIPT = Path("guest") / "tests" / "demo_human.ps1"


def _lab_person(style: str) -> None:
    state = _api("GET", "/api/state", timeout=5)
    if state.get("screen") and not state.get("teach"):
        print(f"The screen is in use. {state['screen']} Try again when it is free.", file=sys.stderr)
        raise _Stop()
    script = repo_root() / PERSON_SCRIPT
    text = script.read_text(encoding="utf-8-sig") if script.is_file() else ""
    if len(text.splitlines()) < 10 or "Not written yet" in text:
        print("The scripted person is not built yet (issue #15).", file=sys.stderr)
        raise _Stop()
    command = f"& 'C:\\apprentice\\guest\\tests\\demo_human.ps1' -Style {style}"
    result = _api("POST", "/guest/dev/exec", {"command": command, "timeout": 300}, timeout=330)
    output = result.get("output") if isinstance(result, dict) else ""
    print(output if isinstance(output, str) else json.dumps(output))


def _value(raw: str) -> object:
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return raw


def _lab_try(args) -> None:
    from apprentice import research
    from apprentice.mcp_server import summarize

    settings = load_settings()
    detail = _api("GET", f"/api/skills/{args.skill}")
    spec = detail.get("spec") or {}
    if not research.is_sandbox(spec, settings.sandbox_apps):
        process = str((spec.get("app") or {}).get("process") or "")
        print(
            "Experiments save test records, so they run only on a test copy of the application. "
            f"'{process}' is not one (APPRENTICE_SANDBOX_APPS).",
            file=sys.stderr,
        )
        raise _Stop()
    example = detail.get("example")
    if not isinstance(example, dict):
        print("The skill has no example record to vary. Teach it with one.", file=sys.stderr)
        raise _Stop()
    app = apps.name_for((spec.get("app") or {}).get("process"))
    record = dict(example)
    if args.set or args.without:
        checks = {f.get("name") for f in spec.get("inputs") or [] if isinstance(f, dict) and f.get("role") == "check"}
        record = {k: v for k, v in record.items() if k not in checks}
    for item in args.set:
        if "=" not in item:
            print(f"--set needs FIELD=VALUE, not '{item}'.", file=sys.stderr)
            raise _Stop()
        field, raw = item.split("=", 1)
        record[field.strip()] = _value(raw)
    for field in args.without:
        record.pop(field, None)
    if args.reset:
        _launch(True, app)
    job = _api("POST", f"/api/skills/{args.skill}/run?wait=true&timeout=120", record, timeout=150)
    print(json.dumps(summarize(job), ensure_ascii=False, indent=2))
    status = job.get("status")
    data = job.get("data") if isinstance(job.get("data"), dict) else {}
    if status in ("needs_review", "error") and not args.keep:
        _api("POST", f"/api/jobs/{job['id']}/dismiss", {})
        print(f"Record {job['id']} was dismissed (use --keep to leave it open).")
        if status == "error" or data.get("blocked"):
            _launch(True, app)
            print("The application was reset.")


def _lab_research(skill: str, only: str | None) -> None:
    progress = _api("POST", f"/api/skills/{skill}/research", {"only": only} if only else {})
    total = progress.get("total")
    print(f"Researching '{skill}': {total} experiments.", flush=True)
    shown = 0
    while True:
        time.sleep(1)
        state = _api("GET", "/api/state", timeout=10)
        progress = state.get("research") or {}
        tried = progress.get("tried") or []
        for item in tried[shown:]:
            shown += 1
            line = f"  [{shown}/{total}] {item.get('id')}: {item.get('status')}"
            if item.get("message"):
                line += f" - {' '.join(str(item['message']).split())}"
            if item.get("rule"):
                line += f"  -> rule {item['rule']}"
            print(line, flush=True)
        if not progress.get("running"):
            break
    if progress.get("error"):
        print(progress["error"], file=sys.stderr)
    print()
    _print_rules(skill)
    if progress.get("error"):
        raise _Stop()


def _print_rules(skill: str) -> None:
    spec = _api("GET", f"/api/skills/{skill}").get("spec") or {}
    rules = [r for r in spec.get("rules") or [] if isinstance(r, dict)]
    if not rules:
        print(f"No rules are known for '{skill}' yet.")
        return
    for rule in rules:
        field = f" ({rule['field']})" if rule.get("field") else ""
        print(f"{rule.get('id')} {rule.get('outcome')}{field}: \"{rule.get('app_says')}\"")
        if rule.get("meaning"):
            print(f"  meaning: {rule['meaning']}")
        tried = rule.get("tried") or {}
        what = rule.get("what") or ""
        if tried or what:
            values = ", ".join(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in tried.items())
            print(f"  tried: {values}{' (' + what + ')' if what else ''}")
        evidence = rule.get("evidence") or {}
        print(f"  evidence: record {evidence.get('record') or '-'}")


def _lab_rule(args) -> None:
    body = {"record": args.record, "app_says": args.says}
    for key in ("meaning", "id", "field", "what"):
        value = getattr(args, key)
        if value is not None:
            body[key] = value
    rule = _api("POST", f"/api/skills/{args.skill}/rules", body)
    print(f"Rule {rule.get('id')} kept: {rule.get('outcome')}: \"{rule.get('app_says')}\"")
    if rule.get("meaning"):
        print(f"  meaning: {rule['meaning']}")


def _lab_describe(args) -> None:
    body: dict = {}
    if args.title is not None:
        body["title"] = args.title
    if args.description is not None:
        body["description"] = args.description
    fields = {}
    for item in args.set:
        if "=" not in item:
            print(f'--set needs FIELD="meaning", not \'{item}\'.', file=sys.stderr)
            raise _Stop()
        field, meaning = item.split("=", 1)
        fields[field.strip()] = str(_value(meaning))
    if fields:
        body["fields"] = fields
    words = _api("POST", f"/api/skills/{args.skill}/describe", body)
    print(f"title: {words.get('title')}")
    print(f"description: {words.get('description')}")
    for field, meaning in (words.get("fields") or {}).items():
        print(f"  {field}: {meaning}")
