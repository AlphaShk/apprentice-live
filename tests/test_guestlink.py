"""The one link to the worker: one command out, timeouts, boot id, results."""

import asyncio
import time

import pytest

from apprentice.guestlink import GuestError, GuestLink, command_timeout


def _run(coro):
    return asyncio.run(coro)


def test_timeouts_per_command():
    assert command_timeout("ping") == 10
    assert command_timeout("put_file") == 20
    assert command_timeout("launch_app") == 30
    assert command_timeout("record_start") == 30
    assert command_timeout("inspect") == 30
    assert command_timeout("screenshot") == 30
    assert command_timeout("record_stop") == 40
    assert command_timeout("record_stop", {"cancelled": True}) == 30
    assert command_timeout("run_script") == 120
    assert command_timeout("update") == 120
    assert command_timeout("exec") == 120
    assert command_timeout("exec", {"timeout": 15}) == 15
    assert command_timeout("other") == 60


def test_not_connected_before_the_first_poll_and_after_silence():
    link = GuestLink()

    async def check():
        assert link.connected is False
        with pytest.raises(GuestError, match="start-worker.cmd"):
            await link.call("ping")
        await link.poll(0, "")
        assert link.connected is True
        link._last_seen = time.monotonic() - 36
        assert link.connected is False
        link._inflight = "still-working"
        assert link.connected is True

    _run(check())


def test_boot_id_change_clears_worker_info():
    link = GuestLink()
    scripts = {"book_invoice": "script"}
    link.info = {"user": "someone"}
    link.on_boot = scripts.clear

    async def check():
        await link.poll(0, "")
        assert link.info == {"user": "someone"}
        assert scripts == {"book_invoice": "script"}
        await link.poll(0, "boot-1")
        assert link.info is None
        assert scripts == {}
        link.info = {"user": "someone"}
        scripts["book_invoice"] = "script"
        await link.poll(0, "boot-1")
        assert link.info == {"user": "someone"}
        assert "book_invoice" in scripts
        await link.poll(0, "boot-2")
        assert link.info is None
        assert scripts == {}

    _run(check())


def test_results_defaults_and_unknown_id_is_ignored():
    link = GuestLink()

    async def check():
        link.seen("boot-1")
        empty = asyncio.create_task(link.call("ping", timeout=2))
        missing = asyncio.create_task(link.call("inspect", timeout=2))
        await asyncio.sleep(0.05)
        first = await link.poll(0.2, "boot-1")
        await link.resolve({"id": "not-a-real-id", "ok": False, "error": "nope"})
        await link.resolve({"id": first["id"], "ok": True})
        assert await empty == {}
        second = await link.poll(0.2, "boot-1")
        await link.resolve({"id": second["id"], "ok": False})
        with pytest.raises(GuestError, match="guest command failed"):
            await missing

    _run(check())


def test_short_timeout_is_not_handed_out_later():
    link = GuestLink()

    async def check():
        link.seen("boot-1")
        with pytest.raises(GuestError, match="did not answer 'ping' within 0.2 s"):
            await link.call("ping", timeout=0.2)
        assert await link.poll(0.05, "boot-1") is None

    _run(check())


def test_two_calls_never_have_two_commands_out():
    link = GuestLink()

    async def check():
        link.seen("boot-1")

        async def one(name):
            return await link.call("ping", {"name": name}, timeout=2)

        async def worker():
            done = 0
            while done < 2:
                command = await link.poll(0.2, "boot-1")
                if command is None:
                    continue
                assert link.in_flight == 1
                await asyncio.sleep(0.05)
                assert link.in_flight == 1
                await link.resolve({"id": command["id"], "ok": True, "result": {"name": command["args"]["name"]}})
                done += 1

        first, second, _worker = await asyncio.gather(one("a"), one("b"), worker())
        assert {first["name"], second["name"]} == {"a", "b"}
        assert link.in_flight == 0

    _run(check())


def test_seen_when_the_poll_arrives():
    link = GuestLink()

    async def watch():
        await asyncio.sleep(0.05)
        assert link.connected is True

    async def check():
        await asyncio.gather(link.poll(0.2, ""), watch())

    _run(check())
