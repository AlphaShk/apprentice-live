"""Guest HTTP: only_local, token, poll, blobs, pairing, and a fake worker."""

import json
import sys
import threading
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))

from apprentice.api import (
    LOCAL_ONLY,
    PAIRING_CLOSED,
    TOKEN_DETAIL,
    blob_path,
    create_app,
    parse_ifconfig,
)
from apprentice.cli import guest_pair, guest_status, pairing_text
from apprentice.config import load_settings
from apprentice.guestlink import GuestLink
from apprentice.store import Store
from fake_guest import FakeGuest, free_port, serve_in_thread, stop_server

IFCONFIG = """
vmnet1: flags=8863<UP> mtu 1500
	inet 192.168.19.1 netmask 0xffffff00 broadcast 192.168.19.255
en0: flags=8863<UP> mtu 1500
	inet 192.168.1.20 netmask 0xffffff00 broadcast 192.168.1.255
bridge100: flags=8863<UP> mtu 1500
	inet 192.168.64.1 netmask 0xffffff00 broadcast 192.168.64.255
vmnet8: flags=8863<UP> mtu 1500
	inet 172.16.211.1 netmask 0xffffff00 broadcast 172.16.211.255
"""


def _settings(tmp_path, **env):
    merged = {
        "APPRENTICE_VAR": str(tmp_path / "var"),
        "APPRENTICE_SKILLS": str(tmp_path / "skills"),
        "APPRENTICE_LLM": "off",
        "XAI_API_KEY": "",
        "APPRENTICE_PORT": "8765",
    }
    merged.update(env)
    return load_settings(root=tmp_path, environ=merged)


def _app(tmp_path, **env):
    ifconfig = env.pop("ifconfig", None)
    settings = _settings(tmp_path, **env)
    link = GuestLink()
    store = Store(settings.database)
    app = create_app(settings, link=link, store=store, ifconfig=ifconfig or (lambda: ""))
    return app, settings, link


def _client(app, host="127.0.0.1", base_url="http://127.0.0.1:8765"):
    return TestClient(app, client=(host, 50000), base_url=base_url)


def _token(settings) -> str:
    return (settings.var / "guest_token").read_text(encoding="ascii").strip()


def _broken():
    raise OSError("ifconfig is not available")


def test_only_local_accepts_loopback_and_configured_nets_and_refuses_the_rest(tmp_path):
    app, settings, _link = _app(
        tmp_path,
        APPRENTICE_ALLOW_NETS="10.1.2.3/24, not a network, 10.9.0.5/16",
        ifconfig=_broken,
    )
    assert _client(app).get("/api/state").status_code == 200
    refused = _client(app, host="192.168.1.50").get(
        "/api/state",
        headers={"X-Apprentice-Token": _token(settings)},
    )
    assert refused.status_code == 403
    assert LOCAL_ONLY in refused.text
    assert _client(app, host="::1").get("/api/state").status_code == 403
    assert _client(app, host="not-an-ip").get("/api/state").status_code == 403
    assert _client(app, host="10.1.2.50").get("/api/state").status_code == 200
    assert _client(app, host="10.9.0.8").get("/api/state").status_code == 200
    assert _client(app, host="11.0.0.1").get("/api/state").status_code == 403


def test_ifconfig_failure_still_allows_configured_nets(tmp_path):
    app, _settings, _link = _app(
        tmp_path,
        APPRENTICE_ALLOW_NETS="10.4.0.2/24",
        ifconfig=_broken,
    )
    assert _client(app, host="10.4.0.9").get("/api/state").status_code == 200
    assert _client(app, host="192.168.1.50").get("/api/state").status_code == 403


def test_vm_networks_from_ifconfig_are_allowed(tmp_path):
    found = parse_ifconfig(IFCONFIG)
    assert [item.address for item in found] == ["192.168.19.1", "192.168.64.1", "172.16.211.1"]
    app, _settings, _link = _app(tmp_path, ifconfig=lambda: IFCONFIG)
    assert _client(app, host="172.16.211.20").get("/api/state").status_code == 200
    assert _client(app, host="192.168.64.50").get("/api/state").status_code == 200
    assert _client(app, host="192.168.1.50").get("/api/state").status_code == 403


def test_poll_token_and_empty_poll(tmp_path):
    app, settings, _link = _app(tmp_path)
    client = _client(app)
    missing = client.get("/guest/poll", params={"wait": 1})
    assert missing.status_code == 401
    assert missing.json()["detail"] == TOKEN_DETAIL
    query = client.get(
        "/guest/poll",
        params={"wait": 1, "token": _token(settings)},
        headers={"X-Apprentice-Token": _token(settings)},
    )
    assert query.status_code == 401
    held = client.get(
        "/guest/poll",
        params={"wait": 1},
        headers={"X-Apprentice-Token": _token(settings)},
    )
    assert held.status_code == 204
    assert held.content == b""


def test_blobs(tmp_path):
    app, settings, _link = _app(tmp_path)
    client = _client(app)
    header = {"X-Apprentice-Token": _token(settings)}
    saved = client.post("/guest/blob/shot.png", content=b"png-bytes", headers=header)
    assert saved.status_code == 200
    assert saved.json() == {"ok": True}
    assert client.get("/api/blobs/shot.png").content == b"png-bytes"
    replaced = client.post("/guest/blob/shot.png", content=b"newer", headers=header)
    assert replaced.json() == {"ok": True}
    assert client.get("/api/blobs/shot.png").content == b"newer"
    assert blob_path(settings.blobs, "..") is None
    bad = client.post("/guest/blob/" + ("x" * 81), content=b"x", headers=header)
    assert bad.status_code == 400
    assert bad.text == "bad blob name"
    assert client.get("/api/blobs/missing.png").status_code == 404
    assert client.get("/api/blobs/missing.png").text == "No such file."
    assert client.get("/api/blobs/has space").status_code == 404


def test_jobs_listing_uses_the_store_limit(tmp_path):
    app, _settings, _link = _app(tmp_path)
    store = app.state.store
    for number in range(3):
        store.add("book_invoice", {"n": number})
    client = _client(app)
    newest = client.get("/api/jobs", params={"limit": 1}).json()
    assert len(newest) == 1
    assert newest[0]["record"]["n"] == 2
    capped = client.get("/api/jobs", params={"limit": 5000}).json()
    assert len(capped) == 3


def test_pairing_window(tmp_path):
    app, settings, _link = _app(tmp_path)
    client = _client(app, base_url="http://192.168.64.1:8765")
    header = {"X-Apprentice-Token": _token(settings)}
    closed = client.get("/p")
    assert closed.status_code == 403
    assert closed.text == PAIRING_CLOSED
    refused = client.post("/guest/dev/pairing", json={})
    assert refused.status_code == 401
    assert client.get("/p").status_code == 403

    opened = client.post("/guest/dev/pairing", json={}, headers=header)
    assert opened.json() == {"minutes": 10}
    zero = client.post("/guest/dev/pairing", json={"minutes": 0}, headers=header)
    assert zero.json() == {"minutes": 1}
    high = client.post("/guest/dev/pairing", json={"minutes": 99}, headers=header)
    assert high.json() == {"minutes": 30}
    fraction = client.post("/guest/dev/pairing", json={"minutes": 2.5}, headers=header)
    assert fraction.json() == {"minutes": 2.5}

    script = client.get("/p")
    assert script.status_code == 200
    assert "Set-ExecutionPolicy" in script.text
    assert _token(settings) in script.text
    assert "http://192.168.64.1:8765/guest/bundle.zip" in script.text
    assert "http://192.168.64.1:8765/" not in script.text.replace(
        "http://192.168.64.1:8765/guest/bundle.zip", ""
    ).replace("http://192.168.64.1:8765 -Token", "TOKEN-SLOT")
    assert "-HostUrl http://192.168.64.1:8765 -Token" in script.text
    assert "start-worker.cmd" in script.text
    assert client.get("/p").text == PAIRING_CLOSED

    client.post("/guest/dev/pairing", json={"minutes": 10}, headers=header)
    app.state.pairing.deadline = 0
    assert client.get("/p").status_code == 403


def test_round_trip_through_the_fake_guest(tmp_path):
    app, settings, link = _app(tmp_path)
    port = free_port()
    server = serve_in_thread(app, port)
    guest = FakeGuest(f"http://127.0.0.1:{port}", _token(settings))
    try:
        link.seen("boot-1")
        box: dict = {}

        def ask():
            response = httpx.post(
                f"http://127.0.0.1:{port}/guest/dev/exec",
                headers={"X-Apprentice-Token": _token(settings)},
                json={"command": "Möbel", "timeout": 5},
                timeout=10,
                trust_env=False,
            )
            box["status"] = response.status_code
            box["body"] = response.json()

        thread = threading.Thread(target=ask)
        thread.start()
        command = None
        for _ in range(50):
            command = guest.poll(wait=1, boot="boot-1")
            if command is not None:
                break
        assert command is not None
        assert command["args"]["command"] == "Möbel"
        assert "Möbel" not in guest.last_body.decode("ascii")
        unknown = guest.result("deadbeefdead", ok=False, error="ignore me")
        assert unknown.status_code == 200
        assert unknown.json() == {"ok": True}
        posted = guest.result(command["id"], ok=True, result={"output": "ready"}, bom=True)
        assert posted.json() == {"ok": True}
        thread.join(timeout=5)
        assert box["status"] == 200
        assert box["body"] == {"output": "ready"}

        def fail():
            response = httpx.post(
                f"http://127.0.0.1:{port}/guest/dev/exec",
                headers={"X-Apprentice-Token": _token(settings)},
                json={"command": "look", "timeout": 5},
                timeout=10,
                trust_env=False,
            )
            box["fail"] = response.status_code
            box["fail_body"] = response.json()

        thread = threading.Thread(target=fail)
        thread.start()
        command = guest.poll(wait=1, boot="boot-1")
        assert command is not None
        guest.result(command["id"], ok=False, error="The window was missing.")
        thread.join(timeout=5)
        assert box["fail"] == 503
        assert box["fail_body"]["detail"] == "The window was missing."
    finally:
        guest.close()
        stop_server(server)


def test_two_execs_and_a_short_timeout(tmp_path):
    app, settings, link = _app(tmp_path)
    port = free_port()
    server = serve_in_thread(app, port)
    guest = FakeGuest(f"http://127.0.0.1:{port}", _token(settings))
    try:
        link.seen("boot-1")
        results: list[int] = []

        def ask(number):
            response = httpx.post(
                f"http://127.0.0.1:{port}/guest/dev/exec",
                headers={"X-Apprentice-Token": _token(settings)},
                json={"command": str(number), "timeout": 5},
                timeout=10,
                trust_env=False,
            )
            results.append(response.status_code)

        threads = [threading.Thread(target=ask, args=(n,)) for n in (1, 2)]
        for thread in threads:
            thread.start()
        finished = 0
        while finished < 2:
            command = guest.poll(wait=1, boot="boot-1")
            if command is None:
                continue
            assert guest.max_out == 1
            guest.result(command["id"], ok=True, result={"output": command["args"]["command"]})
            finished += 1
        for thread in threads:
            thread.join(timeout=5)
        assert results == [200, 200]
        assert guest.max_out == 1

        def too_soon():
            response = httpx.post(
                f"http://127.0.0.1:{port}/guest/dev/exec",
                headers={"X-Apprentice-Token": _token(settings)},
                json={"command": "late", "timeout": 0.2},
                timeout=5,
                trust_env=False,
            )
            results.append(response.status_code)
            results.append(response.json()["detail"])

        thread = threading.Thread(target=too_soon)
        thread.start()
        thread.join(timeout=5)
        assert results[-2] == 503
        assert "did not answer 'exec' within 0.2 s" in results[-1]
        assert guest.poll(wait=1, boot="boot-1") is None
    finally:
        guest.close()
        stop_server(server)


def test_guest_pair_and_status(tmp_path, monkeypatch, capsys):
    port = free_port()
    monkeypatch.setenv("APPRENTICE_VAR", str(tmp_path / "var"))
    monkeypatch.setenv("APPRENTICE_SKILLS", str(tmp_path / "skills"))
    monkeypatch.setenv("APPRENTICE_PORT", str(port))
    monkeypatch.setenv("APPRENTICE_LLM", "off")
    monkeypatch.setenv("XAI_API_KEY", "")
    monkeypatch.setenv("APPRENTICE_ALLOW_NETS", "10.8.0.4/24")
    settings = load_settings()
    app = create_app(settings, ifconfig=lambda: IFCONFIG)
    server = serve_in_thread(app, port)
    try:
        assert guest_status() == 0
        assert "Worker: not connected." in capsys.readouterr().out
        app.state.link.seen("boot-1")
        assert guest_status() == 0
        status_out = capsys.readouterr().out
        assert "Worker: connected." in status_out
        assert "10.8.0.4" in status_out
        assert guest_pair() == 0
        printed = capsys.readouterr().out
        assert pairing_text(
            10,
            ["10.8.0.4", "172.16.211.1", "192.168.64.1", "192.168.19.1"],
            port,
        ) in printed
        assert "If one line cannot connect, try the next line." in printed
        assert "The worker later starts from start-worker.cmd." in printed
        assert _token(settings) not in printed
    finally:
        stop_server(server)


def test_guest_commands_report_a_down_service_and_an_http_error(tmp_path, monkeypatch, capsys):
    port = free_port()
    monkeypatch.setenv("APPRENTICE_VAR", str(tmp_path / "var"))
    monkeypatch.setenv("APPRENTICE_SKILLS", str(tmp_path / "skills"))
    monkeypatch.setenv("APPRENTICE_PORT", str(port))
    monkeypatch.setenv("APPRENTICE_LLM", "off")
    monkeypatch.setenv("XAI_API_KEY", "")
    assert guest_status() == 1
    assert f"The service is not running on port {port}" in capsys.readouterr().err

    settings = load_settings()
    app = create_app(settings, ifconfig=lambda: "")
    server = serve_in_thread(app, port)
    try:
        (settings.var / "guest_token").write_text("ab" * 20, encoding="ascii")
        assert guest_pair() == 1
        err = capsys.readouterr().err
        assert err.startswith("401:")
        assert "Missing or wrong guest token." in err
    finally:
        stop_server(server)


def test_pairing_lines_put_the_newest_network_first():
    text = pairing_text(10, ["10.8.0.4", "192.168.64.1"], 8765)
    assert text.index("10.8.0.4") < text.index("192.168.64.1")
    assert "Pairing is open for 10 minutes, for one use." in text
    loaded = json.loads('{"minutes": 10}')
    assert loaded["minutes"] == 10
