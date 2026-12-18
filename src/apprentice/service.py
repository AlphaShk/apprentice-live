"""Serial queue, screen guard, and the review step.

One record is on the screen at a time. Area B is called by module attribute at
the moment of use, so this file still imports while those modules are unfinished.
"""

from __future__ import annotations

import asyncio
import csv
import json
import re
import secrets
import shutil
from io import StringIO
from pathlib import Path

from apprentice import compiler, transforms, understand
from apprentice.config import Settings
from apprentice.guestlink import GuestError, GuestLink
from apprentice.store import Store, utc_now

TERMINAL = frozenset({"ok", "rejected", "needs_review", "error", "dismissed"})
SCRIPT_STATUSES = frozenset({"ok", "rejected", "needs_review", "error"})
SKILL_NAME = re.compile(r"^[a-z][a-z0-9_]{1,40}$")

RECORD_OBJECT = "A record is a JSON object of field names and values."
SKILL_NAMES = (
    "Skill names are lower-case letters, digits and underscores, e.g. book_invoice."
)
WORKER_FAILED = (
    "The worker failed while entering a record; check the app, then resume."
)
APP_BLOCKED = "The app is showing a question nobody has answered yet."
STILL_QUEUED = "This record is still in the queue."


class ServiceError(Exception):
    """A refusal the HTTP layer turns into a status and one sentence."""

    def __init__(self, status: int, detail: str):
        self.status = status
        self.detail = detail
        super().__init__(detail)


class Apprentice:
    def __init__(self, settings: Settings, link: GuestLink, store: Store):
        self.settings = settings
        self.link = link
        self.store = store
        self.teach: dict | None = None
        self.paused = ""
        self.current: str | None = None
        self.research: dict | str | None = None
        self._pushed: dict[str, str] = {}
        self._events: dict[str, asyncio.Event] = {}
        self._stop = asyncio.Event()
        self._task: asyncio.Task | None = None
        # A new boot id means the guest no longer has the scripts we sent.
        self.link.on_boot = self._forget_pushed

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._queue_loop())

    async def stop(self) -> None:
        self._stop.set()
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    def _forget_pushed(self) -> None:
        self._pushed.clear()

    async def _queue_loop(self) -> None:
        while not self._stop.is_set():
            job = None
            try:
                if self.paused or self.teach or not self.link.connected:
                    await asyncio.sleep(0.25)
                    continue
                job = self.store.next_queued()
                if job is None:
                    await asyncio.sleep(0.25)
                    continue
                self.current = job["id"]
                await self._run(job)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # A broken contract must not be taken off the queue forever.
                print(f"queue: {type(exc).__name__}: {exc}", flush=True)
                self.current = None
                if job is not None:
                    try:
                        self._finish(
                            job["id"],
                            status="error",
                            stage="run",
                            message=str(exc),
                        )
                    except Exception as inner:
                        print(f"queue: {type(inner).__name__}: {inner}", flush=True)
                await asyncio.sleep(1)
            finally:
                self.current = None

    async def _run(self, job: dict) -> None:
        job_id = job["id"]
        spec = self._read_spec(job["skill"])
        if spec is None:
            self._finish(
                job_id,
                status="error",
                stage="intake",
                message=f"No skill named '{job['skill']}'. Teach it first.",
            )
            return
        values, problems = understand.prepare(spec, job["record"])
        if problems:
            first = problems[0] if isinstance(problems[0], dict) else {}
            self._finish(
                job_id,
                status="needs_review",
                stage="intake",
                message=str(first.get("message") or ""),
                problems=problems,
                screen_values=values or {},
            )
            return
        self.store.update(job_id, status="running", screen_values=values or {})
        answers = _answer_pairs(spec.get("answers") or [], job.get("answers") or [])
        payload = json.dumps(
            {"values": values, "answers": answers},
            ensure_ascii=True,
        )
        try:
            await self._push(job["skill"], spec)
            reply = await self.link.call(
                "run_script",
                {
                    "script": f"skills\\{job['skill']}\\run.ps1",
                    "record_json": payload,
                },
                timeout=120,
            )
            result, screenshot = _parse_reply(reply)
        except (GuestError, ValueError, json.JSONDecodeError, TypeError) as exc:
            self.paused = f"job:{job_id} {WORKER_FAILED}"
            self._finish(job_id, status="error", stage="run", message=str(exc))
            return
        status = str(result.get("status") or "")
        if status not in SCRIPT_STATUSES:
            message = f"The script reported an unknown status '{status}'."
            status = "error"
        else:
            message = result.get("message") or ""
        data = result.get("data") if isinstance(result.get("data"), dict) else {}
        log = result.get("log") if isinstance(result.get("log"), list) else []
        reference = str(data.get("reference") or "")
        self._finish(
            job_id,
            status=status,
            stage="app",
            message=str(message),
            reference=reference,
            data=data,
            log=log,
            screenshot=str(screenshot or ""),
            problems=[],
        )
        if data.get("blocked"):
            self.paused = f"job:{job_id} {APP_BLOCKED}"

    async def _push(self, name: str, spec: dict) -> None:
        script = compiler.compile_script(spec)
        if not isinstance(script, str):
            raise ValueError("The contract did not compile to a script.")
        remembered = _without_compiled_line(script)
        if self._pushed.get(name) == remembered:
            return
        await self.link.call(
            "put_file",
            {
                "path": f"skills\\{name}\\run.ps1",
                "content": script,
                "bom": True,
            },
        )
        self._pushed[name] = remembered

    def _finish(self, job_id: str, **fields: object) -> dict:
        fields["finished"] = utc_now()
        job = self.store.update(job_id, **fields)
        event = self._events.get(job_id)
        if event is not None:
            event.set()
        return job

    def _event(self, job_id: str) -> asyncio.Event:
        event = self._events.get(job_id)
        if event is None:
            event = asyncio.Event()
            self._events[job_id] = event
        return event

    async def wait(self, job_id: str, timeout: float = 90) -> dict:
        job = self.store.get(job_id)
        if job is None:
            raise ServiceError(404, "No such job.")
        event = self._events.get(job_id)
        if event is None:
            return job
        try:
            await asyncio.wait_for(event.wait(), timeout)
        except TimeoutError:
            pass
        fresh = self.store.get(job_id)
        return job if fresh is None else fresh

    def submit(self, skill: str, record: object, batch: str = "") -> dict:
        self._require_skill_name(skill)
        if not isinstance(record, dict):
            raise ServiceError(400, RECORD_OBJECT)
        if self._read_spec(skill) is None:
            raise ServiceError(404, f"No skill named '{skill}'. Teach it first.")
        job = self.store.add(skill, record, batch=batch)
        self._event(job["id"])
        return job

    def submit_batch(self, skill: str, records: list) -> dict:
        self._require_skill_name(skill)
        if not records:
            raise ServiceError(400, "The batch is empty.")
        if self._read_spec(skill) is None:
            raise ServiceError(404, f"No skill named '{skill}'. Teach it first.")
        for item in records:
            if not isinstance(item, dict):
                raise ServiceError(400, RECORD_OBJECT)
        batch = secrets.token_hex(4)
        jobs = []
        for item in records:
            job = self.store.add(skill, item, batch=batch)
            self._event(job["id"])
            jobs.append(job)
        return {"batch": batch, "count": len(jobs), "jobs": jobs}

    def parse_csv(self, text: str) -> list[dict]:
        sample = text[:2000]
        delimiter = ";" if sample.count(";") > sample.count(",") else ","
        reader = csv.DictReader(StringIO(text), delimiter=delimiter, restkey="_extra")
        names = [name for name in (reader.fieldnames or []) if name is not None]
        rows: list[dict] = []
        for raw in reader:
            if raw is None:
                continue
            raw.pop("_extra", None)
            if names and any(raw.get(name) is None for name in names):
                continue
            item: dict[str, str] = {}
            for key, value in raw.items():
                if key is None:
                    continue
                header = str(key).strip()
                if not header or value is None:
                    continue
                cell = str(value).strip()
                if cell == "":
                    continue
                item[header] = cell
            if not item:
                continue
            rows.append(item)
        if not rows:
            raise ServiceError(400, "The batch is empty.")
        return rows

    def retry(
        self,
        job_id: str,
        record: object | None = None,
        answer: dict | None = None,
        mapping: dict | None = None,
    ) -> dict:
        job = self._terminal_job(job_id)
        spec = self._read_spec(job["skill"])
        if spec is None:
            raise ServiceError(404, f"No skill named '{job['skill']}'. Teach it first.")
        answers = list(job.get("answers") or [])
        if answer:
            question = str(answer.get("question") or "")
            pair = {
                "match": compiler.ps_like(question),
                "press": str(answer.get("press") or ""),
            }
            if answer.get("always"):
                stored = list(spec.get("answers") or [])
                stored.append({**pair, "question": question, "taught": utc_now()})
                spec["answers"] = stored
                self._write_spec(job["skill"], spec)
            else:
                answers.append(pair)
        if mapping:
            self._apply_mapping(spec, mapping)
            self._write_spec(job["skill"], spec)
        if record is not None:
            if not isinstance(record, dict):
                raise ServiceError(400, RECORD_OBJECT)
            kept_record = record
        else:
            kept_record = job["record"]
        self._events[job_id] = asyncio.Event()
        updated = self.store.update(
            job_id,
            status="queued",
            record=kept_record,
            answers=answers,
            problems=[],
            message="",
            data={},
            log=[],
            screenshot="",
            stage="",
            reference="",
            started="",
            finished="",
        )
        if self.paused.startswith(f"job:{job_id}"):
            self.paused = ""
        return updated

    def dismiss(self, job_id: str) -> dict:
        job = self._terminal_job(job_id)
        updated = self.store.update(job_id, status="dismissed")
        if self.paused.startswith(f"job:{job_id}"):
            self.paused = ""
        event = self._events.get(job_id)
        if event is not None:
            event.set()
        return updated if updated is not None else job

    def resume(self) -> None:
        self.paused = ""

    def _apply_mapping(self, spec: dict, mapping: dict) -> None:
        field_name = str(mapping.get("field") or "")
        option = mapping.get("option")
        code = mapping.get("code")
        field = _field(spec, field_name)
        if field is None:
            raise ServiceError(400, f"The skill has no field '{field_name}'.")
        options = list(field.get("options") or [])
        if options and option not in options:
            raise ServiceError(400, f"The screen offers no option '{option}'.")
        coded = transforms.canon(code)
        chain = field.get("transform")
        if not isinstance(chain, list):
            chain = []
        map_op = next(
            (
                step
                for step in chain
                if isinstance(step, dict) and step.get("op") == "map"
            ),
            None,
        )
        if map_op is None:
            identity = {transforms.canon(item): item for item in options}
            identity[coded] = option
            field["transform"] = [{"op": "map", "map": identity}]
        else:
            table = map_op.get("map")
            if not isinstance(table, dict):
                table = {}
                map_op["map"] = table
            table[coded] = option
        taught = field.get("taught_by_person")
        if not isinstance(taught, list):
            taught = []
            field["taught_by_person"] = taught
        if coded not in taught:
            taught.append(coded)

    def _terminal_job(self, job_id: str) -> dict:
        job = self.store.get(job_id)
        if job is None:
            raise ServiceError(404, "No such job.")
        if job["status"] not in TERMINAL:
            raise ServiceError(409, STILL_QUEUED)
        return job

    def screen_user(self) -> str:
        if isinstance(self.teach, dict) and self.teach.get("name"):
            return f"A demonstration of '{self.teach['name']}' is being recorded."
        label = _research_label(self.research)
        if label:
            return f"The researcher is running experiments on '{label}'."
        if self.current:
            return "A record is being entered."
        if not self.paused:
            waiting = self.store.counts().get("queued", 0)
            if waiting == 1:
                return "1 record waits in the queue to be entered."
            if waiting > 1:
                return f"{waiting} records wait in the queue to be entered."
        return ""

    async def launch_app(self, reset: bool) -> dict:
        sentence = self.screen_user()
        if sentence:
            raise ServiceError(
                409,
                "The screen is in use. "
                f"{sentence} The application was not started or reset; "
                "try again when the screen is free.",
            )
        return await self.link.call("launch_app", {"reset": bool(reset)})

    def list_skills(self) -> list[dict]:
        root = self.settings.skills
        if not root.is_dir():
            return []
        found = []
        for folder in sorted(path for path in root.iterdir() if path.is_dir()):
            spec = self._read_spec(folder.name)
            if spec is None:
                continue
            inputs = [
                field
                for field in spec.get("inputs") or []
                if isinstance(field, dict) and field.get("role") != "check"
            ]
            understanding = spec.get("understanding") or {}
            engine = ""
            if isinstance(understanding, dict):
                engine = str(understanding.get("engine") or "")
            found.append(
                {
                    "name": folder.name,
                    "title": spec.get("title") or "",
                    "description": spec.get("description") or "",
                    "inputs": len(inputs),
                    "steps": len(spec.get("steps") or []),
                    "created": spec.get("created") or "",
                    "engine": engine,
                }
            )
        return found

    def skill_detail(self, name: str) -> dict:
        spec = self._read_spec(name)
        if spec is None:
            raise ServiceError(404, f"No skill named '{name}'. Teach it first.")
        script_path = self.settings.skills / name / "run.ps1"
        script = ""
        if script_path.is_file():
            script = script_path.read_text(encoding="utf-8-sig")
        example_path = self.settings.skills / name / "example.json"
        example = None
        if example_path.is_file():
            example = json.loads(example_path.read_text(encoding="utf-8-sig"))
        return {
            "spec": spec,
            "script": script,
            "schema": understand.json_schema(spec),
            "example": example,
        }

    def delete_skill(self, name: str) -> dict:
        self._pushed.pop(name, None)
        folder = self._skill_dir(name)
        if folder is not None and folder.is_dir():
            shutil.rmtree(folder)
        return {"ok": True}

    def samples(self) -> dict:
        data = self.settings.root / "data"
        example_path = data / "example_record.json"
        csv_path = data / "invoices.csv"
        example = None
        if example_path.is_file():
            example = json.loads(example_path.read_text(encoding="utf-8-sig"))
        csv_text = ""
        if csv_path.is_file():
            csv_text = csv_path.read_text(encoding="utf-8-sig")
        return {"example": example, "csv": csv_text}

    def state(self) -> dict:
        info = self.link.info or {}
        teach = None
        if isinstance(self.teach, dict):
            teach = {"name": self.teach.get("name"), "started": self.teach.get("started")}
        return {
            "guest": {
                "connected": self.link.connected,
                "info": self.link.info,
                "boot": self.link.boot,
                **info,
            },
            "teach": teach,
            "paused": self.paused,
            "current": self.current,
            "screen": self.screen_user(),
            "counts": self.store.counts(),
            "skills": self.list_skills(),
            "research": self.research,
            "model": {
                "enabled": self.settings.model_enabled,
                "name": self.settings.xai_model,
            },
        }

    def clear_jobs(self) -> None:
        self.store.clear()
        self._events.clear()

    def _require_skill_name(self, name: str) -> None:
        if not isinstance(name, str) or SKILL_NAME.fullmatch(name) is None:
            raise ServiceError(400, SKILL_NAMES)

    def _read_spec(self, name: str) -> dict | None:
        folder = self._skill_dir(name)
        if folder is None:
            return None
        path = folder / "skill.json"
        if not path.is_file():
            return None
        loaded = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(loaded, dict):
            return None
        return loaded

    def _write_spec(self, name: str, spec: dict) -> None:
        folder = self._skill_dir(name)
        if folder is None:
            raise ServiceError(400, SKILL_NAMES)
        folder.mkdir(parents=True, exist_ok=True)
        text = json.dumps(spec, ensure_ascii=False, indent=2) + "\n"
        (folder / "skill.json").write_text(text, encoding="utf-8")
        self._pushed.pop(name, None)

    def _skill_dir(self, name: str) -> Path | None:
        if not isinstance(name, str) or SKILL_NAME.fullmatch(name) is None:
            return None
        folder = (self.settings.skills / name).resolve()
        if folder.parent != self.settings.skills.resolve():
            return None
        return folder


def _field(spec: dict, name: str) -> dict | None:
    for field in spec.get("inputs") or []:
        if isinstance(field, dict) and field.get("name") == name:
            return field
    return None


def _answer_pairs(contract_answers: list, job_answers: list) -> list[dict]:
    pairs = []
    for source in (contract_answers, job_answers):
        for item in source:
            if not isinstance(item, dict) or "match" not in item:
                continue
            pairs.append({"match": item.get("match"), "press": item.get("press")})
    return pairs


def _without_compiled_line(script: str) -> str:
    kept = [
        line
        for line in script.splitlines()
        if not line.startswith("# Compiled")
    ]
    return "\n".join(kept)


def _parse_reply(reply: object) -> tuple[dict, str]:
    if not isinstance(reply, dict) or "json" not in reply:
        raise ValueError("The script result had no json.")
    raw = reply.get("json")
    if not isinstance(raw, str):
        raise ValueError("The script result had no json.")
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError("The script result was not a JSON object.")
    return result, str(reply.get("screenshot_blob") or "")


def _research_label(research: object) -> str:
    if isinstance(research, str) and research:
        return research
    if isinstance(research, dict):
        label = research.get("skill") or research.get("name") or ""
        return str(label) if label else ""
    return ""
