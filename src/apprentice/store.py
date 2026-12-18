"""Job database. One sqlite file, one lock, newest jobs first when listed."""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

RESTART_MESSAGE = (
    "Service restarted while this record was being entered; "
    "check the app before retrying."
)

# answers, problems and log are lists; the other JSON columns are objects.
_LISTS = frozenset({"answers", "problems", "log"})
_OBJECTS = frozenset({"record", "screen_values", "data"})
_JSON = _LISTS | _OBJECTS
_COLUMNS = frozenset({
    "skill", "batch", "status", "record", "screen_values", "answers", "problems",
    "message", "reference", "data", "log", "screenshot", "stage", "attempts",
    "created", "started", "finished",
})


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def clamp_limit(limit: int | None) -> int:
    """Listing default is 300. A caller cannot ask for more than 1000."""
    if limit is None:
        return 300
    return max(1, min(int(limit), 1000))


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                id TEXT UNIQUE NOT NULL,
                skill TEXT NOT NULL,
                batch TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL,
                record TEXT,
                screen_values TEXT,
                answers TEXT,
                problems TEXT,
                message TEXT NOT NULL DEFAULT '',
                reference TEXT NOT NULL DEFAULT '',
                data TEXT,
                log TEXT,
                screenshot TEXT NOT NULL DEFAULT '',
                stage TEXT NOT NULL DEFAULT '',
                attempts INTEGER NOT NULL DEFAULT 0,
                created TEXT NOT NULL,
                started TEXT NOT NULL DEFAULT '',
                finished TEXT NOT NULL DEFAULT ''
            )
            """
        )
        self._conn.commit()
        self._recover()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _recover(self) -> None:
        # A restart must not leave a job looking as if it were still on the screen.
        # finished stays empty: nobody saw the run end.
        self._conn.execute(
            """
            UPDATE jobs
               SET status = 'error', stage = 'run', message = ?
             WHERE status = 'running'
            """,
            (RESTART_MESSAGE,),
        )
        self._conn.commit()

    def add(self, skill: str, record: dict, batch: str = "") -> dict:
        job_id = secrets.token_hex(5)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO jobs (
                    id, skill, batch, status, record, screen_values, answers,
                    problems, message, reference, data, log, screenshot, stage,
                    attempts, created, started, finished
                ) VALUES (?, ?, ?, 'queued', ?, '{}', '[]', '[]', '', '', '{}',
                          '[]', '', '', 0, ?, '', '')
                """,
                (job_id, skill, batch, json.dumps(record), utc_now()),
            )
            self._conn.commit()
            return self._get(job_id)

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            return self._get(job_id)

    def update(self, job_id: str, **fields: object) -> dict:
        unknown = set(fields) - _COLUMNS
        if unknown:
            name = sorted(unknown)[0]
            raise ValueError(f"Unknown column '{name}'.")
        if not fields:
            got = self.get(job_id)
            if got is None:
                raise KeyError(job_id)
            return got
        assignments = []
        values: list[object] = []
        for key, value in fields.items():
            assignments.append(f"{key} = ?")
            if key in _JSON:
                values.append(value if isinstance(value, str) else json.dumps(value))
            else:
                values.append(value)
        values.append(job_id)
        with self._lock:
            cur = self._conn.execute(
                f"UPDATE jobs SET {', '.join(assignments)} WHERE id = ?",
                values,
            )
            self._conn.commit()
            if cur.rowcount == 0:
                raise KeyError(job_id)
            return self._get(job_id)

    def next_queued(self) -> dict | None:
        """Oldest queued job. Counting this pickup raises attempts by one.

        A later retry does not put attempts back to zero; only this pickup changes it.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM jobs WHERE status = 'queued' ORDER BY seq ASC LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            self._conn.execute(
                """
                UPDATE jobs
                   SET attempts = attempts + 1, started = ?
                 WHERE id = ?
                """,
                (utc_now(), row["id"]),
            )
            self._conn.commit()
            return self._get(row["id"])

    def list(
        self,
        status: str | None = None,
        batch: str | None = None,
        skill: str | None = None,
        limit: int | None = None,
    ) -> list[dict]:
        clauses: list[str] = []
        values: list[object] = []
        if status is not None:
            clauses.append("status = ?")
            values.append(status)
        if batch is not None:
            clauses.append("batch = ?")
            values.append(batch)
        if skill is not None:
            clauses.append("skill = ?")
            values.append(skill)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        values.append(clamp_limit(limit))
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM jobs {where} ORDER BY seq DESC LIMIT ?",
                values,
            ).fetchall()
            return [_row_to_job(row) for row in rows]

    def counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(*) AS n FROM jobs GROUP BY status"
            ).fetchall()
        return {row["status"]: row["n"] for row in rows}

    def clear(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM jobs")
            self._conn.commit()

    def _get(self, job_id: str) -> dict | None:
        row = self._conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        return _row_to_job(row)


def _empty(column: str):
    return [] if column in _LISTS else {}


def _row_to_job(row: sqlite3.Row) -> dict:
    job = dict(row)
    for column in _JSON:
        raw = job.get(column)
        if raw is None or raw == "":
            job[column] = _empty(column)
            continue
        job[column] = json.loads(raw)
    return job
