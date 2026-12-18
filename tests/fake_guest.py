"""A worker that speaks HTTP, for tests. It never touches a real machine.

The same object can imitate FIBU-EINGANG: one command at a time, the supplier
table, the booking checks, and the approval question.
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

_DEFAULT_TRACE = Path(__file__).resolve().parent / "traces" / "real_tab.json"

import httpx
import uvicorn
from fastapi import FastAPI

# Suppliers fixed in the program. 4799 is blocked; any other number is unknown.
SUPPLIERS = {
    "4711": ("Holzbau Maier GmbH", False),
    "4712": ("Elektro Novak KG", False),
    "4720": ("Papier & Druck Wien", False),
    "4733": ("Alpen Logistik AG", False),
    "4750": ("Bäckerei Schuster", False),
    "4799": ("Müller Reinigung e.U.", True),
    "5001": ("Donau IT Services GmbH", False),
    "5002": ("Steirische Obst eGen", False),
}
COST_CENTRES = {"1000", "2000", "3100", "4200"}
W101 = "W101: Betrag über Freigabegrenze (10.000,00).\r\nTrotzdem buchen?"


class FakeGuest:
    """Polls the host and posts results, and counts how many commands are out at once."""

    def __init__(self, base: str, token: str):
        self.base = base.rstrip("/")
        self.headers = {"X-Apprentice-Token": token}
        self.client = httpx.Client(timeout=30, trust_env=False)
        self._open: set[str] = set()
        self.max_out = 0
        self.last_body = b""
        self.scripts: dict[str, str] = {}
        self.booked: set[tuple[str, str]] = set()
        self.counter = 0
        self.fail_script: str | None = None
        self.seen_types: list[str] = []
        self.boot_id = "boot-1"
        self._boot_serial = 1
        self.recording = False
        self.trace_bytes: bytes | None = None
        self.update_returns = True
        self.script_delay = 0.0
        self.launches: list[dict] = []
        self.narrate = False
        self._halt = threading.Event()
        self._thread: threading.Thread | None = None

    def close(self) -> None:
        self.client.close()

    def poll(self, wait: float = 1, boot: str = "boot") -> dict | None:
        response = self.client.get(
            f"{self.base}/guest/poll",
            params={"wait": wait, "boot": boot},
            headers=self.headers,
        )
        response.raise_for_status()
        if response.status_code == 204 or not response.content:
            return None
        self.last_body = response.content
        # The host promised ASCII, even when an argument is not.
        response.content.decode("ascii")
        command = response.json()
        self._open.add(command["id"])
        self.max_out = max(self.max_out, len(self._open))
        if len(self._open) > 1:
            raise RuntimeError("More than one command was in flight.")
        return command

    def result(
        self,
        command_id: str,
        ok: bool = True,
        result: dict | None = None,
        error: str | None = None,
        bom: bool = False,
    ) -> httpx.Response:
        body: dict = {"id": command_id, "ok": ok}
        if result is not None:
            body["result"] = result
        if error is not None:
            body["error"] = error
        raw = json.dumps(body).encode("utf-8")
        if bom:
            raw = b"\xef\xbb\xbf" + raw
        response = self.client.post(
            f"{self.base}/guest/result",
            content=raw,
            headers={**self.headers, "Content-Type": "application/json"},
        )
        self._open.discard(command_id)
        return response

    def start(self, boot: str = "boot-1") -> None:
        """Poll in a thread and answer the commands the queue sends."""
        self.boot_id = boot
        self._halt.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._halt.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=5)
            self._thread = None

    def reset_app(self) -> None:
        self.booked.clear()
        self.counter = 0

    def _new_boot(self) -> None:
        self._boot_serial += 1
        self.boot_id = f"boot-{self._boot_serial}"

    def _upload(self, name: str, data: bytes) -> None:
        response = self.client.post(
            f"{self.base}/guest/blob/{name}",
            content=data,
            headers={**self.headers, "Content-Type": "application/octet-stream"},
        )
        response.raise_for_status()

    def _loop(self) -> None:
        while not self._halt.is_set():
            try:
                command = self.poll(wait=1, boot=self.boot_id)
            except RuntimeError:
                raise
            except Exception:
                if self._halt.is_set():
                    return
                time.sleep(0.05)
                continue
            if command is None:
                continue
            try:
                ok, payload, error = self._dispatch(command)
            except Exception as exc:
                ok, payload, error = False, None, str(exc)
            if self.narrate:
                print(f"answered {command.get('type')}", flush=True)
            if ok:
                self.result(command["id"], ok=True, result=payload)
            else:
                self.result(command["id"], ok=False, error=error or "guest command failed")

    def _dispatch(self, command: dict) -> tuple[bool, dict | None, str | None]:
        kind = command.get("type")
        self.seen_types.append(str(kind))
        args = command.get("args") or {}
        if kind == "ping":
            return True, {}, None
        if kind == "put_file":
            self.scripts[str(args.get("path") or "")] = str(args.get("content") or "")
            return True, {"ok": True}, None
        if kind == "launch_app":
            self.launches.append(dict(args))
            if args.get("reset"):
                self.reset_app()
            return True, {"ok": True, "reset": bool(args.get("reset"))}, None
        if kind == "record_start":
            if self.recording:
                return False, None, "A recording is already running."
            self.recording = True
            return True, {"recording": True}, None
        if kind == "record_stop":
            self.recording = False
            name = f"trace-{command['id']}.json"
            data = self.trace_bytes if self.trace_bytes is not None else _DEFAULT_TRACE.read_bytes()
            self._upload(name, data)
            return True, {"blob": name}, None
        if kind == "update":
            if self.update_returns:
                timer = threading.Timer(0.2, self._new_boot)
                timer.daemon = True
                timer.start()
            return True, {"updated": True, "bytes": 0}, None
        if kind == "inspect":
            name = f"inspect-{command['id']}.json"
            self._upload(name, json.dumps(_screen_snapshot(), ensure_ascii=False).encode("utf-8"))
            return True, {"blob": name}, None
        if kind == "screenshot":
            name = f"shot-{command['id']}.png"
            self._upload(name, _tiny_png())
            return True, {"blob": name}, None
        if kind == "run_script":
            if self.fail_script:
                message = self.fail_script
                self.fail_script = None
                return False, None, message
            if self.script_delay:
                self._halt.wait(self.script_delay)
            return True, _book(args, self), None
        return False, None, f"The simulated worker has no command '{kind}'."


class _Server(uvicorn.Server):
    def install_signal_handlers(self) -> None:
        return None


def serve_in_thread(app: FastAPI, port: int) -> _Server:
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", access_log=False)
    server = _Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("The test server did not start.")
        time.sleep(0.01)
    server._thread = thread  # type: ignore[attr-defined]
    return server


def stop_server(server: _Server) -> None:
    server.should_exit = True
    thread = getattr(server, "_thread", None)
    if thread is not None:
        thread.join(timeout=5)


def free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def ps_like(text: str) -> str:
    """PowerShell -like pattern: drop CR, escape `[ ] * ?`, collapse digit runs."""
    text = text.replace("\r", "")
    out: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char.isdigit():
            while index < len(text) and text[index].isdigit():
                index += 1
            out.append("*")
            continue
        if char in "[]*?":
            out.append("`")
        out.append(char)
        index += 1
    return "".join(out)


def like(pattern: str, text: str) -> bool:
    """True when `text` matches a pattern from `ps_like` (PowerShell -like)."""
    text = text.replace("\r", "")
    pieces = ["^"]
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "`" and index + 1 < len(pattern):
            pieces.append(re.escape(pattern[index + 1]))
            index += 2
            continue
        if char == "*":
            pieces.append(".*")
        elif char == "?":
            pieces.append(".")
        else:
            pieces.append(re.escape(char))
        index += 1
    pieces.append("$")
    return re.match("".join(pieces), text) is not None


def _book(args: dict, guest: FakeGuest) -> dict:
    raw = args.get("record_json") or "{}"
    payload = json.loads(raw) if isinstance(raw, str) else raw
    values = payload.get("values") or {}
    answers = payload.get("answers") or []
    outcome = _outcome(values, answers, guest)
    blob = "review.png" if outcome.get("status") == "needs_review" else ""
    return {"json": json.dumps(outcome), "screenshot_blob": blob}


def _outcome(values: dict, answers: list, guest: FakeGuest) -> dict:
    supplier = str(values.get("supplier_no") or "").strip()
    invoice = str(values.get("invoice_no") or "").strip()
    beldat = str(values.get("invoice_date") or "").strip()
    net_text = str(values.get("net_amount") or "").strip()
    vat_text = str(values.get("vat_rate") or "").strip()
    terms = str(values.get("payment_terms") or "").strip()
    cost = str(values.get("cost_center") or "").strip()
    iban = str(values.get("iban") or "").strip()
    description = str(values.get("description") or "").strip()

    if supplier == "":
        return _rejected("Fehler E001: LiefNr fehlt.")
    known = SUPPLIERS.get(supplier)
    if known is None:
        return _rejected(f"Fehler E002: Lieferant {supplier} nicht im Stamm.")
    name, blocked = known
    if blocked:
        return _rejected(
            f"Fehler E015: Lieferant {supplier} gesperrt - keine Buchung möglich."
        )
    if invoice == "":
        return _rejected("Fehler E003: BelegNr fehlt.")
    if len(invoice) > 16:
        return _rejected("Fehler E004: BelegNr zu lang (max. 16 Zeichen).")
    parsed = _parse_date(beldat)
    if parsed is None:
        return _rejected("Fehler E005: BelDat ungültig (TT.MM.JJJJ).")
    if parsed > date.today():
        return _rejected("Fehler E006: BelDat liegt in der Zukunft.")
    net = _parse_amount(net_text)
    if net is None:
        return _rejected("Fehler E007: Netto ungültig (Format 1.234,56).")
    if net == 0:
        return _rejected("Fehler E008: Netto muss größer 0 sein.")
    rate = _rate(vat_text)
    if rate is None:
        return _rejected("Fehler E009: USt fehlt.")
    if terms == "":
        return _rejected("Fehler E010: ZlgBed fehlt.")
    if cost not in COST_CENTRES:
        return _rejected(f"Fehler E011: KSt {cost} unbekannt.")
    if not _iban_ok(iban):
        return _rejected("Fehler E012: IBAN ungültig (Prüfziffer).")
    if len(description) > 40:
        return _rejected("Fehler E014: Text zu lang (max. 40 Zeichen).")
    key = (supplier.casefold(), invoice.casefold())
    if key in guest.booked:
        return _rejected(
            f"Fehler E013: Beleg {invoice} für Lieferant {supplier} bereits gebucht."
        )

    given_name = str(values.get("supplier_name") or "").strip()
    if given_name and given_name != name:
        return {
            "status": "needs_review",
            "message": (
                f"The application shows {name} for the supplier; "
                f"the record says {given_name}."
            ),
            "data": {"field": "supplier_name"},
            "log": [],
        }

    gross = (net * (Decimal(1) + (rate / Decimal(100)))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if "gross_amount" in values and str(values.get("gross_amount") or "").strip():
        said = str(values.get("gross_amount")).strip()
        shown = _format_amount(gross)
        parsed_gross = _parse_amount(said)
        if parsed_gross is None or parsed_gross != gross:
            return {
                "status": "needs_review",
                "message": (
                    f"The application shows {shown} for Brutto; the record says {said}."
                ),
                "data": {"field": "gross_amount"},
                "log": [],
            }

    if net >= Decimal("10000") and not _yes(answers, W101):
        return {
            "status": "needs_review",
            "message": W101,
            "data": {
                "question": W101,
                "buttons": ["Yes", "No"],
                "declined_with": "No",
            },
            "log": [],
        }

    guest.booked.add(key)
    guest.counter += 1
    reference = f"{parsed.year}-{guest.counter:06d}"
    return {
        "status": "ok",
        "message": f"Beleg {reference} gebucht.",
        "data": {"reference": reference},
        "log": [],
    }


HIDDEN_CONTROL = "Hidden1"


def _screen_snapshot() -> dict:
    """The saved trace's first screen, plus one control with no size (offscreen)."""
    trace = json.loads(_DEFAULT_TRACE.read_text(encoding="utf-8-sig"))
    snapshot = trace["initial"]
    snapshot["windows"][0]["controls"].append(
        {
            "key": f"main/{HIDDEN_CONTROL}",
            "automation_id": HIDDEN_CONTROL,
            "name": "Versteckt",
            "control_type": "Edit",
            "rect": [0, 0, 0, 0],
            "enabled": True,
            "offscreen": True,
            "value": "",
        }
    )
    return snapshot


def _tiny_png() -> bytes:
    """A valid 1x1 white PNG."""
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"\x00\xff\xff\xff")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")


def _rejected(message: str) -> dict:
    return {"status": "rejected", "message": message, "data": {}, "log": []}


def _yes(answers: list, question: str) -> bool:
    for answer in answers:
        if not isinstance(answer, dict):
            continue
        if str(answer.get("press")) != "Yes":
            continue
        if like(str(answer.get("match") or ""), question):
            return True
    return False


def _parse_date(text: str) -> date | None:
    if not re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", text):
        return None
    try:
        return datetime.strptime(text, "%d.%m.%Y").date()
    except ValueError:
        return None


def _parse_amount(text: str) -> Decimal | None:
    if "," in text:
        whole, frac = text.split(",", 1)
        if not re.fullmatch(r"\d{1,3}(\.\d{3})*|\d+", whole):
            return None
        if not re.fullmatch(r"\d{1,2}", frac):
            return None
        return Decimal(whole.replace(".", "") + "." + frac)
    if re.fullmatch(r"\d{1,3}(\.\d{3})+|\d+", text):
        return Decimal(text.replace(".", ""))
    return None


def _format_amount(number: Decimal) -> str:
    quantized = abs(number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    whole, frac = f"{quantized:.2f}".split(".")
    pieces: list[str] = []
    while whole:
        pieces.append(whole[-3:])
        whole = whole[:-3]
    return ".".join(reversed(pieces)) + "," + frac


def _rate(text: str) -> Decimal | None:
    found = re.match(r"(\d+)", text)
    if found is None:
        return None
    return Decimal(found.group(1))


def _iban_ok(raw: str) -> bool:
    compact = raw.replace(" ", "").upper()
    if not 15 <= len(compact) <= 34:
        return False
    if re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]+", compact) is None:
        return False
    moved = compact[4:] + compact[:4]
    digits = []
    for char in moved:
        if char.isdigit():
            digits.append(char)
        elif char.isalpha():
            digits.append(str(ord(char) - 65 + 10))
        else:
            return False
    return int("".join(digits)) % 97 == 1


def run_hand(port: int, halt: threading.Event | None = None) -> None:
    """Poll a service on this laptop until `halt` is set or the process is interrupted.

    The token is the one `apprentice serve` already wrote. Teaching is answered with
    the saved FIBU trace. One line is printed for each command.
    """
    from apprentice.config import guest_token, load_settings

    settings = load_settings()
    guest = FakeGuest(f"http://127.0.0.1:{port}", guest_token(settings))
    guest.narrate = True
    guest.start()
    print("Simulated worker is polling. Ctrl+C ends it.", flush=True)
    try:
        while halt is None or not halt.is_set():
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        guest.stop()
        guest.close()


def main(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Simulated Windows worker for this laptop.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    try:
        run_hand(args.port, None)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
