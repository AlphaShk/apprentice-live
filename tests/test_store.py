"""Job store: recovery, attempts, listing, empty JSON."""

import json

import pytest

from apprentice.store import RESTART_MESSAGE, Store, clamp_limit


def _store(tmp_path) -> Store:
    return Store(tmp_path / "var" / "apprentice.sqlite")


def test_empty_json_and_unknown_column(tmp_path):
    store = _store(tmp_path)
    job = store.add("book_invoice", {"supplier_no": "4711"})
    assert job["attempts"] == 0
    assert job["status"] == "queued"
    assert job["record"] == {"supplier_no": "4711"}
    assert job["answers"] == []
    assert job["problems"] == []
    assert job["log"] == []
    assert job["screen_values"] == {}
    assert job["data"] == {}
    assert job["finished"] == ""

    store._conn.execute("UPDATE jobs SET record = '', log = NULL WHERE id = ?", (job["id"],))
    store._conn.commit()
    again = store.get(job["id"])
    assert again["record"] == {}
    assert again["log"] == []

    with pytest.raises(ValueError, match="Unknown column"):
        store.update(job["id"], not_a_column=1)


def test_pickup_counts_attempts_and_a_retry_does_not_reset_them(tmp_path):
    store = _store(tmp_path)
    first = store.add("book_invoice", {"n": 1})
    second = store.add("book_invoice", {"n": 2})
    picked = store.next_queued()
    assert picked["id"] == first["id"]
    assert picked["attempts"] == 1
    store.update(picked["id"], status="needs_review", stage="intake")
    stored = store.get(picked["id"])
    assert stored["attempts"] == 1
    store.update(picked["id"], status="queued")
    assert store.get(picked["id"])["attempts"] == 1
    again = store.next_queued()
    assert again["id"] == first["id"]
    assert again["attempts"] == 2
    assert store.get(second["id"])["attempts"] == 0


def test_running_job_becomes_an_error_and_finished_stays_empty(tmp_path):
    path = tmp_path / "var" / "apprentice.sqlite"
    store = Store(path)
    job = store.add("book_invoice", {"n": 1})
    store.update(job["id"], status="running", stage="app", attempts=2, finished="")
    store.close()

    revived = Store(path)
    got = revived.get(job["id"])
    assert got["status"] == "error"
    assert got["stage"] == "run"
    assert got["message"] == RESTART_MESSAGE
    assert got["finished"] == ""
    assert got["attempts"] == 2
    revived.close()


def test_listing_is_newest_first_and_capped(tmp_path):
    store = _store(tmp_path)
    for number in range(1001):
        store.add("book_invoice", {"n": number}, batch="batch" if number % 2 == 0 else "")
    listed = store.list()
    assert len(listed) == 300
    assert listed[0]["record"]["n"] == 1000
    assert listed[1]["record"]["n"] == 999
    assert len(store.list(limit=5000)) == 1000
    assert clamp_limit(None) == 300
    assert clamp_limit(5000) == 1000
    evens = store.list(batch="batch", limit=10)
    assert len(evens) == 10
    assert all(job["record"]["n"] % 2 == 0 for job in evens)
    assert store.list(skill="missing") == []
    raw = json.dumps(store.counts())
    assert "queued" in raw
