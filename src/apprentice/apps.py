"""The applications the lab can open, by the short name `--app` takes.

`exe` is relative to the guest folder, so it is what the worker bundle ships. `start` is the
argument list for an ordinary start, `reset` the one that also empties the application's data.
A taught skill names its application by process in skill.json; `for_process` finds the row
again, so trying or researching a skill needs no name.
"""

from __future__ import annotations

from typing import Any

APPS: dict[str, dict[str, Any]] = {
    "fibu": {
        "exe": "dist\\FibuEingang.exe",
        "process": "FibuEingang",
        "start": [],
        "reset": ["/reset"],
    },
    "acme": {
        "exe": "dist\\AcmeBM2003.exe",
        "process": "AcmeBM2003",
        "start": ["/nologin"],
        "reset": ["/nologin", "/reset"],
    },
}
DEFAULT = "fibu"


class UnknownApp(ValueError):
    """The message is a sentence for the person who typed the name."""


def get(name: object) -> dict[str, Any]:
    """The row for a name; no name means the default application."""
    if name in (None, ""):
        name = DEFAULT
    if not isinstance(name, str) or name not in APPS:
        raise UnknownApp(f"There is no application called '{name}'. Known: {', '.join(APPS)}.")
    return APPS[name]


def name_for(process: object) -> str | None:
    """The short name of the application a skill was taught on, if it is in the table."""
    wanted = str(process or "").strip().casefold()
    for name, row in APPS.items():
        if row["process"].casefold() == wanted:
            return name
    return None


def launch(app: dict[str, Any], reset: bool) -> dict[str, Any]:
    """The worker's launch_app arguments for {exe, process}. An application outside the table
    starts without arguments from its exe under dist, and a reset only restarts it."""
    process = str(app.get("process") or "")
    row = APPS.get(name_for(process) or "")
    if row is None:
        # A skill stores the full path the recorder saw; the worker takes it under its own folder.
        file = str(app.get("exe") or process + ".exe").replace("/", "\\").rsplit("\\", 1)[-1]
        return {"exe": "dist\\" + file, "process": process, "reset": bool(reset), "args": []}
    return {
        "exe": row["exe"],
        "process": row["process"],
        "reset": bool(reset),
        "args": list(row["reset"] if reset else row["start"]),
    }
