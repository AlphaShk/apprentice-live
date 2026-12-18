"""The voice gateway's only way to the service: its public HTTP API on 127.0.0.1.

Every request is checked against the short list in docs/ARCHITECTURE.md, "Voice gateway",
before it leaves, so no route of the gateway can reach teach, lab, research, the guest side
or anything else by mistake. Job ids and skill names are checked against the service's own
forms, so a crafted id cannot turn one allowed path into another.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

# The only calls the gateway makes to the service: (method, path pattern).
ALLOWED = (
    ("GET", re.compile(r"/api/jobs")),
    ("GET", re.compile(r"/api/jobs/[0-9a-f]{1,40}")),
    ("GET", re.compile(r"/api/skills/[a-z][a-z0-9_]{1,40}")),
    ("POST", re.compile(r"/api/jobs/[0-9a-f]{1,40}/retry")),
    ("POST", re.compile(r"/api/jobs/[0-9a-f]{1,40}/dismiss")),
    ("POST", re.compile(r"/api/skills/[a-z][a-z0-9_]{1,40}/run")),
)

JOB_ID = re.compile(r"[0-9a-f]{1,40}")
SKILL_NAME = re.compile(r"[a-z][a-z0-9_]{1,40}")

DEFAULT_TIMEOUT = 10.0
DOWN = "The Apprentice service is not answering, so nothing was sent; the record stays on the review page."
SLOW = "The Apprentice service did not answer in time; the record stays on the review page."


class NotAllowed(Exception):
    """A call outside the allow-list. A bug in the gateway, never the agent's fault."""


class ServiceDown(Exception):
    """The service could not be reached or did not answer. `say` can be read aloud."""

    def __init__(self, say: str):
        super().__init__(say)
        self.say = say


class ServiceRefused(Exception):
    """The service answered with an HTTP error. `detail` is its own sentence."""

    def __init__(self, status: int, detail: str):
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status
        self.detail = detail


def allowed(method: str, path: str) -> bool:
    return any(m == method and p.fullmatch(path) for m, p in ALLOWED)


class Backend:
    """The running service on 127.0.0.1:<port>. No proxy, no other address."""

    def __init__(self, port: int, transport: httpx.AsyncBaseTransport | None = None):
        self.port = port
        self._client = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}",
            trust_env=False,  # an HTTP_PROXY in the environment must not see the records
            transport=transport,
            timeout=DEFAULT_TIMEOUT,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def jobs(self, status: str, limit: int = 300) -> list[dict]:
        found = await self._send("GET", "/api/jobs", params={"status": status, "limit": limit})
        return [j for j in found if isinstance(j, dict)] if isinstance(found, list) else []

    async def job(self, job_id: str) -> dict:
        return await self._send("GET", f"/api/jobs/{_job_id(job_id)}")

    async def skill(self, name: str) -> dict:
        """`{spec, script, schema, example}` of one skill."""
        return await self._send("GET", f"/api/skills/{_skill_name(name)}")

    async def retry(self, job_id: str, body: dict) -> dict:
        return await self._send("POST", f"/api/jobs/{_job_id(job_id)}/retry", body=body)

    async def dismiss(self, job_id: str) -> dict:
        return await self._send("POST", f"/api/jobs/{_job_id(job_id)}/dismiss")

    async def run(self, name: str, record: object, wait: float) -> dict:
        """Queue one record and wait up to `wait` seconds for its outcome (service side)."""
        return await self._send(
            "POST",
            f"/api/skills/{_skill_name(name)}/run",
            body=record,
            params={"wait": "true", "timeout": wait},
            timeout=wait + 5,
        )

    async def _send(
        self,
        method: str,
        path: str,
        body: Any = None,
        params: dict | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> Any:
        if not allowed(method, path):
            raise NotAllowed(f"{method} {path} is not a call the voice gateway may make.")
        try:
            response = await self._client.request(
                method, path, json=body, params=params, timeout=timeout)
        except httpx.TimeoutException as exc:
            raise ServiceDown(SLOW) from exc
        except httpx.TransportError as exc:
            raise ServiceDown(DOWN) from exc
        if response.status_code >= 400:
            raise ServiceRefused(response.status_code, _detail(response))
        try:
            return response.json()
        except ValueError as exc:
            raise ServiceDown(DOWN) from exc


def _job_id(job_id: object) -> str:
    if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
        raise ServiceRefused(404, "No such job.")
    return job_id


def _skill_name(name: object) -> str:
    if not isinstance(name, str) or not SKILL_NAME.fullmatch(name):
        raise ServiceRefused(404, "No such skill.")
    return name


def _detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text.strip()
    if isinstance(payload, dict) and isinstance(payload.get("detail"), str):
        return payload["detail"]
    return response.text.strip()
