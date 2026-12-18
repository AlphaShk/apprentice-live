"""HTTP routes the worker and this machine use, and the local-network check.

The service listens on every interface so a virtual machine can reach it. Only
loopback and the host's own VM networks are answered.
"""

from __future__ import annotations

import ipaddress
import json
import re
import secrets
import subprocess
import threading
import time
import zipfile
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from apprentice.config import Settings, guest_token
from apprentice.guestlink import GuestError, GuestLink
from apprentice.service import Apprentice, ServiceError
from apprentice.store import Store, clamp_limit

LOCAL_ONLY = "This service only answers the local machine and its virtual machines."
TOKEN_DETAIL = "Missing or wrong guest token."
PAIRING_CLOSED = "Pairing is closed. On the host run: apprentice guest pair"
BLOB_NAME = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
_IFACE = re.compile(r"^(bridge1\d\d|vmnet\d+)$")
_INET = re.compile(r"\binet (\d+\.\d+\.\d+\.\d+) netmask (0x[0-9a-fA-F]+)")

_BOOTSTRAP = """Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
New-Item -ItemType Directory -Force -Path 'C:\\apprentice' | Out-Null
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -like '*guest\\worker.ps1*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Get-Process -Name ApprenticeRecorder,FibuEingang -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Milliseconds 500
$wc = New-Object System.Net.WebClient
$wc.Proxy = $null
$wc.Headers['X-Apprentice-Token'] = '{{TOKEN}}'
$wc.DownloadFile('{{BASE}}/guest/bundle.zip', 'C:\\apprentice\\bundle.zip')
Expand-Archive -Force -Path 'C:\\apprentice\\bundle.zip' -DestinationPath 'C:\\apprentice'
$lines = @(
  '@echo off',
  'title Apprentice worker',
  ':again',
  'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\\apprentice\\guest\\worker.ps1" -HostUrl {{BASE}} -Token {{TOKEN}} -Root C:\\apprentice',
  'if %ERRORLEVEL%==42 goto again',
  'echo The worker has stopped. Read the message above, then press a key to close this window.',
  'pause >nul'
)
[System.IO.File]::WriteAllText('C:\\apprentice\\start-worker.cmd', ($lines -join "`r`n") + "`r`n", [System.Text.Encoding]::ASCII)
Start-Process -FilePath 'C:\\apprentice\\start-worker.cmd' -WindowStyle Minimized
"""


@dataclass(frozen=True)
class HostNet:
    address: str
    network: ipaddress.IPv4Network


class Pairing:
    """One deadline. Opening again moves it. A restart of the process drops it."""

    def __init__(self) -> None:
        self.deadline: float | None = None
        self._lock = threading.Lock()

    def open_for(self, minutes: float | None) -> float:
        granted = _clamp_minutes(minutes)
        with self._lock:
            self.deadline = time.monotonic() + granted * 60
        return granted

    def take(self) -> bool:
        """Claim the one use. Closed before the caller writes the reply."""
        with self._lock:
            if self.deadline is None or time.monotonic() >= self.deadline:
                self.deadline = None
                return False
            self.deadline = None
            return True


def _clamp_minutes(minutes: float | None) -> float:
    if minutes is None:
        return 10
    number = float(minutes)
    if number < 1:
        return 1
    if number > 30:
        return 30
    return number


def json_minutes(number: float) -> int | float:
    if float(number).is_integer():
        return int(number)
    return number


def run_ifconfig() -> str:
    try:
        completed = subprocess.run(
            ["ifconfig"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if completed.returncode != 0:
        return ""
    return completed.stdout or ""


def parse_ifconfig(text: str) -> list[HostNet]:
    """Addresses on bridge1NN and vmnetN, the VMware and UTM host networks."""
    found: list[HostNet] = []
    current: str | None = None
    for line in text.splitlines():
        if line and not line[0].isspace():
            name = line.split(":", 1)[0]
            current = name if _IFACE.fullmatch(name) else None
            continue
        if current is None:
            continue
        match = _INET.search(line)
        if match is None:
            continue
        prefix = _prefix(int(match.group(2), 16))
        if prefix is None:
            continue
        address = ipaddress.IPv4Address(match.group(1))
        network = ipaddress.IPv4Network((address, prefix), strict=False)
        found.append(HostNet(str(address), network))
    return found


def _prefix(mask: int) -> int | None:
    if mask == 0:
        return 0
    inverse = (~mask) & 0xFFFFFFFF
    if inverse & (inverse + 1):
        return None
    return bin(mask).count("1")


def parse_allow(raw: str) -> list[HostNet]:
    """Comma or semicolon separated host addresses with a prefix. A bad entry is skipped."""
    found: list[HostNet] = []
    for part in re.split(r"[;,]", raw or ""):
        part = part.strip()
        if not part:
            continue
        try:
            iface = ipaddress.ip_interface(part)
        except ValueError:
            continue
        if not isinstance(iface.ip, ipaddress.IPv4Address):
            continue
        found.append(HostNet(str(iface.ip), iface.network))
    return found


def discover_networks(allow: str, ifconfig: Callable[[], str] | None = None) -> list[HostNet]:
    """Worked out once at start. Configured networks stay even when ifconfig fails."""
    runner = ifconfig or run_ifconfig
    try:
        text = runner() or ""
    except (OSError, subprocess.TimeoutExpired):
        text = ""
    return parse_ifconfig(text) + parse_allow(allow)


def dial_addresses(nets: list[HostNet]) -> list[str]:
    """Non-loopback host addresses, most recently found first."""
    ordered = [item.address for item in nets if not ipaddress.ip_address(item.address).is_loopback]
    ordered.reverse()
    return ordered


def client_allowed(host: str | None, nets: list[HostNet]) -> bool:
    """IPv4 only. ::1, any other IPv6 address, and a missing or unreadable address are refused."""
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if not isinstance(ip, ipaddress.IPv4Address):
        return False
    if ip in ipaddress.ip_network("127.0.0.0/8"):
        return True
    return any(ip in item.network for item in nets)


def bootstrap_script(base: str, token: str) -> str:
    """PowerShell that installs the worker. The base URL has no trailing slash."""
    root = base.rstrip("/")
    return _BOOTSTRAP.replace("{{BASE}}", root).replace("{{TOKEN}}", token)


def blob_path(directory: Path, name: str) -> Path | None:
    if not BLOB_NAME.fullmatch(name):
        return None
    dest = (directory / name).resolve()
    if dest.parent != directory.resolve():
        return None
    return dest


def build_bundle(guest: Path) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in ("LegacyUI.psm1", "worker.ps1"):
            path = guest / name
            if path.is_file():
                archive.write(path, f"guest/{name}")
        for folder, pattern in (("dist", "*.exe"), ("dist", "*.config"), ("tests", "*.ps1")):
            base = guest / folder
            if not base.is_dir():
                continue
            for path in sorted(base.glob(pattern)):
                if path.is_file():
                    archive.write(path, f"guest/{folder}/{path.name}")
    return buf.getvalue()


def clamp_wait(raw: str | None) -> float:
    if raw is None or raw.strip() == "":
        value = 20.0
    else:
        value = float(raw)
    if value < 1:
        return 1
    if value > 25:
        return 25
    return value


def create_app(
    settings: Settings,
    link: GuestLink | None = None,
    store: Store | None = None,
    ifconfig: Callable[[], str] | None = None,
) -> FastAPI:
    """Build the HTTP app. Reading the guest token here creates it on first run."""
    token = guest_token(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await app.state.core.start()
        try:
            yield
        finally:
            await app.state.core.stop()

    app = FastAPI(lifespan=lifespan)
    app.state.settings = settings
    app.state.token = token
    app.state.link = link or GuestLink()
    app.state.store = store or Store(settings.database)
    app.state.pairing = Pairing()
    app.state.networks = discover_networks(settings.allow_nets, ifconfig)
    app.state.addresses = dial_addresses(app.state.networks)
    app.state.core = Apprentice(settings, app.state.link, app.state.store)

    @app.exception_handler(ServiceError)
    async def service_failed(_request: Request, exc: ServiceError) -> JSONResponse:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status)

    @app.exception_handler(GuestError)
    async def guest_failed(_request: Request, exc: GuestError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=503)

    @app.middleware("http")
    async def only_local(request: Request, call_next):
        # The network check comes first, then the token, so a stranger with the
        # token still hears that this machine does not answer them.
        host = request.client.host if request.client else None
        if not client_allowed(host, request.app.state.networks):
            return JSONResponse({"detail": LOCAL_ONLY}, status_code=403)
        path = request.url.path
        if path == "/guest" or path.startswith("/guest/"):
            if any(key.lower() == "token" for key in request.query_params):
                return JSONResponse({"detail": TOKEN_DETAIL}, status_code=401)
            given = request.headers.get("x-apprentice-token", "")
            expected = request.app.state.token
            if not given or len(given) != len(expected) or not _same(given, expected):
                return JSONResponse({"detail": TOKEN_DETAIL}, status_code=401)
        return await call_next(request)

    @app.get("/api/state")
    def state(request: Request) -> dict:
        # No ping: the one link may be inside a record, and a ping would wait on it.
        body = request.app.state.core.state()
        body["addresses"] = request.app.state.addresses
        return body

    @app.get("/api/jobs")
    def jobs(
        request: Request,
        status: str | None = None,
        batch: str | None = None,
        skill: str | None = None,
        limit: int | None = None,
    ) -> list:
        return request.app.state.store.list(status=status, batch=batch, skill=skill, limit=clamp_limit(limit))

    @app.get("/api/blobs/{name}")
    def read_blob(name: str, request: Request):
        path = blob_path(request.app.state.settings.blobs, name)
        if path is None or not path.is_file():
            return Response("No such file.", status_code=404, media_type="text/plain")
        return Response(path.read_bytes(), media_type="application/octet-stream")

    @app.get("/guest/poll")
    async def poll(request: Request, wait: str | None = None, boot: str = ""):
        command = await request.app.state.link.poll(clamp_wait(wait), boot)
        if command is None:
            return Response(status_code=204)
        # PowerShell 5.1 guesses encodings. The body stays ASCII.
        raw = json.dumps(command, ensure_ascii=True).encode("ascii")
        return Response(content=raw, media_type="application/json")

    @app.post("/guest/result")
    async def result(request: Request) -> dict:
        raw = await request.body()
        try:
            body = json.loads(raw.decode("utf-8-sig") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            return JSONResponse({"detail": "The result was not JSON."}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"detail": "The result was not JSON."}, status_code=400)
        await request.app.state.link.resolve(body)
        return {"ok": True}

    @app.post("/guest/blob/{name}")
    async def write_blob(name: str, request: Request):
        path = blob_path(request.app.state.settings.blobs, name)
        if path is None:
            return Response("bad blob name", status_code=400, media_type="text/plain")
        path.write_bytes(await request.body())
        return {"ok": True}

    @app.get("/guest/bundle.zip")
    def bundle(request: Request) -> Response:
        payload = build_bundle(request.app.state.settings.guest_dir)
        return Response(payload, media_type="application/zip")

    @app.post("/guest/dev/pairing")
    async def open_pairing(request: Request) -> dict:
        raw = await request.body()
        if raw.strip():
            try:
                payload = json.loads(raw.decode("utf-8-sig"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return JSONResponse({"detail": "The pairing body was not JSON."}, status_code=400)
        else:
            payload = {}
        if not isinstance(payload, dict):
            return JSONResponse({"detail": "The pairing body was not JSON."}, status_code=400)
        granted = request.app.state.pairing.open_for(payload.get("minutes"))
        return {"minutes": json_minutes(granted)}

    @app.post("/guest/dev/exec")
    async def dev_exec(request: Request):
        raw = await request.body()
        try:
            payload = json.loads(raw.decode("utf-8-sig") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            return JSONResponse({"detail": "The exec body was not JSON."}, status_code=400)
        if not isinstance(payload, dict):
            return JSONResponse({"detail": "The exec body was not JSON."}, status_code=400)
        command = payload.get("command", "")
        given = payload.get("timeout")
        args: dict = {"command": command}
        if given is not None:
            args["timeout"] = given
        try:
            result = await request.app.state.link.call("exec", args)
        except GuestError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=503)
        if isinstance(result, dict) and "output" in result:
            return {"output": result["output"]}
        return {"output": result}

    @app.post("/guest/dev/update")
    async def guest_dev_update(request: Request):
        return await request.app.state.core.guest_update()

    @app.post("/api/app/launch")
    async def launch_app(request: Request):
        payload = _object_body(await request.body())
        reset = bool(payload.get("reset"))
        return await request.app.state.core.launch_app(reset, payload.get("app"))

    @app.post("/api/teach/start")
    async def teach_start(request: Request):
        payload = _object_body(await request.body())
        title = payload.get("title", "")
        if not isinstance(title, str):
            title = "" if title is None else str(title)
        return await request.app.state.core.teach_start(
            payload.get("name"),
            payload["example"] if "example" in payload else None,
            title,
            payload["app"] if "app" in payload else None,
        )

    @app.post("/api/teach/stop")
    async def teach_stop(request: Request):
        return await request.app.state.core.teach_stop()

    @app.post("/api/teach/cancel")
    async def teach_cancel(request: Request):
        return await request.app.state.core.teach_cancel()

    @app.get("/api/skills")
    def skills(request: Request) -> list:
        return request.app.state.core.list_skills()

    @app.get("/api/skills/{name}")
    def skill(name: str, request: Request) -> dict:
        return request.app.state.core.skill_detail(name)

    @app.delete("/api/skills/{name}")
    def delete_skill(name: str, request: Request) -> dict:
        return request.app.state.core.delete_skill(name)

    @app.put("/api/skills/{name}")
    def reject_skill_put(name: str) -> Response:
        return JSONResponse({"detail": "Method Not Allowed"}, status_code=405)

    @app.get("/api/skills/{name}/openapi.json")
    def skill_openapi(name: str, request: Request) -> dict:
        base = str(request.base_url).rstrip("/")
        return request.app.state.core.openapi(name, base)

    @app.post("/api/skills/{name}/research")
    async def research_skill(name: str, request: Request) -> dict:
        payload = _object_body(await request.body())
        return request.app.state.core.research_start(name, payload.get("only"))

    @app.post("/api/skills/{name}/rules")
    async def add_rule(name: str, request: Request) -> dict:
        payload = _object_body(await request.body())
        return request.app.state.core.add_rule(name, payload)

    @app.post("/api/skills/{name}/describe")
    async def describe_skill(name: str, request: Request) -> dict:
        payload = _object_body(await request.body())
        return request.app.state.core.describe(name, payload)

    @app.get("/api/lab/screen")
    async def lab_screen(request: Request) -> dict:
        return await request.app.state.core.screen(app=request.query_params.get("app"))

    @app.post("/api/lab/screenshot")
    async def lab_screenshot(request: Request) -> dict:
        return await request.app.state.core.screenshot()

    @app.post("/api/skills/{name}/run")
    async def run_skill(
        name: str,
        request: Request,
        wait: bool = False,
        timeout: float = 90,
    ):
        record = _json_value(await request.body())
        job = request.app.state.core.submit(name, record)
        if wait:
            job = await request.app.state.core.wait(job["id"], timeout)
        return job

    @app.post("/api/skills/{name}/batch")
    async def run_batch(name: str, request: Request):
        raw = await request.body()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ServiceError(400, f"The batch is not valid JSON: {exc}") from exc
        content_type = request.headers.get("content-type", "")
        if "json" in content_type.lower() or text.lstrip().startswith("["):
            try:
                payload = json.loads(text) if text.strip() else None
            except json.JSONDecodeError as exc:
                raise ServiceError(400, f"The batch is not valid JSON: {exc}") from exc
            if not isinstance(payload, list):
                raise ServiceError(400, "A JSON batch is an array of records.")
            records = payload
        else:
            records = request.app.state.core.parse_csv(text)
        return request.app.state.core.submit_batch(name, records)

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str, request: Request) -> dict:
        found = request.app.state.store.get(job_id)
        if found is None:
            raise ServiceError(404, "No such job.")
        return found

    @app.post("/api/jobs/{job_id}/retry")
    async def retry_job(job_id: str, request: Request):
        payload = _object_body(await request.body())
        return request.app.state.core.retry(
            job_id,
            record=payload.get("record") if "record" in payload else None,
            answer=payload.get("answer"),
            mapping=payload.get("mapping"),
        )

    @app.post("/api/jobs/{job_id}/dismiss")
    async def dismiss_job(job_id: str, request: Request) -> dict:
        return request.app.state.core.dismiss(job_id)

    @app.post("/api/queue/resume")
    def resume_queue(request: Request) -> dict:
        request.app.state.core.resume()
        return {"ok": True}

    @app.post("/api/jobs/clear")
    def clear_jobs(request: Request) -> dict:
        request.app.state.core.clear_jobs()
        return {"ok": True}

    @app.get("/api/samples")
    def samples(request: Request) -> dict:
        return request.app.state.core.samples()

    @app.get("/")
    def review_page() -> Response:
        page = Path(__file__).resolve().parent / "web" / "index.html"
        return Response(page.read_bytes(), media_type="text/html", headers={"Cache-Control": "no-store"})

    @app.get("/p")
    def pair(request: Request):
        if not request.app.state.pairing.take():
            return Response(PAIRING_CLOSED, status_code=403, media_type="text/plain")
        base = str(request.base_url).rstrip("/")
        script = bootstrap_script(base, request.app.state.token)
        return Response(script, media_type="text/plain")

    return app


def _same(given: str, expected: str) -> bool:
    return secrets.compare_digest(given, expected)


def _json_value(raw: bytes) -> object:
    if not raw.strip():
        raise ServiceError(400, "A record is a JSON object of field names and values.")
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ServiceError(400, "A record is a JSON object of field names and values.") from exc


def _object_body(raw: bytes) -> dict:
    if not raw.strip():
        return {}
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ServiceError(400, "The body was not JSON.") from exc
    if not isinstance(payload, dict):
        raise ServiceError(400, "The body was not a JSON object.")
    return payload
