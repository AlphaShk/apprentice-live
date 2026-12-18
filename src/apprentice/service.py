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
import time
from io import StringIO
from pathlib import Path

from apprentice import apps, compiler, llm, research, transforms, understand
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
NOT_CONNECTED = (
    "The Windows worker is not connected. Start it on Windows "
    "(start-worker.cmd), or pair it: apprentice guest pair"
)
NOTHING_RECORDED = (
    "Nothing was recorded in the application. Was the task done in its window?"
)
EXAMPLE_OBJECT = "The example is a JSON object of field names and values."
WORKER_NOT_BACK = (
    "The worker took the new files but did not come back. "
    "Look at the worker window in Windows (start-worker.cmd)."
)
EXE_UNDER_DIST = (
    "The application exe must be under guest/dist, which is what the worker bundle ships."
)
DEMO_APP = {"exe": apps.APPS[apps.DEFAULT]["exe"], "process": apps.APPS[apps.DEFAULT]["process"]}
RESEARCH_TIMEOUT = 180
TITLE_LIMIT = 80
DESCRIPTION_LIMIT = 400
MEANING_LIMIT = 300
OUTCOMES = ("queued", "running", "ok", "rejected", "needs_review", "error", "dismissed")
_EXE_UNDER_DIST = re.compile(r"^dist[\\/][^\\/:]+\.exe$")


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
        self._research_task: asyncio.Task | None = None
        self.research_timeout: float = RESEARCH_TIMEOUT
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

    async def launch_app(self, reset: bool, app: object = None) -> dict:
        row = _named_app(app)
        sentence = self.screen_user()
        if sentence:
            raise ServiceError(
                409,
                "The screen is in use. "
                f"{sentence} The application was not started or reset; "
                "try again when the screen is free.",
            )
        return await self.link.call("launch_app", apps.launch(row, reset))

    async def teach_start(
        self,
        name: object,
        example: object = None,
        title: str = "",
        app: object = None,
    ) -> dict:
        """Launch the demo app and record one demonstration. Nothing is stored if it fails."""
        self._require_skill_name(str(name) if isinstance(name, str) else "")
        if not isinstance(name, str):
            raise ServiceError(400, SKILL_NAMES)
        if isinstance(self.teach, dict) and self.teach.get("name"):
            raise ServiceError(
                409,
                f"A demonstration of '{self.teach['name']}' is being recorded already.",
            )
        self._refuse_if_screen_busy()
        if not self.link.connected:
            raise ServiceError(503, NOT_CONNECTED)
        if example is not None and not isinstance(example, dict):
            raise ServiceError(400, EXAMPLE_OBJECT)
        checked = _checked_app(_named_app(app) if isinstance(app, str) else app)
        # The session is stored only after both commands succeed.
        await self.link.call("launch_app", apps.launch(checked, False), timeout=30)
        await self.link.call(
            "record_start",
            {"process": checked["process"], "max_seconds": 900},
            timeout=30,
        )
        started = utc_now()
        self.teach = {
            "name": name,
            "example": example,
            "title": title if isinstance(title, str) else "",
            "app": checked,
            "started": started,
        }
        return {"name": name, "example": example, "title": self.teach["title"], "app": checked, "started": started}

    async def teach_stop(self) -> dict:
        """End the recording, learn the trace, and always drop the session."""
        session = self.teach if isinstance(self.teach, dict) else None
        if session is None or not session.get("name"):
            raise ServiceError(409, "Nothing is being recorded.")
        try:
            reply = await self.link.call("record_stop", {}, timeout=40)
            blob = reply.get("blob") if isinstance(reply, dict) else None
            trace = self._read_trace_blob(blob)
            return await self.learn(
                str(session["name"]),
                trace,
                session.get("example"),
                str(session.get("title") or ""),
            )
        finally:
            self.teach = None

    async def teach_cancel(self) -> dict:
        """Stop the recorder if one is running. Errors are ignored."""
        if not isinstance(self.teach, dict):
            return {"ok": True}
        try:
            await self.link.call("record_stop", {}, timeout=30)
        except Exception:
            pass
        finally:
            self.teach = None
        return {"ok": True}

    async def learn(
        self,
        name: str,
        trace: object,
        example: object = None,
        title: str = "",
    ) -> dict:
        """Turn a trace into a skill. Compiles before any file is replaced."""
        self._require_skill_name(name)
        analyze = getattr(understand, "analyze", None)
        if not callable(analyze):
            raise ServiceError(400, "understand.analyze is not available.")
        contract = analyze(trace, example, name, title)
        if not isinstance(contract, dict) or not contract.get("steps"):
            raise ServiceError(422, NOTHING_RECORDED)
        contract, model_note = await self._read_with_model(contract, trace, example)
        self._keep_decisions(name, contract)
        notes = _string_list(contract.get("notes"))
        if model_note and model_note not in notes:
            notes.append(model_note)
        contract["notes"] = notes
        try:
            script = compiler.compile_script(contract)
        except ServiceError:
            raise
        except Exception as exc:
            raise ServiceError(400, str(exc)) from exc
        if not isinstance(script, str) or script == "":
            raise ServiceError(400, "The contract did not compile to a script.")
        # A new script must be sent even when the guest still has the previous one.
        self._pushed.pop(name, None)
        if self.link.connected:
            try:
                await self._push(name, contract)
            except GuestError as exc:
                contract["notes"].append(str(exc))
        self._write_learned(name, trace, example, contract, script)
        return contract

    async def guest_update(self) -> dict:
        """Send the worker the current files and wait until it comes back."""
        if self.teach or self.screen_user():
            self._refuse_if_screen_busy()
            raise ServiceError(
                409,
                "The screen is in use. A demonstration is being recorded. "
                "Try again when it is free.",
            )
        if not self.link.connected:
            raise ServiceError(503, NOT_CONNECTED)
        previous = self.link.boot
        await self.link.call("update", {}, timeout=120)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            boot = self.link.boot
            if boot and boot != previous:
                return {"ok": True, "boot": boot}
            await asyncio.sleep(0.05)
        raise ServiceError(504, WORKER_NOT_BACK)

    def _refuse_if_screen_busy(self) -> None:
        sentence = self.screen_user()
        if sentence:
            raise ServiceError(
                409,
                f"The screen is in use. {sentence} Try again when it is free.",
            )

    def _read_trace_blob(self, blob: object) -> dict:
        name = blob if isinstance(blob, str) else ""
        path = self.settings.blobs / name
        try:
            if (
                not name
                or any(part in ("", ".", "..") for part in name.replace("\\", "/").split("/"))
                or path.resolve().parent != self.settings.blobs.resolve()
            ):
                raise OSError(f"no trace file '{name}'")
            trace = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ServiceError(502, f"The recorder's trace could not be read: {exc}") from exc
        if not isinstance(trace, dict):
            raise ServiceError(
                502,
                "The recorder's trace could not be read: the trace was not a JSON object.",
            )
        return trace

    async def _read_with_model(
        self,
        contract: dict,
        trace: object,
        example: object,
    ) -> tuple[dict, str]:
        """Skip the model when it is off or missing. A failure becomes a note."""
        if not self.settings.model_enabled:
            if self.settings.llm == "off":
                return contract, "Model reading skipped: the model is off."
            return contract, "Model reading skipped: no model key is configured."
        enrich = getattr(llm, "enrich", None)
        if not callable(enrich):
            return contract, "Model reading skipped: llm.enrich is not available."
        try:
            result = await asyncio.to_thread(
                _call_enrich, enrich, contract, trace, example, self.settings
            )
        except Exception as exc:
            return contract, f"Model reading skipped: {exc}."
        if isinstance(result, tuple) and result and isinstance(result[0], dict):
            note = result[1] if len(result) > 1 and isinstance(result[1], str) else ""
            return result[0], note
        if isinstance(result, dict):
            return result, ""
        return contract, "Model reading skipped: llm.enrich returned nothing usable."

    def _keep_decisions(self, name: str, contract: dict) -> None:
        """A rebuild keeps rules and words. Answers and taught codes are dropped."""
        old = self._read_spec(name)
        if isinstance(old, dict):
            if "rules" in old:
                contract["rules"] = _kept_rules(old.get("rules"), contract)
            if "words" in old:
                contract["words"] = old["words"]
        contract.pop("answers", None)
        for field in contract.get("inputs") or []:
            if isinstance(field, dict):
                field.pop("taught_by_person", None)

    def _write_learned(
        self,
        name: str,
        trace: object,
        example: object,
        contract: dict,
        script: str,
    ) -> None:
        folder = self._skill_dir(name)
        if folder is None:
            raise ServiceError(400, SKILL_NAMES)
        folder.mkdir(parents=True, exist_ok=True)
        _write_json(folder / "trace.json", trace)
        if example is not None:
            _write_json(folder / "example.json", example)
        _write_json(folder / "skill.json", contract)
        raw = script.encode("utf-8")
        if not raw.startswith(b"\xef\xbb\xbf"):
            raw = b"\xef\xbb\xbf" + raw
        (folder / "run.ps1").write_bytes(raw)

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

    # --- the researcher's battery -------------------------------------------------------

    def research_start(self, name: str, only: object = None) -> dict:
        """Start the battery in the background and return its progress at once."""
        spec = self._read_spec(name) if isinstance(name, str) else None
        if spec is None:
            raise ServiceError(404, f"No skill named '{name}'. Teach it first.")
        if not research.is_sandbox(spec, self.settings.sandbox_apps):
            process = str((spec.get("app") or {}).get("process") or "")
            raise ServiceError(
                403,
                "Experiments save test records, so they run only on a test copy of the "
                f"application. '{process}' is not one (APPRENTICE_SANDBOX_APPS).",
            )
        example = self._read_example(name)
        if not isinstance(example, dict):
            raise ServiceError(422, "The skill has no example record to vary. Teach it with one.")
        if _research_running(self.research):
            raise ServiceError(
                409,
                f"The researcher is running experiments on '{_research_label(self.research)}' already.",
            )
        busy = self._research_busy()
        if busy:
            raise ServiceError(409, f"The screen is in use. {busy} Try again when it is free.")
        if self.paused:
            raise ServiceError(
                409,
                "The queue is paused, so no experiment would be entered. "
                "Resolve what stopped it, or resume it, first.",
            )
        if not self.link.connected:
            raise ServiceError(503, NOT_CONNECTED)
        if only not in (None, ""):
            typed = [
                field.get("name")
                for field in spec.get("inputs") or []
                if isinstance(field, dict) and field.get("role") != "check"
            ]
            if only not in typed:
                raise ServiceError(400, f"The skill has no typed field '{only}'.")
        probes = research.plan_probes(spec, example)
        if only not in (None, ""):
            probes = [p for p in probes if p["id"] == "as_demonstrated" or p.get("field") == only]
        self.research = {
            "skill": name,
            "running": True,
            "total": len(probes),
            "done": 0,
            "found": 0,
            "now": "",
            "error": "",
            "tried": [],
        }
        self._research_task = asyncio.create_task(self._research_run(name, probes))
        return dict(self.research)

    def _research_busy(self) -> str:
        """Stricter than screen_user: a paused queue's waiting records count too."""
        if isinstance(self.teach, dict) and self.teach.get("name"):
            return f"A demonstration of '{self.teach['name']}' is being recorded."
        if self.current:
            return "A record is being entered."
        waiting = self.store.counts().get("queued", 0)
        if waiting == 1:
            return "1 record waits in the queue to be entered."
        if waiting > 1:
            return f"{waiting} records wait in the queue to be entered."
        return ""

    async def _research_run(self, name: str, probes: list[dict]) -> None:
        progress = self.research if isinstance(self.research, dict) else {}
        batch = "research-" + secrets.token_hex(4)
        app = _skill_app(self._read_spec(name))
        try:
            for probe in probes:
                progress["now"] = str(probe.get("why") or "")
                if probe.get("reset"):
                    await self.link.call("launch_app", apps.launch(app, True), timeout=30)
                job = self.submit(name, probe["record"], batch=batch)
                job = await self.wait(job["id"], self.research_timeout)
                status = job.get("status")
                if status in ("queued", "running"):
                    if status == "queued":
                        self.store.update(job["id"], status="dismissed")
                    progress["error"] = (
                        f"Experiment '{probe['id']}' did not finish in 3 minutes; "
                        "the battery stopped."
                    )
                    return
                rule = None
                if probe["id"] == "as_demonstrated" and status != "ok":
                    self._close_probe(job)
                    progress["tried"].append(_tried(probe, job, None))
                    progress["done"] += 1
                    progress["error"] = (
                        f"The record as demonstrated was not accepted ({status}: "
                        f"{job.get('message') or ''}), so the other experiments would mean nothing."
                    )
                    return
                rule = research.rule_from(probe, job)
                if rule is not None:
                    spec = self._read_spec(name)
                    if spec is not None:
                        spec["rules"] = research.merge_rules(spec.get("rules") or [], [rule])
                        self._write_spec(name, spec)
                    progress["found"] += 1
                progress["tried"].append(_tried(probe, job, rule))
                progress["done"] += 1
                if status in ("needs_review", "error"):
                    self._close_probe(job)
                    await self._quiet_reset(app)
        except Exception as exc:
            progress["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            await self._quiet_reset(app)
            progress["running"] = False
            progress["now"] = ""

    def _close_probe(self, job: dict) -> None:
        """An experiment is nobody's open case."""
        if job.get("status") in ("needs_review", "error"):
            try:
                self.dismiss(job["id"])
            except ServiceError:
                pass

    async def _quiet_reset(self, app: dict) -> None:
        try:
            await self.link.call("launch_app", apps.launch(app, True), timeout=30)
        except Exception:
            pass

    # --- rules and words ----------------------------------------------------------------

    def add_rule(self, name: str, body: dict) -> dict:
        """A rule from a person or an agent, only with a record that shows it."""
        spec = self._read_spec(name) if isinstance(name, str) else None
        if spec is None:
            raise ServiceError(404, f"No skill named '{name}'. Teach it first.")
        record_id = str(body.get("record") or "")
        field = body.get("field") or None
        if field is not None and _field(spec, str(field)) is None:
            raise ServiceError(400, f"The skill has no field '{field}'.")
        meaning = body.get("meaning") or ""
        if not isinstance(meaning, str):
            raise ServiceError(400, "The meaning is text.")
        if len(meaning) > MEANING_LIMIT:
            raise ServiceError(400, f"A meaning is at most {MEANING_LIMIT} characters.")
        given_id = str(body.get("id") or "").strip()
        proposed = {
            "id": given_id or "observed",
            "field": field,
            "app_says": body.get("app_says") or "",
            "evidence": {"record": record_id or None},
        }
        job = self.store.get(record_id) if record_id else None
        try:
            research.check_evidence(proposed, job, name)
        except research.EvidenceRefused as exc:
            raise ServiceError(422, str(exc)) from exc
        probe = {
            "id": given_id or "observed",
            "field": field,
            "tried": {},
            "why": str(body.get("what") or ""),
            "record": job["record"],
        }
        rule = research.rule_from(probe, job)
        if rule is None:
            raise ServiceError(
                422,
                f"Record {record_id} ended '{job.get('status')}', so it shows no refusal, "
                "question or difference.",
            )
        if given_id:
            rule["id"] = given_id
        rule["meaning"] = meaning
        spec["rules"] = research.merge_rules(spec.get("rules") or [], [rule])
        self._write_spec(name, spec)
        return rule

    def describe(self, name: str, body: dict) -> dict:
        """Words only: never bindings, conversions or steps."""
        spec = self._read_spec(name) if isinstance(name, str) else None
        if spec is None:
            raise ServiceError(404, f"No skill named '{name}'. Teach it first.")
        title = body.get("title")
        description = body.get("description")
        fields = body.get("fields") or {}
        if not isinstance(fields, dict):
            raise ServiceError(400, "fields is an object of field names and meanings.")
        for label, value, limit in (
            ("A title", title, TITLE_LIMIT),
            ("A description", description, DESCRIPTION_LIMIT),
        ):
            if value is not None and not isinstance(value, str):
                raise ServiceError(400, f"{label} is text.")
            if isinstance(value, str) and len(value) > limit:
                raise ServiceError(400, f"{label} is at most {limit} characters.")
        names = [
            str(item.get("name"))
            for item in spec.get("inputs") or []
            if isinstance(item, dict) and item.get("name")
        ]
        for field, meaning in fields.items():
            if field not in names:
                raise ServiceError(
                    400,
                    f"The skill has no field '{field}'. Its fields are: {', '.join(names)}.",
                )
            if not isinstance(meaning, str):
                raise ServiceError(400, f"The meaning of '{field}' is text.")
            if len(meaning) > MEANING_LIMIT:
                raise ServiceError(400, f"A field meaning is at most {MEANING_LIMIT} characters.")
        words = spec.get("words") if isinstance(spec.get("words"), dict) else {}
        words = {
            "title": words.get("title") or "",
            "description": words.get("description") or "",
            "fields": dict(words.get("fields") or {}),
        }
        if isinstance(title, str):
            words["title"] = title
        if isinstance(description, str):
            words["description"] = description
        words["fields"].update(fields)
        spec["words"] = words
        if words["title"]:
            spec["title"] = words["title"]
        if words["description"]:
            spec["description"] = words["description"]
        for item in spec.get("inputs") or []:
            if isinstance(item, dict) and item.get("name") in words["fields"]:
                item["description"] = words["fields"][item["name"]]
        self._write_spec(name, spec)
        return words

    # --- what is on the screen ----------------------------------------------------------

    async def screen(self, process: str = DEMO_APP["process"], app: object = None) -> dict:
        if app not in (None, ""):
            process = _named_app(app)["process"]
        if isinstance(self.teach, dict) and self.teach.get("name"):
            raise ServiceError(
                409,
                f"The screen is in use. A demonstration of '{self.teach['name']}' is being "
                "recorded. Try again when it is free.",
            )
        if not self.link.connected:
            raise ServiceError(503, NOT_CONNECTED)
        reply = await self.link.call("inspect", {"process": process}, timeout=30)
        blob = reply.get("blob") if isinstance(reply, dict) else None
        snapshot = self._read_trace_blob(blob)
        return _controls_now(snapshot)

    async def screenshot(self) -> dict:
        if not self.link.connected:
            raise ServiceError(503, NOT_CONNECTED)
        reply = await self.link.call("screenshot", {}, timeout=30)
        blob = reply.get("blob") if isinstance(reply, dict) else ""
        return {"blob": str(blob or "")}

    # --- a standalone description for callers -------------------------------------------

    def openapi(self, name: str, base_url: str) -> dict:
        spec = self._read_spec(name) if isinstance(name, str) else None
        if spec is None:
            raise ServiceError(404, f"No skill named '{name}'. Teach it first.")
        return openapi_document(name, spec, understand.json_schema(spec), base_url)

    def _read_example(self, name: str) -> object:
        path = self.settings.skills / name / "example.json"
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            return None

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


def _named_app(name: object) -> dict:
    try:
        return apps.get(name)
    except apps.UnknownApp as exc:
        raise ServiceError(400, str(exc)) from None


def _skill_app(spec: dict | None) -> dict:
    """The application a skill was taught on; the demo application if the skill names none."""
    app = (spec or {}).get("app") if isinstance(spec, dict) else None
    if not isinstance(app, dict) or not str(app.get("process") or "").strip():
        return dict(DEMO_APP)
    return app


def _checked_app(app: object) -> dict:
    chosen = DEMO_APP if app is None else app
    if not isinstance(chosen, dict):
        raise ServiceError(400, EXE_UNDER_DIST)
    exe = chosen.get("exe")
    process = chosen.get("process")
    if not isinstance(exe, str) or _EXE_UNDER_DIST.fullmatch(exe) is None or ".." in exe:
        raise ServiceError(400, EXE_UNDER_DIST)
    if not isinstance(process, str) or process.strip() == "" or any(mark in process for mark in "\\/:."):
        raise ServiceError(400, EXE_UNDER_DIST)
    return {"exe": exe, "process": process}


def _call_enrich(enrich, contract: dict, trace: object, example: object, settings) -> object:
    """Call whichever enrich is on the module: the four-argument one, or (contract, settings)."""
    count = getattr(getattr(enrich, "__code__", None), "co_argcount", 4)
    if count >= 4:
        return enrich(contract, trace, example, settings)
    return enrich(contract, settings)


def _kept_rules(rules: object, contract: dict) -> list:
    names = {
        field.get("name")
        for field in contract.get("inputs") or []
        if isinstance(field, dict) and isinstance(field.get("name"), str)
    }
    kept = []
    for rule in rules or []:
        if not isinstance(rule, dict):
            continue
        field = rule.get("field")
        if field not in (None, "") and field not in names:
            continue
        kept.append(rule)
    return kept


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _write_json(path: Path, payload: object) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _research_running(progress: object) -> bool:
    if isinstance(progress, str):
        return bool(progress)
    return isinstance(progress, dict) and bool(progress.get("running"))


def _research_label(progress: object) -> str:
    """The skill under experiment while a battery runs; empty once it has ended."""
    if not _research_running(progress):
        return ""
    if isinstance(progress, str):
        return progress
    label = progress.get("skill") or progress.get("name") or ""
    return str(label) if label else ""


def _tried(probe: dict, job: dict, rule: dict | None) -> dict:
    return {
        "id": probe.get("id"),
        "field": probe.get("field"),
        "status": job.get("status"),
        "message": job.get("message") or "",
        "rule": rule.get("id") if rule else None,
        "record": job.get("id"),
    }


def _controls_now(snapshot: dict) -> dict:
    """The trace's snapshot form, reduced to what a person reads. Offscreen controls dropped."""
    windows = []
    for window in snapshot.get("windows") or []:
        if not isinstance(window, dict):
            continue
        controls = []
        for control in window.get("controls") or []:
            if not isinstance(control, dict) or control.get("offscreen"):
                continue
            rect = control.get("rect")
            if isinstance(rect, list) and len(rect) == 4 and (rect[2] <= 0 or rect[3] <= 0):
                continue
            controls.append(
                {
                    "id": control.get("automation_id") or "",
                    "type": control.get("control_type") or "",
                    "label": control.get("name") or "",
                    "value": control.get("value"),
                    "enabled": bool(control.get("enabled", True)),
                    "options": list(control.get("options") or []),
                }
            )
        windows.append(
            {
                "key": window.get("key") or "",
                "title": window.get("title") or "",
                "main": bool(window.get("main")),
                "controls": controls,
            }
        )
    return {"windows": windows}


OUTCOME_SENTENCE = (
    "Outcomes: ok means the application confirmed the record (see message and reference); "
    "rejected means it refused the record in its own words; needs_review means a person must "
    "look at it; error is a technical failure."
)


def openapi_document(name: str, spec: dict, schema: dict, base_url: str) -> dict:
    """OpenAPI 3.1 for this one skill's /run and /batch. No external reference."""
    title = str(spec.get("title") or name)
    description = str(spec.get("description") or "").strip()
    if description and not description.endswith("."):
        description += "."
    description = (description + " " + OUTCOME_SENTENCE).strip()
    result = {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "status": {"type": "string", "enum": list(OUTCOMES)},
            "message": {"type": "string"},
            "reference": {"type": "string"},
        },
        "required": ["id", "status"],
    }
    batch_result = {
        "type": "object",
        "properties": {
            "batch": {"type": "string"},
            "count": {"type": "integer"},
            "jobs": {"type": "array", "items": {"$ref": "#/components/schemas/Result"}},
        },
    }
    refused = {
        "description": "Refused, with a sentence in detail.",
        "content": {
            "application/json": {
                "schema": {"type": "object", "properties": {"detail": {"type": "string"}}}
            }
        },
    }
    return {
        "openapi": "3.1.0",
        "info": {"title": title, "description": description, "version": "1"},
        "servers": [{"url": base_url.rstrip("/")}],
        "paths": {
            f"/api/skills/{name}/run": {
                "post": {
                    "operationId": f"run_{name}",
                    "summary": f"Enter one record: {title}",
                    "parameters": [
                        {
                            "name": "wait",
                            "in": "query",
                            "schema": {"type": "boolean", "default": True},
                            "description": "Wait for the outcome before answering.",
                        },
                        {
                            "name": "timeout",
                            "in": "query",
                            "schema": {"type": "integer", "default": 90},
                            "description": "Seconds to wait at most.",
                        },
                    ],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/Record"}
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "The record, after its outcome or still queued.",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Result"}
                                }
                            },
                        },
                        "400": refused,
                        "404": refused,
                    },
                }
            },
            f"/api/skills/{name}/batch": {
                "post": {
                    "operationId": f"batch_{name}",
                    "summary": f"Queue many records: {title}",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "array",
                                    "items": {"$ref": "#/components/schemas/Record"},
                                }
                            },
                            "text/csv": {"schema": {"type": "string"}},
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "The queued records.",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/BatchResult"}
                                }
                            },
                        },
                        "400": refused,
                        "404": refused,
                    },
                }
            },
        },
        "components": {
            "schemas": {"Record": schema, "Result": result, "BatchResult": batch_result}
        },
    }
