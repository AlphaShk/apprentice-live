"""The review page is served, and the simulated worker can be started by hand."""

import re
import sys
import threading
import time
from pathlib import Path

import httpx

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))

from apprentice.api import create_app
from apprentice.config import load_settings
from fake_guest import free_port, run_hand, serve_in_thread, stop_server

PAGE = Path(__file__).resolve().parents[1] / "src" / "apprentice" / "web" / "index.html"
AREAS = ("teach", "learned", "use", "records", "detail")
_LITERAL = re.compile(r"""(?P<q>["'`])(/api/[^"'`]*)(?P=q)""")


def _settings(tmp_path):
    return load_settings(
        root=tmp_path,
        environ={
            "APPRENTICE_VAR": str(tmp_path / "var"),
            "APPRENTICE_SKILLS": str(tmp_path / "skills"),
            "APPRENTICE_LLM": "off",
            "XAI_API_KEY": "",
            "APPRENTICE_PORT": "8765",
        },
    )


def _routes(app) -> set[str]:
    found = set()
    for route in app.routes:
        path = getattr(route, "path", "") or ""
        if path:
            found.add(re.sub(r"\{[^}]+\}", "{}", path))
    return found


def _fetch_paths(text: str) -> list[str]:
    paths = []
    for match in _LITERAL.finditer(text):
        raw = match.group(2).split("?", 1)[0]
        raw = re.sub(r"\$\{[^}]*\}", "{}", raw)
        paths.append(raw)
    return paths


def _known(path: str, routes: set[str]) -> bool:
    if path.rstrip("/") == "/api/skills/{}/research":
        return True
    if path in routes:
        return True
    stem = path.rstrip("/")
    return any(route == stem or route.startswith(stem + "/") for route in routes)


def test_page_is_served_without_a_cache(tmp_path):
    app = create_app(_settings(tmp_path))
    port = free_port()
    server = serve_in_thread(app, port)
    try:
        response = httpx.get(f"http://127.0.0.1:{port}/", timeout=5, trust_env=False)
    finally:
        stop_server(server)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    for area in AREAS:
        assert f'id="{area}"' in response.text


def test_page_keeps_to_its_own_machine():
    text = PAGE.read_text(encoding="utf-8")
    assert "http://" not in text
    assert "https://" not in text
    assert "innerHTML" not in text
    assert "alert(" not in text
    assert "<script src" not in text
    for area in AREAS:
        assert f'id="{area}"' in text


def test_every_fetch_path_is_a_route(tmp_path):
    app = create_app(_settings(tmp_path))
    routes = _routes(app)
    missing = [path for path in _fetch_paths(PAGE.read_text(encoding="utf-8")) if not _known(path, routes)]
    assert missing == []


def test_hand_worker_starts_and_stops(tmp_path, monkeypatch):
    monkeypatch.setenv("APPRENTICE_VAR", str(tmp_path / "var"))
    monkeypatch.setenv("APPRENTICE_SKILLS", str(tmp_path / "skills"))
    monkeypatch.setenv("APPRENTICE_LLM", "off")
    monkeypatch.setenv("XAI_API_KEY", "")
    app = create_app(load_settings())
    port = free_port()
    server = serve_in_thread(app, port)
    halt = threading.Event()
    thread = threading.Thread(target=run_hand, args=(port, halt), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        connected = False
        while time.monotonic() < deadline:
            body = httpx.get(f"http://127.0.0.1:{port}/api/state", timeout=2, trust_env=False).json()
            if body["guest"]["connected"]:
                connected = True
                break
            time.sleep(0.05)
        assert connected
    finally:
        halt.set()
        thread.join(timeout=5)
        stop_server(server)
        assert not thread.is_alive()
