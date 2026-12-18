"""The voice gateway's own call log (var/voice.sqlite): calls and the decisions relayed in them."""

from __future__ import annotations

import pytest

from apprentice.voice.calllog import (
    BAD_CASES, BAD_EVENT, BAD_REASON, BAD_ROUTE, BAD_SESSION, NOT_AN_OBJECT, CallLog,
)


@pytest.fixture
def log(tmp_path):
    calls = CallLog(tmp_path / "voice.sqlite")
    yield calls
    calls.close()


def start(session="room-1", route="expert", cases=("job-1", "job-2"), **extra) -> dict:
    return {"event": "start", "session": session, "route": route, "cases": list(cases), **extra}


def end(session="room-1", reason="cases done", **extra) -> dict:
    return {"event": "end", "session": session, "reason": reason, **extra}


# --- validation ------------------------------------------------------------------------------

@pytest.mark.parametrize("event, say", [
    ("start", NOT_AN_OBJECT),
    (["start"], NOT_AN_OBJECT),
    (None, NOT_AN_OBJECT),
    ({"session": "room-1", "route": "expert"}, BAD_EVENT),
    ({"event": "pause", "session": "room-1", "route": "expert"}, BAD_EVENT),
    ({"event": "START", "session": "room-1", "route": "expert"}, BAD_EVENT),
    ({"event": "start", "route": "expert"}, BAD_SESSION),
    ({"event": "start", "session": "", "route": "expert"}, BAD_SESSION),
    ({"event": "start", "session": "   ", "route": "expert"}, BAD_SESSION),
    ({"event": "start", "session": 17, "route": "expert"}, BAD_SESSION),
    ({"event": "start", "session": "r" * 201, "route": "expert"}, BAD_SESSION),
    ({"event": "start", "session": "room-1"}, BAD_ROUTE),
    ({"event": "start", "session": "room-1", "route": "caller"}, BAD_ROUTE),
    ({"event": "start", "session": "room-1", "route": None}, BAD_ROUTE),
    ({"event": "end", "session": "room-1", "route": "caller"}, BAD_ROUTE),
    ({"event": "start", "session": "room-1", "route": "expert", "cases": "job-1"}, BAD_CASES),
    ({"event": "start", "session": "room-1", "route": "expert", "cases": ["job-1", 2]}, BAD_CASES),
    ({"event": "start", "session": "room-1", "route": "expert", "cases": None}, BAD_CASES),
    ({"event": "end", "session": "room-1", "reason": 3}, BAD_REASON),
    ({"event": "end", "session": "room-1", "reason": None}, BAD_REASON),
])
def test_each_bad_event_is_refused_with_one_sentence(log, event, say):
    with pytest.raises(ValueError) as refused:
        log.call_event(event)
    assert str(refused.value) == say
    assert say.endswith(".") and say.count(". ") == 0
    assert log.calls() == []


def test_the_sentences_are_plain_and_different():
    sentences = [NOT_AN_OBJECT, BAD_EVENT, BAD_SESSION, BAD_ROUTE, BAD_CASES, BAD_REASON]
    assert len(set(sentences)) == len(sentences)


def test_a_session_of_200_characters_is_accepted(log):
    call = log.call_event(start(session="r" * 200))
    assert call["session"] == "r" * 200


# --- lifecycle -------------------------------------------------------------------------------

def test_start_then_end(log):
    started = log.call_event(start())
    assert started["session"] == "room-1" and started["route"] == "expert"
    assert started["cases"] == ["job-1", "job-2"]
    assert started["started"] and started["ended"] == "" and started["reason"] == ""
    ended = log.call_event(end())
    assert ended["started"] == started["started"]
    assert ended["ended"] and ended["ended"] >= ended["started"]
    assert ended["reason"] == "cases done"
    assert ended["route"] == "expert" and ended["cases"] == ["job-1", "job-2"]
    assert log.calls() == [ended]


def test_a_second_start_keeps_the_first(log):
    first = log.call_event(start())
    again = log.call_event(start(route="submitter", cases=["job-9"]))
    assert again == first
    assert len(log.calls()) == 1


def test_end_without_start_still_logs_the_end(log):
    call = log.call_event(end(session="lost", route="submitter", cases=["job-3"]))
    assert call["started"] == "" and call["ended"]
    assert call["route"] == "submitter" and call["cases"] == ["job-3"]
    assert call["reason"] == "cases done"
    assert log.calls() == [call]


def test_end_without_start_and_without_route(log):
    call = log.call_event({"event": "end", "session": "lost"})
    assert call["route"] == "" and call["cases"] == [] and call["reason"] == ""
    assert call["ended"]


def test_a_second_end_keeps_the_first(log):
    log.call_event(start())
    first = log.call_event(end(reason="cases done"))
    again = log.call_event(end(reason="person left"))
    assert again == first
    assert again["reason"] == "cases done"


def test_end_keeps_the_start_route_and_cases(log):
    log.call_event(start(cases=["job-1"]))
    ended = log.call_event(end(route="submitter", cases=["job-7"]))
    assert ended["route"] == "expert" and ended["cases"] == ["job-1"]


def test_missing_cases_and_reason_default(log):
    call = log.call_event({"event": "start", "session": "room-2", "route": "submitter"})
    assert call["cases"] == [] and call["reason"] == ""


def test_reason_is_cut_to_200(log):
    log.call_event(start())
    call = log.call_event(end(reason="x" * 500))
    assert call["reason"] == "x" * 200


def test_cases_round_trip_as_a_list(log, tmp_path):
    cases = ["a1b2c3d4e5", "ünïcode-id", ""]
    log.call_event(start(cases=cases))
    assert log.calls()[0]["cases"] == cases


# --- decisions -------------------------------------------------------------------------------

def test_a_decision_is_stored(log):
    row = log.decision(case_id="job-1", call_id="room-1", kind="question", option="Ja",
                       value=None, always=False, heard="yes, book it", outcome="ok")
    assert row["case_id"] == "job-1" and row["call_id"] == "room-1" and row["kind"] == "question"
    assert row["option"] == "Ja" and row["value"] is None
    assert row["always"] is False and row["heard"] == "yes, book it" and row["outcome"] == "ok"
    assert row["at"] and isinstance(row["id"], int)
    assert log.decisions() == [row]


def test_a_value_decision_and_always(log):
    row = log.decision(case_id="job-2", call_id="room-1", kind="refused_fixable", option=None,
                       value="AT483200000012345864", always=True, heard="", outcome="running")
    assert row["option"] is None and row["value"] == "AT483200000012345864"
    assert row["always"] is True


def test_heard_is_cut_to_200(log):
    row = log.decision(case_id="job-1", call_id="room-1", kind="missing", option=None,
                       value="x", always=False, heard="h" * 300, outcome="ok")
    assert row["heard"] == "h" * 200


# --- listing ---------------------------------------------------------------------------------

def test_newest_first_and_limit(log):
    for n in range(5):
        log.call_event(start(session=f"room-{n}"))
        log.decision(case_id=f"job-{n}", call_id=f"room-{n}", kind="missing", option=None,
                     value="v", always=False, heard="", outcome="ok")
    assert [c["session"] for c in log.calls()] == [f"room-{n}" for n in (4, 3, 2, 1, 0)]
    assert [d["case_id"] for d in log.decisions()] == [f"job-{n}" for n in (4, 3, 2, 1, 0)]
    assert [c["session"] for c in log.calls(limit=2)] == ["room-4", "room-3"]
    assert [d["case_id"] for d in log.decisions(limit=2)] == ["job-4", "job-3"]


def test_an_ended_call_does_not_move_in_the_list(log):
    log.call_event(start(session="old"))
    log.call_event(start(session="new"))
    log.call_event(end(session="old"))
    assert [c["session"] for c in log.calls()] == ["new", "old"]


@pytest.mark.parametrize("limit, count", [(0, 1), (-5, 1), (1, 1), (3, 3), (5000, 4)])
def test_limit_is_clamped(log, limit, count):
    for n in range(4):
        log.call_event(start(session=f"room-{n}"))
        log.decision(case_id=f"job-{n}", call_id="c", kind="missing", option=None, value="v",
                     always=False, heard="", outcome="ok")
    assert len(log.calls(limit=limit)) == count
    assert len(log.decisions(limit=limit)) == count


def test_more_than_1000_is_capped(log):
    for n in range(1002):
        log.decision(case_id=f"job-{n}", call_id="c", kind="missing", option=None, value="v",
                     always=False, heard="", outcome="ok")
    assert len(log.decisions(limit=5000)) == 1000


# --- the file --------------------------------------------------------------------------------

def test_reopening_the_file_keeps_the_rows(tmp_path):
    path = tmp_path / "voice.sqlite"
    first = CallLog(path)
    call = first.call_event(start())
    row = first.decision(case_id="job-1", call_id="room-1", kind="question", option="Nein",
                         value=None, always=False, heard="no", outcome="ok")
    first.close()
    second = CallLog(path)
    try:
        assert second.calls() == [call]
        assert second.decisions() == [row]
        ended = second.call_event(end())
        assert ended["started"] == call["started"]
    finally:
        second.close()


def test_the_parent_folder_is_created(tmp_path):
    path = tmp_path / "var" / "deeper" / "voice.sqlite"
    log = CallLog(path)
    try:
        log.call_event(start())
    finally:
        log.close()
    assert path.is_file()


def test_no_column_for_links_tokens_or_keys(log):
    log.call_event(start())
    log.decision(case_id="job-1", call_id="room-1", kind="missing", option=None, value="v",
                 always=False, heard="", outcome="ok")
    columns = set(log.calls()[0]) | set(log.decisions()[0])
    assert not any(word in name for name in columns for word in ("link", "token", "key", "url"))
