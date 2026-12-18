"""Scripted people teach, replay, run the sample CSV and review on the real guest.

Everything goes through the running service, as a person at the page would: the selftest
never talks to the worker except through `/guest/dev/*`, which is how the scripted person
(`guest/tests/demo_human.ps1`) gets its turn at the keyboard while the recorder watches.
"""

from __future__ import annotations

import json
import shutil
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

from apprentice.config import Settings, guest_token, load_settings

MAIN_SKILL = "selftest_invoice"

# Field name -> AutomationId of the control a demonstration of data/example_record.json binds.
EXPECTED_BINDINGS = {
    "supplier_no": "Text1",
    "supplier_name": "Text2",
    "invoice_no": "Text3",
    "invoice_date": "Text4",
    "net_amount": "Text5",
    "gross_amount": "Text6",
    "vat_rate": "Combo1",
    "payment_terms": "Combo2",
    "cost_center": "Text7",
    "iban": "Text8",
    "description": "Text9",
    "payment_block": "Check1",
}

# Arguments of demo_human.ps1 for each way of working. hasty types before the recorder has
# looked; typos corrects a wrong character in every field.
STYLES = {
    "tab": "-Style tab",
    "mouse": "-Style mouse",
    "keys": "-Style keys",
    "hasty": "-Style tab -KeyDelayMs 5 -PauseMs 0",
    "typos": "-Style tab -KeyDelayMs 180 -PauseMs 500 -Typos",
}
OTHER_STYLES = ("mouse", "keys", "hasty", "typos")

# One entry per row of data/invoices.csv, in order: the outcome and a word that must appear
# in the message, the problems or the application's question.
EXPECTED_ROWS = [
    ("ok", ""),
    ("ok", ""),
    ("ok", ""),
    ("ok", ""),
    ("ok", ""),
    ("ok", ""),
    ("ok", ""),
    ("rejected", "E012"),
    ("rejected", "E002"),
    ("rejected", "E013"),
    ("rejected", "E015"),
    ("needs_review", "format"),
    ("needs_review", "NET14"),
    ("needs_review", "Brutto"),
    ("needs_review", "W101"),
    ("needs_review", "Holzbau"),
]

TERMINAL = {"ok", "rejected", "needs_review", "error", "dismissed"}


class SelftestAbort(Exception):
    """A step failed in a way that makes the later steps meaningless."""


@dataclass
class Report:
    failures: list[str] = field(default_factory=list)
    out: Callable[[str], None] = print

    def check(self, ok: bool, text: str) -> bool:
        self.out(f"  {'ok  ' if ok else 'FAIL'} {text}")
        if not ok:
            self.failures.append(text)
        return ok

    def say(self, text: str) -> None:
        self.out(text)


class Service:
    """HTTP to the local service. Every /guest/ path gets the token header."""

    def __init__(self, settings: Settings) -> None:
        self.base = f"http://127.0.0.1:{settings.port}"
        self.token = guest_token(settings)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(
        self,
        method: str,
        path: str,
        payload: object = None,
        text: str | None = None,
        timeout: float = 300,
    ) -> object:
        data = None
        headers: dict[str, str] = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif text is not None:
            data = text.encode("utf-8")
            headers["Content-Type"] = "text/csv; charset=utf-8"
        if path.startswith("/guest/"):
            headers["X-Apprentice-Token"] = self.token
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=timeout) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raise SelftestAbort(f"{method} {path}: HTTP {exc.code}: {_detail(exc.read())}") from None
        except urllib.error.URLError:
            raise SelftestAbort(
                f"The service is not running on {self.base}. Start it: apprentice serve"
            ) from None
        return json.loads(body) if body else None

    def get(self, path: str, timeout: float = 30) -> object:
        return self.call("GET", path, timeout=timeout)

    def post(self, path: str, payload: object = None, timeout: float = 300) -> object:
        return self.call("POST", path, payload={} if payload is None else payload, timeout=timeout)

    def exec(self, command: str, timeout: float = 120) -> str:
        reply = self.post("/guest/dev/exec", {"command": command, "timeout": timeout}, timeout=timeout + 30)
        output = reply.get("output") if isinstance(reply, dict) else None
        return output if isinstance(output, str) else ""


def _detail(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace")
    try:
        body = json.loads(text)
    except json.JSONDecodeError:
        return text
    if isinstance(body, dict) and isinstance(body.get("detail"), str):
        return body["detail"]
    return text


# --- checks that need no guest ---------------------------------------------------------


def contract_problems(contract: dict, full: bool) -> list[str]:
    """What is wrong with a contract taught from the example record. Empty when it is right."""
    problems = []
    inputs = {
        str(item.get("name")): item
        for item in contract.get("inputs") or []
        if isinstance(item, dict)
    }
    for name, automation_id in EXPECTED_BINDINGS.items():
        item = inputs.get(name)
        if item is None:
            problems.append(f"the field '{name}' was not found")
            continue
        control = item.get("control") if isinstance(item.get("control"), dict) else {}
        bound = str(control.get("automation_id") or "")
        if bound != automation_id:
            problems.append(f"the field '{name}' is bound to '{bound}', not '{automation_id}'")
    if not full:
        return problems
    success = contract.get("success") if isinstance(contract.get("success"), dict) else {}
    if "gebucht" not in str(success.get("example") or ""):
        problems.append("the success signal is not the status bar's 'gebucht'")
    steps = [step for step in contract.get("steps") or [] if isinstance(step, dict)]
    if not steps or steps[0].get("do") != "press":
        problems.append("the first step is not pressing a button")
    if not steps or steps[-1].get("do") != "dialog":
        problems.append("the last step is not answering the confirmation")
    return problems


def row_problem(row: int, job: dict, expected: tuple[str, str]) -> str:
    """Why one bulk record did not end as expected; empty when it did."""
    status, needle = expected
    got = str(job.get("status") or "")
    data = job.get("data") if isinstance(job.get("data"), dict) else {}
    seen = " ".join(
        [
            str(job.get("message") or ""),
            json.dumps(job.get("problems") or [], ensure_ascii=False),
            str(data.get("question") or ""),
        ]
    )
    if got != status:
        return f"row {row}: expected {status}, got {got} ({job.get('message') or ''})"
    if needle and needle not in seen:
        return f"row {row}: {status} as expected, but '{needle}' is not in what it says ({seen[:160]})"
    return ""


# --- steps on the guest ----------------------------------------------------------------


class Selftest:
    def __init__(self, service: Service, settings: Settings, report: Report) -> None:
        self.service = service
        self.settings = settings
        self.report = report
        self.example = json.loads(
            (settings.root / "data" / "example_record.json").read_text(encoding="utf-8-sig")
        )
        self.taught: list[str] = []

    # step 1
    def worker(self, deploy: bool) -> bool:
        state = self.service.get("/api/state")
        guest = state.get("guest") if isinstance(state, dict) else {}
        if not (isinstance(guest, dict) and guest.get("connected")):
            self.report.check(False, "the Windows worker is connected")
            self.report.say(
                "Start it on Windows (start-worker.cmd), or pair it: apprentice guest pair"
            )
            return False
        self.report.check(True, "the Windows worker is connected")
        if deploy:
            self.wait_screen_free()
            reply = self.service.post("/guest/dev/update", {}, timeout=200)
            boot = str(reply.get("boot") or "") if isinstance(reply, dict) else ""
            self.report.check(bool(boot), "the current Windows files were sent and the worker came back")
        output = self.service.exec(
            "[Environment]::UserInteractive; (Get-Process -Id $PID).SessionId", timeout=30
        )
        words = output.split()
        interactive = len(words) >= 2 and words[0] == "True" and words[1] != "0"
        return self.report.check(
            interactive,
            "the worker runs in the signed-in person's desktop session (it can see the screen)",
        )

    def wait_screen_free(self, seconds: float = 120) -> None:
        deadline = time.monotonic() + seconds
        while True:
            state = self.service.get("/api/state")
            busy = isinstance(state, dict) and (state.get("screen") or state.get("teach"))
            if not busy:
                return
            if time.monotonic() >= deadline:
                raise SelftestAbort(f"The screen stayed in use for {int(seconds)} s: {state.get('screen')}")
            time.sleep(1)

    def reset_app(self) -> None:
        self.wait_screen_free()
        self.service.post("/api/app/launch", {"reset": True}, timeout=60)

    def teach(self, skill: str, style: str) -> dict | None:
        """One demonstration by the scripted person; the contract, or None."""
        self.reset_app()
        self.service.call("DELETE", f"/api/skills/{skill}")
        self.service.post(
            "/api/teach/start",
            {"name": skill, "example": self.example, "title": f"Selftest ({style})"},
            timeout=90,
        )
        self.taught.append(skill)
        started = time.monotonic()
        try:
            output = self.service.exec(
                f"& (Join-Path $script:Root 'guest\\tests\\demo_human.ps1') {STYLES[style]}",
                timeout=120,
            )
        except SelftestAbort:
            self.service.post("/api/teach/cancel")
            raise
        if "ERROR:" in output or "gebucht" not in output:
            self.service.post("/api/teach/cancel")
            first = output.strip().splitlines()[0] if output.strip() else "no output"
            self.report.check(False, f"{style}: the scripted person booked the example ({first})")
            return None
        self.report.check(True, f"{style}: the scripted person booked the example ({time.monotonic() - started:.0f} s)")
        # The recorder looks again 250 ms after the last input; let it see the status bar.
        time.sleep(1.0)
        contract = self.service.post("/api/teach/stop", timeout=120)
        return contract if isinstance(contract, dict) else None

    def check_contract(self, style: str, contract: dict | None, full: bool) -> bool:
        if contract is None:
            return self.report.check(False, f"{style}: a contract was learned")
        problems = contract_problems(contract, full)
        what = "12 bindings" + (", success signal, first and last step" if full else "")
        return self.report.check(not problems, f"{style}: {what}" + (f" ({'; '.join(problems)})" if problems else ""))

    def replay(self, skill: str, style: str) -> bool:
        self.reset_app()
        started = time.monotonic()
        job = self.service.post(f"/api/skills/{skill}/run?wait=true&timeout=90", self.example, timeout=150)
        job = job if isinstance(job, dict) else {}
        took = time.monotonic() - started
        return self.report.check(
            job.get("status") == "ok",
            f"{style}: the example replays ok ({took:.0f} s; {job.get('status')}: {job.get('message') or ''})",
        )

    # step 4
    def bulk(self) -> list[dict]:
        self.reset_app()
        csv_text = (self.settings.root / "data" / "invoices.csv").read_text(encoding="utf-8-sig")
        reply = self.service.call("POST", f"/api/skills/{MAIN_SKILL}/batch", text=csv_text)
        ids = [str(job.get("id")) for job in (reply or {}).get("jobs") or [] if isinstance(job, dict)]
        self.report.check(len(ids) == len(EXPECTED_ROWS), f"bulk: {len(ids)} of {len(EXPECTED_ROWS)} rows queued")
        jobs = self.wait_jobs(ids, 300)
        for row, (job, expected) in enumerate(zip(jobs, EXPECTED_ROWS), start=1):
            problem = row_problem(row, job, expected)
            self.report.check(not problem, problem or f"row {row}: {expected[0]} {expected[1]}".rstrip())
        return jobs

    def wait_jobs(self, ids: list[str], seconds: float) -> list[dict]:
        deadline = time.monotonic() + seconds
        while True:
            jobs = [self.service.get(f"/api/jobs/{job_id}") for job_id in ids]
            jobs = [job if isinstance(job, dict) else {} for job in jobs]
            if all(job.get("status") in TERMINAL for job in jobs):
                return jobs
            state = self.service.get("/api/state")
            paused = state.get("paused") if isinstance(state, dict) else ""
            if paused:
                self.report.check(False, f"the queue went on by itself (it paused: {paused})")
                return jobs
            if time.monotonic() >= deadline:
                self.report.check(False, f"every record ended within {int(seconds)} s")
                return jobs
            time.sleep(2)

    # step 5
    def review(self, jobs: list[dict]) -> bool:
        asked = [job for job in jobs if isinstance(job.get("data"), dict) and job["data"].get("question")]
        if not asked:
            return self.report.check(False, "review: a record asks a question a person must answer")
        job = asked[0]
        question = str(job["data"]["question"])
        buttons = job["data"].get("buttons") or []
        if not buttons:
            return self.report.check(False, "review: the question offers buttons")
        press = buttons[0]["name"] if isinstance(buttons[0], dict) else str(buttons[0])
        self.service.post(
            f"/api/jobs/{job['id']}/retry",
            {"answer": {"question": question, "press": press, "always": True}},
        )
        done = self.wait_jobs([str(job["id"])], 120)[0]
        return self.report.check(
            done.get("status") == "ok",
            f"review: answered '{press}' for always, the record then booked "
            f"({done.get('status')}: {done.get('message') or ''})",
        )

    # step 7
    def clean_up(self, passed: bool) -> None:
        if not passed:
            self.report.say("The taught skills stay under skills/selftest_*/ for a look.")
            return
        keep = self.settings.var / "selftest"
        keep.mkdir(parents=True, exist_ok=True)
        for skill in dict.fromkeys(self.taught):
            trace = self.settings.skills / skill / "trace.json"
            if trace.is_file():
                shutil.copyfile(trace, keep / f"{skill}.json")
            self.service.call("DELETE", f"/api/skills/{skill}")
        self.service.exec(
            "Get-ChildItem -LiteralPath (Join-Path $script:Root 'skills') -Filter 'selftest_*' "
            "-Directory -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force",
            timeout=30,
        )
        self.service.post("/api/jobs/clear")
        self.reset_app()
        self.report.say(f"Traces kept in {keep}.")


def run(deploy: bool = True, style: str | None = None, report: Report | None = None) -> int:
    settings = load_settings()
    report = report or Report()
    test = Selftest(Service(settings), settings, report)
    started = time.monotonic()
    try:
        report.say("1. Worker")
        if test.worker(deploy):
            if style:
                report.say(f"2. One way of working: {style}")
                skill = f"selftest_{style}"
                contract = test.teach(skill, style)
                if test.check_contract(style, contract, full=style == "tab"):
                    test.replay(skill, style)
            else:
                test.wait_screen_free()
                test.service.post("/api/jobs/clear")
                report.say("2. Teach (tab)")
                contract = test.teach(MAIN_SKILL, "tab")
                if test.check_contract("tab", contract, full=True):
                    report.say("3. Replay")
                    test.replay(MAIN_SKILL, "tab")
                    report.say("4. Bulk: data/invoices.csv")
                    jobs = test.bulk()
                    report.say("5. Review")
                    test.review(jobs)
                report.say("6. Other ways of working")
                for other in OTHER_STYLES:
                    skill = f"selftest_{other}"
                    if test.check_contract(other, test.teach(skill, other), full=False):
                        test.replay(skill, other)
    except SelftestAbort as exc:
        report.check(False, str(exc))
    passed = not report.failures
    try:
        test.clean_up(passed)
    except SelftestAbort as exc:
        report.check(False, f"clean-up: {exc}")
        passed = False
    minutes = (time.monotonic() - started) / 60
    if passed:
        report.say(f"SELFTEST PASSED ({minutes:.1f} min)")
        return 0
    report.say(f"SELFTEST FAILED ({len(report.failures)} checks)")
    return 1


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="apprentice selftest")
    parser.add_argument("--no-deploy", action="store_true", help="do not send the Windows files first")
    parser.add_argument("--style", choices=sorted(STYLES), default=None, help="only this way of working")
    args = parser.parse_args(argv)
    return run(deploy=not args.no_deploy, style=args.style)


if __name__ == "__main__":
    sys.exit(main())
