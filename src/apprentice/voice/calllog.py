"""The voice gateway's own call log: one sqlite file (var/voice.sqlite), apart from the jobs.

A call is one room: when it started and ended, which route, which cases, and why it closed.
A decision is what a person decided in a call and what the record did after it was relayed.
Join links, tokens and keys are never stored: there is no column for them.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from apprentice.store import utc_now

ROUTES = ("expert", "submitter")
EVENTS = ("start", "end")
SESSION_LIMIT = 200
TEXT_LIMIT = 200

NOT_AN_OBJECT = "A call event must be a JSON object."
BAD_EVENT = "The event must be start or end."
BAD_SESSION = "The session must be the room's session id, at most 200 characters."
BAD_ROUTE = "The route must be expert or submitter."
BAD_CASES = "The cases must be a list of case ids."
BAD_REASON = "The reason must be a short text."

_CALL_COLUMNS = ("session", "route", "cases", "started", "ended", "reason")
_DECISION_COLUMNS = (
    "id", "case_id", "call_id", "kind", "option", "value", "always", "heard", "outcome", "at",
)


def _clamp(limit: int | None) -> int:
    if limit is None:
        return 100
    return max(1, min(int(limit), 1000))


class CallLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        # seq keeps the order calls were first seen in; an end must not move a call up.
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS calls (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                session TEXT UNIQUE NOT NULL,
                route TEXT NOT NULL DEFAULT '',
                cases TEXT NOT NULL DEFAULT '[]',
                started TEXT NOT NULL DEFAULT '',
                ended TEXT NOT NULL DEFAULT '',
                reason TEXT NOT NULL DEFAULT ''
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id TEXT NOT NULL,
                call_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                option TEXT,
                value TEXT,
                always INTEGER NOT NULL DEFAULT 0,
                heard TEXT NOT NULL DEFAULT '',
                outcome TEXT NOT NULL DEFAULT '',
                at TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def call_event(self, event: object) -> dict:
        """Log a call's start or end, as the agent reports it with POST /voice/calls.

        A second start keeps the first; an end for a call whose start was lost still logs the
        end; a second end keeps the first. Raises ValueError with one sentence to read aloud.
        """
        kind, session, route, cases, reason = _checked(event)
        with self._lock:
            row = self._call(session)
            if kind == "start":
                if row is None:
                    self._conn.execute(
                        "INSERT INTO calls (session, route, cases, started) VALUES (?, ?, ?, ?)",
                        (session, route, json.dumps(cases), utc_now()),
                    )
            elif row is None:
                self._conn.execute(
                    "INSERT INTO calls (session, route, cases, ended, reason) VALUES (?, ?, ?, ?, ?)",
                    (session, route or "", json.dumps(cases), utc_now(), reason),
                )
            elif not row["ended"]:
                self._conn.execute(
                    "UPDATE calls SET ended = ?, reason = ? WHERE session = ?",
                    (utc_now(), reason, session),
                )
            self._conn.commit()
            return _call_dict(self._call(session))

    def decision(self, *, case_id: str, call_id: str, kind: str, option: str | None,
                 value: str | None, always: bool, heard: str, outcome: str) -> dict:
        """Log one relayed decision and the record's outcome after it."""
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO decisions (case_id, call_id, kind, option, value, always, heard,
                                       outcome, at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (case_id, call_id, kind, option, value, 1 if always else 0,
                 (heard or "")[:TEXT_LIMIT], outcome, utc_now()),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM decisions WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return _decision_dict(row)

    def calls(self, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM calls ORDER BY seq DESC LIMIT ?", (_clamp(limit),)
            ).fetchall()
        return [_call_dict(r) for r in rows]

    def decisions(self, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM decisions ORDER BY id DESC LIMIT ?", (_clamp(limit),)
            ).fetchall()
        return [_decision_dict(r) for r in rows]

    def _call(self, session: str) -> sqlite3.Row | None:
        return self._conn.execute("SELECT * FROM calls WHERE session = ?", (session,)).fetchone()


def _checked(event: object) -> tuple[str, str, str | None, list[str], str]:
    if not isinstance(event, dict):
        raise ValueError(NOT_AN_OBJECT)
    kind = event.get("event")
    if kind not in EVENTS:
        raise ValueError(BAD_EVENT)
    session = event.get("session")
    if not isinstance(session, str) or not session.strip() or len(session) > SESSION_LIMIT:
        raise ValueError(BAD_SESSION)
    # A start must say which route; an end may leave it out, since the start already did.
    if "route" in event or kind == "start":
        route = event.get("route")
        if route not in ROUTES:
            raise ValueError(BAD_ROUTE)
    else:
        route = None
    cases = event.get("cases", [])
    if not isinstance(cases, list) or not all(isinstance(c, str) for c in cases):
        raise ValueError(BAD_CASES)
    reason = event.get("reason", "")
    if not isinstance(reason, str):
        raise ValueError(BAD_REASON)
    return kind, session, route, cases, reason[:TEXT_LIMIT]


def _call_dict(row: sqlite3.Row) -> dict:
    out = {name: row[name] for name in _CALL_COLUMNS}
    out["cases"] = json.loads(out["cases"] or "[]")
    return out


def _decision_dict(row: sqlite3.Row) -> dict:
    out = {name: row[name] for name in _DECISION_COLUMNS}
    out["always"] = bool(out["always"])
    return out
