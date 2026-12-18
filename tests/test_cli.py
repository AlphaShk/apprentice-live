"""Command line: build, learn and the lines printed when the service is down."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from apprentice.cli import main


def _isolate(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("APPRENTICE_VAR", str(tmp_path / "var"))
    monkeypatch.setenv("APPRENTICE_SKILLS", str(tmp_path / "skills"))
    monkeypatch.setenv("APPRENTICE_LLM", "off")
    monkeypatch.setenv("XAI_API_KEY", "")


def test_build_skips_a_folder_without_a_project(monkeypatch, capsys, tmp_path):
    (tmp_path / "guest" / "legacy_app").mkdir(parents=True)
    (tmp_path / "guest" / "legacy_app" / "FibuEingang.csproj").write_text("<Project />")
    (tmp_path / "guest" / "recorder").mkdir()
    monkeypatch.setattr("apprentice.cli.repo_root", lambda: tmp_path)
    monkeypatch.setattr(shutil, "which", lambda name: "dotnet")

    def _run(cmd, **kwargs):
        class Result:
            returncode = 0
            stdout = ""
            stderr = ""

        return Result()

    monkeypatch.setattr(subprocess, "run", _run)
    with pytest.raises(SystemExit) as caught:
        main(["build"])
    assert caught.value.code == 0
    out = capsys.readouterr().out
    assert "guest/recorder: no project yet, skipped." in out
    assert "built:" in out


def test_build_without_dotnet_prints_the_install_sentence(monkeypatch, capsys):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(SystemExit) as caught:
        main(["build"])
    assert caught.value.code == 1
    err = capsys.readouterr().err
    assert "The dotnet SDK is not installed." in err
    assert "winget install Microsoft.DotNet.SDK.8" in err


def test_learn_with_no_saved_trace(monkeypatch, tmp_path, capsys):
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr("apprentice.cli._request", lambda *args, **kwargs: (None, ""))
    with pytest.raises(SystemExit) as caught:
        main(["learn", "book_invoice"])
    assert caught.value.code == 1
    err = capsys.readouterr().err
    assert err.strip() == "No saved trace for 'book_invoice'. Give one with --trace FILE."


def test_learn_with_trace_prints_the_inputs(monkeypatch, tmp_path, capsys):
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr("apprentice.cli._request", lambda *args, **kwargs: (None, ""))
    import apprentice.compiler as compiler
    import apprentice.understand as understand

    def _analyze(trace, example, name, title):
        return {
            "name": name,
            "steps": [{"do": "press"}, {"do": "type"}],
            "inputs": [
                {
                    "name": "invoice_date",
                    "label": "BelDat",
                    "control": {"automation_id": "Text4"},
                    "transform": [{"op": "date"}],
                }
            ],
            "understanding": {"engine": "stand-in"},
            "notes": ["from the trace"],
        }

    monkeypatch.setattr(understand, "analyze", _analyze, raising=False)
    monkeypatch.setattr(
        compiler,
        "compile_script",
        lambda spec: "# Compiled test\n",
        raising=False,
    )
    trace = tmp_path / "trace.json"
    trace.write_text(json.dumps({"events": [1]}), encoding="utf-8")
    with pytest.raises(SystemExit) as caught:
        main(["learn", "book_invoice", "--trace", str(trace)])
    assert caught.value.code == 0
    out = capsys.readouterr().out
    assert "invoice_date -> BelDat (Text4): date ? -> ?" in out
    assert "steps: 2" in out
    assert "engine: stand-in" in out
    assert "note: from the trace" in out
    assert "note: Model reading skipped: the model is off." in out


def test_service_down_prints_the_start_sentence(monkeypatch, tmp_path, capsys):
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr("apprentice.cli._request", lambda *args, **kwargs: (None, ""))
    with pytest.raises(SystemExit) as caught:
        main(["guest", "update"])
    assert caught.value.code == 1
    err = capsys.readouterr().err
    assert "The service is not running on port" in err
    assert "Start it: apprentice serve" in err


def test_http_error_prints_the_detail_sentence(monkeypatch, tmp_path, capsys):
    _isolate(monkeypatch, tmp_path)
    detail = "The screen is in use. A record is being entered. Try again when it is free."
    monkeypatch.setattr(
        "apprentice.cli._request",
        lambda *args, **kwargs: (409, json.dumps({"detail": detail})),
    )
    with pytest.raises(SystemExit) as caught:
        main(["guest", "update"])
    assert caught.value.code == 1
    assert capsys.readouterr().err.strip() == detail


def test_help_lists_the_four_commands_in_order(capsys):
    with pytest.raises(SystemExit) as caught:
        main(["--help"])
    assert caught.value.code == 0
    text = capsys.readouterr().out
    positions = [text.index(name) for name in ("serve", "build", "guest", "learn")]
    assert positions == sorted(positions)


def test_no_command_prints_the_help_and_exits_2(capsys):
    with pytest.raises(SystemExit) as caught:
        main([])
    assert caught.value.code == 2
    text = capsys.readouterr().err
    positions = [text.index(name) for name in ("serve", "build", "guest", "learn")]
    assert positions == sorted(positions)
