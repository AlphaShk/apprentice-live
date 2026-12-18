"""The voice gateway (issue #25) against a fake service (httpx MockTransport): the key, every
route, decide for each kind, a slow record, the allow-list, check, renderings, the call log."""

from __future__ import annotations

import copy
import csv
import json
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from apprentice import understand
from apprentice.voice import backend as backend_mod
from apprentice.voice import gateway as gw
from apprentice.voice.backend import Backend, allowed
from apprentice.voice.calllog import CallLog
from apprentice.voice.render import Renderer

ROOT = Path(__file__).resolve().parent.parent
KEY = "test-voice-key"
EXAMPLE = json.loads((ROOT / "data" / "example_record.json").read_text(encoding="utf-8"))
with (ROOT / "data" / "invoices.csv").open(encoding="utf-8", newline="") as fh:
    ROWS = list(csv.DictReader(fh))

W101 = "W101: Betrag über Freigabegrenze (10.000,00).\r\nTrotzdem buchen?"
E012 = "Fehler E012: IBAN ungültig (Prüfziffer)."
RULES = [
    {"id": "E012", "field": "iban", "outcome": "rejected", "app_says": E012},
    {"id": "E002", "field": "supplier_no", "outcome": "rejected",
     "app_says": "Fehler E002: Lieferant 9998 nicht im Stamm."},
]


def row(n: int) -> dict:
    return dict(ROWS[n - 1])


@pytest.fixture(scope="module")
def base_spec():
    trace = json.loads((ROOT / "tests" / "traces" / "real_tab.json").read_text(encoding="utf-8"))
    spec = understand.analyze(trace, EXAMPLE, "book_invoice")
    spec["rules"] = copy.deepcopy(RULES)
    return spec


class FakeService:
    """The service's public API in memory. `after_retry[id]` is what a retried job becomes,
    after `ticks` reads of the job (each read is one poll)."""

    def __init__(self, spec: dict):
        self.spec = spec
        self.jobs: dict[str, dict] = {}
        self.after_retry: dict[str, dict] = {}
        self.ticks = 0
        self.requests: list[tuple[str, str, object]] = []
        self.run_result: dict | None = None
        self.retry_status = 200
        self.down = False
        self._pending: dict[str, int] = {}

    def add(self, job_id: str, record: dict, status: str, **fields) -> dict:
        job = {"id": job_id, "skill": "book_invoice", "status": status, "record": record,
               "problems": [], "message": "", "data": {}, "stage": "app", "reference": "",
               "created": f"2026-12-18T13:00:{len(self.jobs):02d}Z", "finished": ""}
        job.update(fields)
        job["finished"] = job["finished"] or job["created"]
        self.jobs[job_id] = job
        return job

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down")
        path = request.url.path
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, path, body))
        parts = path.strip("/").split("/")
        if request.method == "GET" and path == "/api/jobs":
            status = request.url.params.get("status")
            found = [j for j in self.jobs.values() if j["status"] == status]
            return httpx.Response(200, json=list(reversed(found)))
        if parts[:2] == ["api", "jobs"] and len(parts) >= 3:
            job = self.jobs.get(parts[2])
            if job is None:
                return httpx.Response(404, json={"detail": "No such job."})
            if request.method == "GET":
                left = self._pending.get(job["id"])
                if left is not None:
                    if left <= 0:
                        job.update(self.after_retry[job["id"]])
                        del self._pending[job["id"]]
                    else:
                        self._pending[job["id"]] = left - 1
                return httpx.Response(200, json=job)
            if parts[3] == "retry":
                if self.retry_status != 200:
                    return httpx.Response(self.retry_status, json={"detail": "No good"})
                if "record" in body:
                    job["record"] = body["record"]
                job.update(status="queued", problems=[], message="", data={})
                if job["id"] in self.after_retry:
                    self._pending[job["id"]] = self.ticks
                return httpx.Response(200, json=job)
            if parts[3] == "dismiss":
                job["status"] = "dismissed"
                return httpx.Response(200, json=job)
        if parts[:2] == ["api", "skills"]:
            if parts[2] != "book_invoice":
                return httpx.Response(404, json={"detail": "No such skill."})
            if request.method == "GET" and len(parts) == 3:
                return httpx.Response(200, json={"spec": self.spec, "script": "",
                                                 "schema": {"type": "object", "x": 1},
                                                 "example": {}})
            if request.method == "POST" and parts[3:] == ["run"]:
                return httpx.Response(200, json=self.run_result or {})
        return httpx.Response(599, json={"detail": "the fake has no such route"})


class FakeTranslate:
    def __init__(self):
        self.calls: list[str] = []

    async def __call__(self, text: str, lang: str) -> str:
        self.calls.append(text)
        return {"Ja": "Yes", "Nein": "No"}.get(text, f"[en] {text}")


@pytest.fixture
def service(base_spec):
    return FakeService(copy.deepcopy(base_spec))


def make_client(service, tmp_path, translate=None, settings=None, **kw):
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(json.dumps(settings if settings is not None else {
        "book_invoice": {"app_language": "de",
                         "summary_fields": ["supplier_name", "invoice_no", "net_amount"],
                         "never_always": ["*Freigabe*"]}}), encoding="utf-8")
    gateway = gw.Gateway(
        key=KEY,
        backend=Backend(8765, transport=httpx.MockTransport(service.handler)),
        renderer=Renderer(translate),
        calllog=CallLog(tmp_path / "voice.sqlite"),
        settings_path=settings_path,
        decide_wait=kw.get("decide_wait", 2.0),
        answer_limit=kw.get("answer_limit", 5.0),
        poll=kw.get("poll", 0.01),
    )
    client = TestClient(gw.create_app(gateway), headers={"X-Voice-Key": KEY})
    client.gateway = gateway
    return client


@pytest.fixture
def client(service, tmp_path):
    return make_client(service, tmp_path)


def intake(service, job_id, record):
    _values, problems = understand.prepare(service.spec, record)
    return service.add(job_id, record, "needs_review", stage="intake", problems=problems,
                       message=problems[0]["message"])


def mismatch(service, job_id, record, field, app_value):
    return service.add(job_id, record, "needs_review", message="The app shows something else.",
                       data={"field": field, "label": "Brutto", "app_value": app_value,
                             "sent_value": "650,00"})


def question(service, job_id, record, text=W101):
    return service.add(job_id, record, "needs_review", message=text,
                       data={"question": text, "buttons": ["Ja", "Nein"], "declined_with": "Nein"})


def booked(reference="B-1"):
    return {"status": "ok", "message": "Gebucht.", "reference": reference}


def posts(service):
    return [(m, p, b) for m, p, b in service.requests if m == "POST"]


# --- the key ---------------------------------------------------------------------------------

@pytest.mark.parametrize("headers", [{}, {"X-Voice-Key": ""}, {"X-Voice-Key": "wrong"},
                                     {"X-Voice-Key": KEY + "x"}])
def test_key_refused(service, tmp_path, headers):
    gateway = make_client(service, tmp_path).gateway
    client = TestClient(gw.create_app(gateway), headers=headers)
    for method, path in [("GET", "/voice/health"), ("GET", "/voice/cases?route=expert"),
                         ("POST", "/voice/calls"), ("GET", "/nowhere")]:
        response = client.request(method, path)
        assert response.status_code == 401
        assert response.json() == {"ok": False, "say": gw.NO_KEY}
    assert service.requests == []


def test_key_accepted(client):
    response = client.get("/voice/health")
    assert response.status_code == 200
    assert response.json() == {"ok": True, "say": "The voice gateway is up."}


def test_no_key_no_gateway(service, tmp_path):
    gateway = make_client(service, tmp_path).gateway
    gateway.key = ""
    with pytest.raises(ValueError):
        gw.create_app(gateway)


def test_main_refuses_to_start_without_a_key(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(gw, "voice_config", lambda: gw.VoiceConfig(key="", port=8770, service_port=8765))
    with pytest.raises(SystemExit) as stopped:
        gw.main()
    assert stopped.value.code == 2
    assert "APPRENTICE_VOICE_KEY" in capsys.readouterr().err


def test_voice_config_reads_env_and_defaults(tmp_path):
    (tmp_path / ".env").write_text('APPRENTICE_VOICE_KEY="k1"\nVOICE_PORT="9001"\n', encoding="utf-8")
    assert gw.voice_config(tmp_path, {}) == gw.VoiceConfig(key="k1", port=9001, service_port=8765)
    assert gw.voice_config(tmp_path, {"APPRENTICE_VOICE_KEY": "k2", "APPRENTICE_PORT": "9"}) == \
        gw.VoiceConfig(key="k2", port=9001, service_port=9)
    assert gw.voice_config(tmp_path / "none", {}) == gw.VoiceConfig(key="", port=8770, service_port=8765)


def test_only_the_contract_routes_exist(client):
    for method, path in [("GET", "/docs"), ("GET", "/openapi.json"), ("GET", "/voice"),
                         ("DELETE", "/voice/cases/abc"), ("POST", "/voice/health"),
                         ("GET", "/api/jobs")]:
        response = client.request(method, path)
        assert response.status_code == 404, path
        assert response.json() == {"ok": False, "say": gw.NO_ROUTE}


# --- cases -----------------------------------------------------------------------------------

def test_cases_by_route_with_renderings(service, tmp_path):
    translate = FakeTranslate()
    client = make_client(service, tmp_path, translate)
    intake(service, "a12", row(12))
    intake(service, "a13", row(13))
    question(service, "a15", row(15))
    service.add("a08", row(8), "rejected", message=E012)
    service.add("a10", row(10), "rejected", message="Fehler E013: Beleg EN-88213 für Lieferant 4712 bereits gebucht.")
    service.add("a01", row(1), "ok")
    expert = client.get("/voice/cases", params={"route": "expert"}).json()
    assert expert["ok"] is True and expert["say"] == "2 records need you."
    assert [c["id"] for c in expert["cases"]] == ["a13", "a15"]  # oldest first
    w101 = expert["cases"][1]
    assert w101["text"] == W101 and w101["text_en"] == f"[en] {W101}"
    assert [(o["say"], o["say_en"], o["send"]) for o in w101["options"]] == [
        ("Ja", "Yes", "Ja"), ("Nein", "No", "Nein")]
    assert expert["cases"][0]["text_en"] is None  # the service's own sentence is not rendered
    submitter = client.get("/voice/cases", params={"route": "submitter"}).json()
    assert [c["id"] for c in submitter["cases"]] == ["a12", "a08"]
    assert submitter["cases"][1]["text_en"] == f"[en] {E012}"
    assert set(translate.calls) == {W101, "Ja", "Nein", E012}


def test_cases_without_a_model_have_no_renderings(service, client):
    question(service, "a15", row(15))
    case = client.get("/voice/cases", params={"route": "expert"}).json()["cases"][0]
    assert case["text_en"] is None and all(o["say_en"] is None for o in case["options"])


def test_cases_need_a_route(client):
    for params in ({}, {"route": "boss"}):
        response = client.get("/voice/cases", params=params)
        assert response.status_code == 422 and response.json()["say"] == gw.BAD_ROUTE


def test_cases_when_nothing_waits(client):
    assert client.get("/voice/cases", params={"route": "expert"}).json() == {
        "ok": True, "say": "Nothing needs you right now.", "cases": []}


def test_cases_skip_a_skill_the_service_no_longer_has(service, client):
    intake(service, "a13", row(13))
    service.jobs["a13"]["skill"] = "gone_skill"
    assert client.get("/voice/cases", params={"route": "expert"}).json()["cases"] == []


def test_one_case(service, client):
    intake(service, "a13", row(13))
    answer = client.get("/voice/cases/a13").json()
    assert answer["ok"] is True and answer["case"]["kind"] == "unmapped"
    assert answer["say"] == "Bäckerei Schuster, BS-1211, 48.00 needs a decision."


def test_one_case_missing_or_not_waiting(service, client):
    service.add("a01", row(1), "ok")
    assert client.get("/voice/cases/a01").status_code == 404
    response = client.get("/voice/cases/ffff")
    assert response.status_code == 404 and response.json()["say"] == "There is no record ffff."
    response = client.get("/voice/cases/..%2Fteach")
    assert response.status_code == 404
    assert all(allowed(m, p) for m, p, _ in service.requests)


# --- decide, for each kind -------------------------------------------------------------------

def test_decide_format(service, client):
    intake(service, "a12", row(12))
    service.after_retry["a12"] = booked("B-12")
    answer = client.post("/voice/cases/a12/decide", json={
        "option": "2026-12-03", "always": False, "call_id": "c1", "heard": "December"}).json()
    assert answer["ok"] is True and answer["status"] == "ok" and answer["reference"] == "B-12"
    assert posts(service) == [("POST", "/api/jobs/a12/retry",
                               {"record": {**row(12), "invoice_date": "2026-12-03"}})]


def test_decide_missing(service, client):
    intake(service, "a20", {**row(1), "iban": ""})
    service.after_retry["a20"] = booked()
    client.post("/voice/cases/a20/decide", json={"value": "AT483200000012345864"})
    assert posts(service)[0][2] == {"record": {**row(1), "iban": "AT483200000012345864"}}


def test_decide_unmapped(service, client):
    intake(service, "a13", row(13))
    service.after_retry["a13"] = booked()
    client.post("/voice/cases/a13/decide", json={"option": "14 Tage netto", "always": False})
    assert posts(service)[0][2] == {"mapping": {"field": "payment_terms", "code": "NET14",
                                                "option": "14 Tage netto"}}


def test_decide_question(service, client):
    question(service, "a15", row(15))
    service.after_retry["a15"] = booked()
    client.post("/voice/cases/a15/decide", json={"option": "Ja", "always": False})
    assert posts(service)[0][2] == {"answer": {"question": W101, "press": "Ja", "always": False}}


def test_decide_mismatch_use_application(service, client):
    mismatch(service, "a14", row(14), "gross_amount", "600,00")
    service.after_retry["a14"] = booked()
    client.post("/voice/cases/a14/decide", json={"option": "use_application"})
    assert posts(service)[0][2] == {"record": {**row(14), "gross_amount": "600.00"}}


def test_decide_mismatch_hold_dismisses(service, client):
    mismatch(service, "a14", row(14), "gross_amount", "600,00")
    answer = client.post("/voice/cases/a14/decide", json={"option": "hold"}).json()
    assert posts(service) == [("POST", "/api/jobs/a14/dismiss", None)]
    assert answer["status"] == "dismissed" and answer["say"] == "It is on hold; nothing was entered."


def test_decide_refused_fixable(service, tmp_path):
    client = make_client(service, tmp_path, FakeTranslate())
    service.add("a08", row(8), "rejected", message=E012)
    service.after_retry["a08"] = {"status": "rejected", "message": E012}
    answer = client.post("/voice/cases/a08/decide", json={"value": "AT483200000012345866"}).json()
    assert posts(service)[0][2] == {"record": {**row(8), "iban": "AT483200000012345866"}}
    assert answer["status"] == "rejected" and answer["message"] == E012
    assert answer["message_en"] == f"[en] {E012}"


def test_decide_that_leads_to_the_next_question(service, client):
    intake(service, "a30", {**row(15), "invoice_date": "03/12/2026"})
    service.after_retry["a30"] = {"status": "needs_review", "message": W101,
                                  "data": {"question": W101, "buttons": ["Ja", "Nein"]}}
    answer = client.post("/voice/cases/a30/decide", json={"option": "2026-12-03"}).json()
    assert answer["status"] == "needs_review" and answer["say"] == "It needs one more decision."
    assert answer["case"]["kind"] == "question"


# --- decide refusals -------------------------------------------------------------------------

def test_decide_refusals_send_nothing(service, client):
    question(service, "a15", row(15))
    for body, say in [({"option": "Vielleicht"}, "That is not one of the choices"),
                      ({"option": "Ja", "always": True}, "cannot be remembered"),
                      ({"value": "Ja"}, "I need one of the choices")]:
        response = client.post("/voice/cases/a15/decide", json=body)
        assert response.status_code == 422 and say in response.json()["say"]
        assert response.json()["ok"] is False
    assert posts(service) == []
    outcomes = [d["outcome"] for d in client.gateway.calllog.decisions()]
    assert outcomes == ["refused 422"] * 3


def test_decide_a_record_no_longer_waiting(service, client):
    service.add("a01", row(1), "ok")
    response = client.post("/voice/cases/a01/decide", json={"option": "Ja"})
    assert response.status_code == 409
    assert response.json() == {"ok": False, "say": "This record was already decided."}
    assert posts(service) == []


def test_decide_when_the_service_says_still_queued(service, client):
    question(service, "a15", row(15))
    service.retry_status = 409
    response = client.post("/voice/cases/a15/decide", json={"option": "Ja"})
    assert response.status_code == 409 and response.json()["say"] == "This record was already decided."


def test_decide_when_the_service_refuses_the_mapping(service, client):
    intake(service, "a13", row(13))
    service.retry_status = 400
    response = client.post("/voice/cases/a13/decide", json={"option": "14 Tage netto"})
    assert response.status_code == 422 and response.json()["say"] == "No good."


def test_decide_bad_json(service, client):
    question(service, "a15", row(15))
    response = client.post("/voice/cases/a15/decide", content=b"{nope",
                           headers={"content-type": "application/json"})
    assert response.status_code == 400 and response.json()["say"] == gw.NOT_JSON


# --- a slow record ---------------------------------------------------------------------------

def test_a_slow_record_answers_running_in_time(service, tmp_path):
    client = make_client(service, tmp_path, decide_wait=0.3, poll=0.05)
    question(service, "a15", row(15))
    service.after_retry["a15"] = booked("B-15")
    service.ticks = 10_000  # never finishes while decide waits
    started = time.monotonic()
    answer = client.post("/voice/cases/a15/decide", json={"option": "Ja"}).json()
    assert time.monotonic() - started < 2
    assert answer == {"ok": True, "status": "running", "id": "a15", "say": gw.RUNNING}
    assert client.gateway.calllog.decisions()[0]["outcome"] == "running"
    service.ticks = 0
    service._pending["a15"] = 0
    record = client.get("/voice/records/a15").json()
    assert record["status"] == "ok" and record["reference"] == "B-15"


def test_the_contract_waits(service):
    assert gw.DECIDE_WAIT == 35.0 and gw.ANSWER_LIMIT < 40


def test_every_answer_comes_in_time(service, tmp_path, monkeypatch):
    client = make_client(service, tmp_path, answer_limit=0.2)

    async def slow(*_a, **_k):
        import asyncio
        await asyncio.sleep(5)

    monkeypatch.setattr(gw, "_open_cases", slow)
    started = time.monotonic()
    response = client.get("/voice/cases", params={"route": "expert"})
    assert time.monotonic() - started < 2
    assert response.status_code == 504 and response.json() == {"ok": False, "say": gw.TOO_SLOW}


def test_records_route(service, client):
    service.add("a01", row(1), "ok", reference="B-1")
    service.add("a02", row(2), "running")
    assert client.get("/voice/records/a01").json()["say"] == "It is entered; the reference is B-1."
    assert client.get("/voice/records/a02").json()["status"] == "running"
    assert client.get("/voice/records/ffff").status_code == 404


# --- the allow-list --------------------------------------------------------------------------

def test_the_allow_list_cannot_be_left():
    for method, path in [("POST", "/api/teach/start"), ("POST", "/api/jobs/clear"),
                         ("DELETE", "/api/skills/book_invoice"), ("GET", "/guest/poll"),
                         ("POST", "/api/skills/book_invoice/research"),
                         ("POST", "/api/skills/book_invoice/rules"), ("POST", "/api/queue/resume"),
                         ("GET", "/api/lab/screen"), ("POST", "/api/app/launch"),
                         ("GET", "/api/jobs/a1/../../teach"), ("PUT", "/api/skills/book_invoice")]:
        assert not allowed(method, path), path
    for method, path in [("GET", "/api/jobs"), ("GET", "/api/jobs/a1"),
                         ("GET", "/api/skills/book_invoice"), ("POST", "/api/jobs/a1/retry"),
                         ("POST", "/api/jobs/a1/dismiss"), ("POST", "/api/skills/book_invoice/run")]:
        assert allowed(method, path), path


def test_backend_refuses_before_sending(service):
    import asyncio
    backend = Backend(8765, transport=httpx.MockTransport(service.handler))
    with pytest.raises(backend_mod.NotAllowed):
        asyncio.run(backend._send("POST", "/api/teach/start"))
    for bad in ("../teach", "a1/retry", "A1", ""):
        with pytest.raises(backend_mod.ServiceRefused):
            asyncio.run(backend.job(bad))
    with pytest.raises(backend_mod.ServiceRefused):
        asyncio.run(backend.skill("../lab"))
    assert service.requests == []


def test_every_route_uses_only_allowed_calls(service, client):
    intake(service, "a12", row(12))
    intake(service, "a13", row(13))
    question(service, "a15", row(15))
    mismatch(service, "a14", row(14), "gross_amount", "600,00")
    service.add("a08", row(8), "rejected", message=E012)
    for job_id in ("a12", "a13", "a15", "a08"):
        service.after_retry[job_id] = booked()
    service.run_result = {"id": "a40", "status": "ok", "reference": "B-40", "message": ""}
    client.get("/voice/health")
    client.get("/voice/cases", params={"route": "expert"})
    client.get("/voice/cases", params={"route": "submitter"})
    client.get("/voice/cases/a13")
    client.post("/voice/cases/a12/decide", json={"option": "2026-12-03"})
    client.post("/voice/cases/a13/decide", json={"option": "14 Tage netto"})
    client.post("/voice/cases/a15/decide", json={"option": "Nein"})
    client.post("/voice/cases/a14/decide", json={"option": "hold"})
    client.post("/voice/cases/a08/decide", json={"value": "AT483200000012345864"})
    client.get("/voice/records/a12")
    client.get("/voice/skills/book_invoice/schema")
    client.post("/voice/skills/book_invoice/check", json=row(1))
    client.post("/voice/skills/book_invoice/run", json=row(1))
    client.post("/voice/calls", json={"event": "start", "session": "s1", "route": "expert",
                                      "cases": ["a13"]})
    assert service.requests
    assert all(allowed(m, p) for m, p, _ in service.requests)


def test_service_down(service, client):
    service.down = True
    response = client.get("/voice/cases", params={"route": "expert"})
    assert response.status_code == 503 and response.json()["say"] == backend_mod.DOWN


# --- schema, check, run ----------------------------------------------------------------------

def test_schema(client):
    assert client.get("/voice/skills/book_invoice/schema").json() == {
        "ok": True, "say": "These are the fields of book_invoice.", "schema": {"type": "object", "x": 1}}
    response = client.get("/voice/skills/nothing/schema")
    assert response.status_code == 404 and response.json()["say"] == "There is no skill named nothing."


def test_check_runs_prepare_and_queues_nothing(service, client):
    good = client.post("/voice/skills/book_invoice/check", json=row(1)).json()
    assert good == {"ok": True, "say": "Everything fits; it can be sent.", "fits": True, "problems": []}
    bad = client.post("/voice/skills/book_invoice/check", json=row(13)).json()
    assert bad["fits"] is False and bad["problems"][0]["kind"] == "unmapped"
    assert bad["say"].startswith("One thing needs fixing first.")
    assert posts(service) == []
    response = client.post("/voice/skills/book_invoice/check", json=[1])
    assert response.status_code == 422 and response.json()["say"] == gw.NOT_A_RECORD


def test_check_before_prepare_exists(client, monkeypatch):
    monkeypatch.delattr(understand, "prepare")
    response = client.post("/voice/skills/book_invoice/check", json=row(1))
    assert response.status_code == 501 and response.json() == {"ok": False, "say": gw.NO_CHECK}


def test_run_proxies_with_wait(service, client):
    service.run_result = {"id": "a40", "status": "ok", "reference": "B-40", "message": "Gebucht."}
    answer = client.post("/voice/skills/book_invoice/run", json=row(1)).json()
    assert answer["status"] == "ok" and answer["reference"] == "B-40"
    method, path, body = posts(service)[0]
    assert (method, path, body) == ("POST", "/api/skills/book_invoice/run", row(1))
    run = [r for r in service.requests if r[1].endswith("/run")]
    assert run


def test_run_still_running(service, client):
    service.run_result = {"id": "a41", "status": "queued"}
    assert client.post("/voice/skills/book_invoice/run", json=row(1)).json() == {
        "ok": True, "status": "running", "id": "a41", "say": gw.RUNNING}


def test_run_sends_wait_and_timeout(service, tmp_path):
    seen = []
    original = service.handler

    def spy(request):
        seen.append(dict(request.url.params))
        return original(request)

    gateway = make_client(service, tmp_path).gateway
    gateway.backend = Backend(8765, transport=httpx.MockTransport(spy))
    client = TestClient(gw.create_app(gateway), headers={"X-Voice-Key": KEY})
    service.run_result = {"id": "a40", "status": "ok"}
    client.post("/voice/skills/book_invoice/run", json=row(1))
    assert seen[0]["wait"] == "true" and float(seen[0]["timeout"]) == gateway.decide_wait


# --- the call log ----------------------------------------------------------------------------

def test_calls_are_logged(client):
    start = client.post("/voice/calls", json={"event": "start", "session": "s1", "route": "expert",
                                              "cases": ["a13", "a15"]}).json()
    assert start["ok"] is True and start["say"] == "The call is logged as started."
    end = client.post("/voice/calls", json={"event": "end", "session": "s1", "reason": "done"}).json()
    assert end["say"] == "The call is logged as ended."
    call = client.gateway.calllog.calls()[0]
    assert call["cases"] == ["a13", "a15"] and call["reason"] == "done" and call["ended"]


def test_a_bad_call_event_is_422(client):
    response = client.post("/voice/calls", json={"event": "pause", "session": "s1"})
    assert response.status_code == 422 and response.json()["ok"] is False
    assert response.json()["say"].endswith(".")


def test_decisions_are_logged_with_their_outcome(service, client):
    intake(service, "a13", row(13))
    service.after_retry["a13"] = booked()
    client.post("/voice/cases/a13/decide", json={"option": "14 Tage netto", "always": False,
                                                 "call_id": "s1", "heard": "x" * 300})
    logged = client.gateway.calllog.decisions()[0]
    assert logged["case_id"] == "a13" and logged["call_id"] == "s1" and logged["kind"] == "unmapped"
    assert logged["option"] == "14 Tage netto" and logged["value"] is None
    assert logged["outcome"] == "ok" and len(logged["heard"]) == 200


# --- every answer carries ok and say ---------------------------------------------------------

def test_every_answer_has_ok_and_say(service, client):
    question(service, "a15", row(15))
    responses = [
        client.get("/voice/health"), client.get("/voice/cases", params={"route": "expert"}),
        client.get("/voice/cases/a15"), client.get("/voice/cases/ffff"),
        client.post("/voice/cases/a15/decide", json={"option": "nope"}),
        client.get("/voice/records/a15"), client.get("/voice/skills/book_invoice/schema"),
        client.post("/voice/skills/book_invoice/check", json=row(1)),
        client.post("/voice/calls", json={}), client.get("/nowhere"),
    ]
    for response in responses:
        body = response.json()
        assert isinstance(body["ok"], bool) and isinstance(body["say"], str) and body["say"]
