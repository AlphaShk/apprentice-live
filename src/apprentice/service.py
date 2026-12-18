"""Serial queue, screen guard, and the review step.

One record is on the screen at a time. Area B is called by module attribute at
the moment of use, so this file still imports while those modules are unfinished.
"""

from __future__ import annotations

import asyncio
import copy
import csv
import json
import re
import secrets
import shutil
import time
from io import StringIO
from pathlib import Path

from apprentice import compiler, llm, research, transforms, understand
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
DEMO_APP = {"exe": "dist\\FibuEingang.exe", "process": "FibuEingang"}
_EXE_UNDER_DIST = re.compile(r"^dist[\\/][^\\/:]+\.exe$")

# How long one experiment may take before the battery stops.
PROBE_SECONDS = 180
NO_EXAMPLE = "The skill has no example record to vary. Teach it with one."
TITLE_LIMIT = 80
DESCRIPTION_LIMIT = 400
MEANING_LIMIT = 300
JOB_STATUSES = ["queued", "running", "ok", "rejected", "needs_review", "error", "dismissed"]
OUTCOMES = (
    "The status says how it ended: ok means the application took the record and reference "
    "holds the number it gave; rejected means the application refused it, in its own words "
    "in message; needs_review means a person has to decide; error means the worker could not "
    "operate the application; queued and running mean it has not ended yet."
)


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
        self._research_task: asyncio.Task | None = None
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
        tasks = [task for task in (self._research_task, self._task) if task is not None]
        self._task = None
        self._research_task = None
        for task in tasks:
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
        checked = _checked_app(app)
        # The session is stored only after both commands succeed.
        await self.link.call(
            "launch_app",
            {"exe": checked["exe"], "process": checked["process"], "reset": False},
            timeout=30,
        )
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

    # --- the researcher's battery ---------------------------------------------------------

    async def research_start(self, name: str, only: object = None) -> dict:
        """Start the battery in the background and return its progress at once."""
        self._require_skill_name(name)
        spec = self._read_spec(name)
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
            raise ServiceError(422, NO_EXAMPLE)
        running = _research_label(self.research)
        if running:
            raise ServiceError(409, f"The researcher is running experiments on '{running}' already.")
        busy = self._busy_for_research()
        if busy:
            raise ServiceError(409, f"The screen is in use. {busy} Try again when it is free.")
        if not self.link.connected:
            raise ServiceError(503, NOT_CONNECTED)
        probes = research.plan_probes(spec, example)
        if only not in (None, ""):
            typed = {
                field.get("name")
                for field in spec.get("inputs") or []
                if isinstance(field, dict) and field.get("role") != "check"
            }
            if not isinstance(only, str) or only not in typed:
                raise ServiceError(400, f"The skill has no typed field '{only}'.")
            probes = [probe for probe in probes if probe["id"] == "as_demonstrated" or probe.get("field") == only]
        self.research = {
            "skill": name,
            "running": True,
            "total": len(probes),
            "done": 0,
            "found": 0,
            "now": (probes[0].get("why") or "") if probes else "",
            "error": "",
            "tried": [],
        }
        self._research_task = asyncio.create_task(self._battery(name, probes, self.research))
        return copy.deepcopy(self.research)

    def _busy_for_research(self) -> str:
        """Stricter than screen_user: a paused queue with records in it still counts."""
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

    async def _battery(self, name: str, probes: list[dict], progress: dict) -> None:
        batch = f"research-{secrets.token_hex(4)}"
        unclean = False
        cancelled = False
        try:
            for probe in probes:
                progress["now"] = probe.get("why") or probe["id"]
                if probe.get("reset") or unclean:
                    await self.link.call("launch_app", {"reset": True})
                    unclean = False
                job = self.submit(name, probe["record"], batch=batch)
                job = await self.wait(job["id"], PROBE_SECONDS)
                status = str(job.get("status") or "")
                if status in ("queued", "running"):
                    progress["error"] = (
                        f"Experiment '{probe['id']}' did not finish in 3 minutes; the battery stopped."
                    )
                    break
                rule = research.rule_from(probe, job)
                if rule is not None:
                    spec = self._read_spec(name) or {}
                    spec["rules"] = research.merge_rules(spec.get("rules") or [], [rule])
                    self._write_spec(name, spec, script_changed=False)
                    progress["found"] += 1
                message = str(job.get("message") or "")
                progress["tried"].append(
                    {
                        "id": probe["id"],
                        "field": probe.get("field"),
                        "status": status,
                        "message": message,
                        "rule": rule["id"] if rule is not None else None,
                    }
                )
                progress["done"] += 1
                if status in ("needs_review", "error"):
                    self.dismiss(job["id"])
                    unclean = True
                if probe["id"] == "as_demonstrated" and status != "ok":
                    progress["error"] = (
                        f"The record as demonstrated was not accepted ({status}: {message}), "
                        "so the other experiments would mean nothing."
                    )
                    break
        except asyncio.CancelledError:
            cancelled = True
            progress["error"] = "The service stopped during the experiments."
            raise
        except Exception as exc:
            progress["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            if not cancelled:
                try:
                    await self.link.call("launch_app", {"reset": True})
                except Exception:
                    pass
            progress["running"] = False
            progress["now"] = ""

    # --- rules and words ------------------------------------------------------------------

    def add_rule(self, name: str, body: dict) -> dict:
        """A rule someone proposes, kept only if a record of this skill shows the app saying it."""
        spec = self._spec_or_404(name)
        meaning = body.get("meaning", "")
        if meaning is None:
            meaning = ""
        if not isinstance(meaning, str):
            raise ServiceError(400, "A meaning is text.")
        if len(meaning) > MEANING_LIMIT:
            raise ServiceError(400, f"A meaning is at most {MEANING_LIMIT} characters.")
        record = body.get("record")
        job = self.store.get(record) if isinstance(record, str) and record else None
        proposed = {"evidence": {"record": record}, "app_says": body.get("app_says")}
        try:
            research.check_evidence(proposed, job, name)
        except research.EvidenceRefused as exc:
            raise ServiceError(422, str(exc)) from exc
        probe = {
            "id": body.get("id") or "observed",
            "field": body.get("field") or None,
            "tried": {},
            "why": body.get("what") or "",
            "record": job["record"],
        }
        rule = research.rule_from(probe, job)
        if rule is None:
            raise ServiceError(
                422,
                f"Record {record} shows the application taking the record, so there is no rule in it.",
            )
        if body.get("id"):
            rule["id"] = str(body["id"])
        rule["meaning"] = meaning
        spec["rules"] = research.merge_rules(spec.get("rules") or [], [rule])
        self._write_spec(name, spec, script_changed=False)
        return rule

    def describe(self, name: str, body: dict) -> dict:
        """Title, description and field meanings. Nothing a script acts on changes."""
        spec = self._spec_or_404(name)
        words = spec.get("words") if isinstance(spec.get("words"), dict) else {}
        words = copy.deepcopy(words)
        for key, label, limit in (
            ("title", "A title", TITLE_LIMIT),
            ("description", "A description", DESCRIPTION_LIMIT),
        ):
            if key not in body or body[key] is None:
                continue
            if not isinstance(body[key], str):
                raise ServiceError(400, f"{label} is text.")
            if len(body[key]) > limit:
                raise ServiceError(400, f"{label} is at most {limit} characters.")
            words[key] = body[key]
        fields = body.get("fields")
        if fields is not None:
            if not isinstance(fields, dict):
                raise ServiceError(400, "fields is an object of field names and their meanings.")
            names = [
                field.get("name")
                for field in spec.get("inputs") or []
                if isinstance(field, dict) and isinstance(field.get("name"), str)
            ]
            for field_name, text in fields.items():
                if field_name not in names:
                    raise ServiceError(
                        400,
                        f"The skill has no field '{field_name}'. Its fields are: {', '.join(names)}.",
                    )
                if not isinstance(text, str):
                    raise ServiceError(400, f"A field meaning is text ('{field_name}').")
                if len(text) > MEANING_LIMIT:
                    raise ServiceError(
                        400,
                        f"A field meaning is at most {MEANING_LIMIT} characters ('{field_name}').",
                    )
            merged = dict(words.get("fields") or {})
            merged.update(fields)
            words["fields"] = merged
        spec["words"] = words
        _apply_words(spec, words)
        self._write_spec(name, spec)
        try:
            script = compiler.compile_script(spec)
        except Exception:
            script = None
        if isinstance(script, str) and script:
            self._write_script(name, script)
        return {
            "title": spec.get("title") or "",
            "description": spec.get("description") or "",
            "fields": dict(words.get("fields") or {}),
        }

    # --- looking at the screen ------------------------------------------------------------

    async def screen(self, process: str | None = None) -> dict:
        """The windows and controls the worker sees now, offscreen controls left out."""
        if isinstance(self.teach, dict) and self.teach.get("name"):
            self._refuse_if_screen_busy()
        if not self.link.connected:
            raise ServiceError(503, NOT_CONNECTED)
        reply = await self.link.call("inspect", {"process": process or DEMO_APP["process"]})
        blob = reply.get("blob") if isinstance(reply, dict) else None
        snapshot = self._read_blob_json(blob, "The screen could not be read")
        if isinstance(snapshot.get("initial"), dict):
            snapshot = snapshot["initial"]
        windows = []
        for window in snapshot.get("windows") or []:
            if not isinstance(window, dict):
                continue
            controls = []
            for control in window.get("controls") or []:
                if not isinstance(control, dict) or not _on_screen(control):
                    continue
                options = control.get("options")
                controls.append(
                    {
                        "id": control.get("automation_id") or "",
                        "type": control.get("control_type") or "",
                        "label": control.get("name") or "",
                        "value": control.get("value"),
                        "enabled": control.get("enabled"),
                        "options": list(options) if isinstance(options, list) else [],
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

    async def screenshot(self) -> dict:
        if not self.link.connected:
            raise ServiceError(503, NOT_CONNECTED)
        reply = await self.link.call("screenshot", {})
        blob = reply.get("blob") if isinstance(reply, dict) else None
        if not isinstance(blob, str) or not blob:
            raise ServiceError(502, "The worker took no screenshot.")
        return {"blob": blob}

    # --- a standalone API description for one skill ---------------------------------------

    def openapi(self, name: str, base_url: str) -> dict:
        spec = self._spec_or_404(name)
        title = str(spec.get("title") or name)
        description = str(spec.get("description") or "").strip()
        about = f"{description} {OUTCOMES}" if description else OUTCOMES
        error = {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}}
        return {
            "openapi": "3.1.0",
            "info": {"title": title, "version": str(spec.get("created") or "1"), "description": about},
            "servers": [{"url": base_url.rstrip("/")}],
            "paths": {
                f"/api/skills/{name}/run": {
                    "post": {
                        "operationId": f"run_{name}",
                        "summary": f"{title}: enter one record through the application.",
                        "parameters": [
                            {
                                "name": "wait",
                                "in": "query",
                                "required": False,
                                "description": "Wait for the outcome. With false the queued record comes back at once.",
                                "schema": {"type": "boolean", "default": True},
                            },
                            {
                                "name": "timeout",
                                "in": "query",
                                "required": False,
                                "description": "Seconds to wait for the outcome before the record is returned as it stands.",
                                "schema": {"type": "integer", "default": 90},
                            },
                        ],
                        "requestBody": {
                            "required": True,
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Record"}}},
                        },
                        "responses": {
                            "200": {
                                "description": "The record and how it ended.",
                                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Result"}}},
                            },
                            "400": {"description": "The record is not a JSON object.", **error},
                            "404": {"description": "The skill is not there.", **error},
                        },
                    }
                },
                f"/api/skills/{name}/batch": {
                    "post": {
                        "operationId": f"batch_{name}",
                        "summary": f"{title}: queue many records, entered one after another.",
                        "requestBody": {
                            "required": True,
                            "content": {
                                "application/json": {
                                    "schema": {"type": "array", "items": {"$ref": "#/components/schemas/Record"}}
                                },
                                "text/csv": {"schema": {"type": "string"}},
                            },
                        },
                        "responses": {
                            "200": {
                                "description": "The queued records.",
                                "content": {
                                    "application/json": {
                                        "schema": {
                                            "type": "object",
                                            "properties": {
                                                "batch": {"type": "string"},
                                                "count": {"type": "integer"},
                                                "jobs": {"type": "array", "items": {"$ref": "#/components/schemas/Result"}},
                                            },
                                        }
                                    }
                                },
                            },
                            "400": {"description": "The batch is empty or not readable.", **error},
                            "404": {"description": "The skill is not there.", **error},
                        },
                    }
                },
            },
            "components": {
                "schemas": {
                    "Record": understand.json_schema(spec),
                    "Result": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "status": {"type": "string", "enum": list(JOB_STATUSES)},
                            "message": {"type": "string"},
                            "reference": {"type": "string"},
                        },
                        "required": ["id", "status"],
                    },
                    "Error": {
                        "type": "object",
                        "properties": {"detail": {"type": "string"}},
                        "required": ["detail"],
                    },
                }
            },
        }

    def _refuse_if_screen_busy(self) -> None:
        sentence = self.screen_user()
        if sentence:
            raise ServiceError(
                409,
                f"The screen is in use. {sentence} Try again when it is free.",
            )

    def _read_trace_blob(self, blob: object) -> dict:
        return self._read_blob_json(blob, "The recorder's trace could not be read", "trace")

    def _read_blob_json(self, blob: object, failed: str, what: str = "file") -> dict:
        name = blob if isinstance(blob, str) else ""
        path = self.settings.blobs / name
        try:
            if (
                not name
                or any(part in ("", ".", "..") for part in name.replace("\\", "/").split("/"))
                or path.resolve().parent != self.settings.blobs.resolve()
            ):
                raise OSError(f"no {what} file '{name}'")
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ServiceError(502, f"{failed}: {exc}") from exc
        if not isinstance(loaded, dict):
            raise ServiceError(502, f"{failed}: the {what} was not a JSON object.")
        return loaded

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
                if isinstance(old["words"], dict):
                    _apply_words(contract, old["words"])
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
        self._write_script(name, script)

    def _write_script(self, name: str, script: str) -> None:
        folder = self._skill_dir(name)
        if folder is None:
            raise ServiceError(400, SKILL_NAMES)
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
        example = self._read_example(name)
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
            "research": copy.deepcopy(self.research),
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

    def _spec_or_404(self, name: str) -> dict:
        self._require_skill_name(name)
        spec = self._read_spec(name)
        if spec is None:
            raise ServiceError(404, f"No skill named '{name}'. Teach it first.")
        return spec

    def _read_example(self, name: str) -> object:
        folder = self._skill_dir(name)
        if folder is None:
            return None
        path = folder / "example.json"
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8-sig"))

    def _write_spec(self, name: str, spec: dict, script_changed: bool = True) -> None:
        """Save skill.json. Rules are not in the script, so saving them keeps the pushed copy."""
        folder = self._skill_dir(name)
        if folder is None:
            raise ServiceError(400, SKILL_NAMES)
        folder.mkdir(parents=True, exist_ok=True)
        text = json.dumps(spec, ensure_ascii=False, indent=2) + "\n"
        (folder / "skill.json").write_text(text, encoding="utf-8")
        if script_changed:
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


def _research_label(research: object) -> str:
    """The skill under experiment, or "" when no battery is running."""
    if isinstance(research, str) and research:
        return research
    if isinstance(research, dict) and research.get("running", True):
        label = research.get("skill") or research.get("name") or ""
        return str(label) if label else ""
    return ""


def _apply_words(spec: dict, words: dict) -> None:
    """Words reach the title, the description and field descriptions, nothing else."""
    if isinstance(words.get("title"), str):
        spec["title"] = words["title"]
    if isinstance(words.get("description"), str):
        spec["description"] = words["description"]
    meanings = words.get("fields")
    if not isinstance(meanings, dict):
        return
    for field in spec.get("inputs") or []:
        if isinstance(field, dict) and isinstance(meanings.get(field.get("name")), str):
            field["description"] = meanings[field["name"]]


def _on_screen(control: dict) -> bool:
    if control.get("offscreen") is True:
        return False
    rect = control.get("rect")
    if not isinstance(rect, (list, tuple)) or len(rect) < 4:
        return True
    try:
        return float(rect[2]) > 0 and float(rect[3]) > 0
    except (TypeError, ValueError):
        return True
