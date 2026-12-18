"""mcp, connect and lab on the command line, with the service's answers faked."""

from __future__ import annotations

import json
import re

import pytest

from apprentice import cli

SPEC = {
    "title": "Book an incoming invoice",
    "description": "One supplier invoice.",
    "app": {"process": "FibuEingang"},
    "inputs": [
        {"name": "supplier_no", "role": "input"},
        {"name": "supplier_name", "role": "check"},
        {"name": "iban", "role": "input"},
    ],
    "rules": [
        {
            "id": "E012",
            "field": "iban",
            "outcome": "rejected",
            "app_says": "Fehler E012: IBAN ungültig (Prüfziffer).",
            "meaning": "",
            "tried": {"iban": "AT001904300234573201"},
            "what": "the same account number with wrong check digits",
            "evidence": {"record": "abc123"},
        }
    ],
}
EXAMPLE = {"supplier_no": "4711", "supplier_name": "Holzbau Maier GmbH", "iban": "AT611904300234573201"}


class FakeService:
    """Answers _request the way the service would; records every call."""

    def __init__(self, spec=None, run_job=None, state=None, down=False):
        self.spec = spec or SPEC
        self.run_job = run_job or {"id": "j1", "status": "ok", "message": "Beleg 2026-000001 gebucht.", "reference": "2026-000001", "data": {}}
        self.state = state or {"screen": "", "teach": None, "guest": {"connected": True}}
        self.down = down
        self.calls: list[tuple[str, str, object]] = []

    def __call__(self, method, url, token=None, payload=None, timeout=300):
        path = re.sub(r"^http://127\.0\.0\.1:\d+", "", url)
        self.calls.append((method, path, payload))
        if self.down:
            return None, ""
        if path == "/api/state":
            return 200, json.dumps(self.state)
        if path.startswith("/api/skills/book_invoice/run"):
            return 200, json.dumps({**self.run_job, "record": payload})
        if path == "/api/skills/book_invoice":
            return 200, json.dumps({"spec": self.spec, "example": EXAMPLE, "schema": {}, "script": ""})
        if path.startswith("/api/skills/"):
            return 404, json.dumps({"detail": "No skill named 'other'. Teach it first."})
        if path == "/guest/dev/exec":
            return 200, json.dumps({"output": "style keys: status bar shows: Beleg 2026-000001 gebucht.\n"})
        if path == "/api/lab/screenshot":
            return 200, json.dumps({"blob": "shot-1.png"})
        if path == "/api/teach/start":
            return 200, json.dumps({"name": "x"})
        if path.endswith("/dismiss") or path == "/api/app/launch":
            return 200, json.dumps({"ok": True})
        if path.split("?")[0] == "/api/lab/screen":
            return 200, json.dumps({"windows": [{"title": "FIBU-EINGANG", "main": True, "controls": [
                {"id": "Text1", "type": "Edit", "label": "LiefNr:", "value": "4711", "enabled": True, "options": []},
                {"id": "Combo1", "type": "ComboBox", "label": "USt:", "value": "", "enabled": False, "options": ["0 %", "20 % Normalsatz"]},
            ]}]})
        return 404, json.dumps({"detail": "No such route."})


def _main(argv, monkeypatch, service):
    monkeypatch.setattr(cli, "_request", service)
    with pytest.raises(SystemExit) as stopped:
        cli.main(argv)
    return stopped.value.code


def test_help_lists_the_eight_commands(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    assert "{serve,build,guest,learn,mcp,connect,lab,selftest}" in out


def test_connect_prints_only_local_addresses(monkeypatch, capsys):
    assert _main(["connect", "book_invoice"], monkeypatch, FakeService()) == 0
    out = capsys.readouterr().out
    hosts = set(re.findall(r"https?://([^:/\s]+)", out))
    assert hosts == {"127.0.0.1"}
    assert "/api/skills/book_invoice/openapi.json" in out
    assert "[mcp_servers.apprentice]" in out and "tool: book_invoice" in out
    assert '- E012, refused: "Fehler E012: IBAN ungültig (Prüfziffer)."' in out
    assert '"supplier_no": "4711"' in out


def test_connect_unknown_skill(monkeypatch, capsys):
    assert _main(["connect", "other"], monkeypatch, FakeService()) == 1
    assert "No skill named 'other'" in capsys.readouterr().err


def test_service_down(monkeypatch, capsys):
    assert _main(["lab", "rules", "book_invoice"], monkeypatch, FakeService(down=True)) == 1
    assert "The service is not running on port" in capsys.readouterr().err
    assert _main(["mcp", "--list"], monkeypatch, FakeService(down=True)) == 1


def test_lab_try_refuses_a_real_application(monkeypatch, capsys):
    service = FakeService(spec={**SPEC, "app": {"process": "Notepad"}})
    assert _main(["lab", "try", "book_invoice", "--set", "iban=X"], monkeypatch, service) == 1
    assert "'Notepad' is not one (APPRENTICE_SANDBOX_APPS)" in capsys.readouterr().err
    assert not any("/run" in path for _, path, _ in service.calls)


def test_lab_try_changes_and_dismisses(monkeypatch, capsys):
    job = {"id": "j9", "status": "needs_review", "message": "W101", "data": {"question": "Trotzdem buchen?", "buttons": ["Yes", "No"]}}
    service = FakeService(run_job=job)
    code = _main(
        ["lab", "try", "book_invoice", "--set", 'iban="0012"', "--set", "supplier_no=4799", "--reset"],
        monkeypatch,
        service,
    )
    assert code == 0
    sent = next(payload for method, path, payload in service.calls if "/run" in path)
    assert sent == {"supplier_no": 4799, "iban": "0012"}  # the check field is left out
    paths = [path for _, path, _ in service.calls]
    assert paths.index("/api/app/launch") < next(i for i, p in enumerate(paths) if "/run" in p)
    assert "/api/jobs/j9/dismiss" in paths
    assert "was dismissed" in capsys.readouterr().out


def test_lab_try_keep(monkeypatch):
    job = {"id": "j9", "status": "needs_review", "message": "x", "data": {}}
    service = FakeService(run_job=job)
    assert _main(["lab", "try", "book_invoice", "--keep"], monkeypatch, service) == 0
    assert not any(path.endswith("/dismiss") for _, path, _ in service.calls)


def test_lab_person_runs_the_scripted_person_in_the_worker(monkeypatch, capsys):
    service = FakeService()
    assert _main(["lab", "person", "--style", "keys"], monkeypatch, service) == 0
    sent = [payload for method, path, payload in service.calls if path == "/guest/dev/exec"]
    assert sent and sent[0]["command"].endswith("demo_human.ps1' -Style keys")
    assert "gebucht" in capsys.readouterr().out


def test_lab_person_refused_while_the_screen_is_busy(monkeypatch, capsys):
    service = FakeService(state={"screen": "A record is being entered.", "teach": None})
    assert _main(["lab", "person"], monkeypatch, service) == 1
    assert capsys.readouterr().err.strip() == (
        "The screen is in use. A record is being entered. Try again when it is free."
    )


def test_lab_look(monkeypatch, capsys):
    assert _main(["lab", "look"], monkeypatch, FakeService()) == 0
    out = capsys.readouterr().out
    assert "Text1  Edit  LiefNr: = 4711" in out
    assert "Combo1  ComboBox  USt: (disabled)  options: 0 % | 20 % Normalsatz" in out


def test_lab_rules(monkeypatch, capsys):
    assert _main(["lab", "rules", "book_invoice"], monkeypatch, FakeService()) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == 'E012 rejected (iban): "Fehler E012: IBAN ungültig (Prüfziffer)."'
    assert out[1] == '  tried: iban = "AT001904300234573201" (the same account number with wrong check digits)'
    assert out[2] == "  evidence: record abc123"


# --- --app: the second application ---------------------------------------------------------


def test_lab_open_and_look_name_the_application(monkeypatch, capsys):
    service = FakeService()
    assert _main(["lab", "open", "--reset"], monkeypatch, service) == 0
    assert _main(["lab", "open", "--app", "acme", "--reset"], monkeypatch, service) == 0
    assert _main(["lab", "look", "--app", "acme"], monkeypatch, service) == 0
    assert _main(["lab", "look"], monkeypatch, service) == 0
    assert service.calls == [
        ("POST", "/api/app/launch", {"reset": True}),
        ("POST", "/api/app/launch", {"reset": True, "app": "acme"}),
        ("GET", "/api/lab/screen?app=acme", None),
        ("GET", "/api/lab/screen", None),
    ]


def test_lab_watch_and_shot_name_the_application(monkeypatch, tmp_path):
    monkeypatch.setenv("APPRENTICE_VAR", str(tmp_path / "var"))

    class Opener:
        def open(self, request, timeout=None):
            class Response:
                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    return False

                def read(self):
                    return b"png"

            return Response()

    monkeypatch.setattr(cli.urllib.request, "build_opener", lambda *handlers: Opener())
    service = FakeService()
    assert _main(["lab", "watch", "start", "new_customer", "--app", "acme"], monkeypatch, service) == 0
    assert _main(["lab", "shot", "--app", "acme"], monkeypatch, service) == 0
    assert service.calls == [
        ("POST", "/api/teach/start", {"name": "new_customer", "example": None, "title": "", "app": "acme"}),
        ("POST", "/api/app/launch", {"reset": False, "app": "acme"}),
        ("POST", "/api/lab/screenshot", None),
    ]


def test_lab_try_resets_the_skills_own_application(monkeypatch):
    monkeypatch.setenv("APPRENTICE_SANDBOX_APPS", "AcmeBM2003")
    service = FakeService(spec={**SPEC, "app": {"process": "AcmeBM2003"}})
    assert _main(["lab", "try", "book_invoice", "--reset"], monkeypatch, service) == 0
    assert ("POST", "/api/app/launch", {"reset": True, "app": "acme"}) in service.calls


def test_an_unknown_application_is_refused(monkeypatch, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["lab", "open", "--app", "sap"])
    assert stopped.value.code == 2
    assert "invalid choice: 'sap'" in capsys.readouterr().err
