"""English renderings of the application's words, used only for speaking (issue #25)."""

from __future__ import annotations

import asyncio
import copy
import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from apprentice.voice.render import Renderer

W101 = "W101: Betrag über Freigabegrenze (10.000,00).\r\nTrotzdem buchen?"


class FakeTranslate:
    """Counts calls; can fail or be slow on demand."""

    def __init__(self, fail: int = 0, delay: float = 0.0):
        self.calls: list[tuple[str, str]] = []
        self.fail = fail
        self.delay = delay

    async def __call__(self, text: str, app_language: str) -> str:
        self.calls.append((text, app_language))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            self.fail -= 1
            raise RuntimeError("the model is away")
        return f"EN[{text}]"


def question_case(**over) -> dict:
    case = {
        "id": "job-1", "skill": "book_invoice", "kind": "question", "route": "expert",
        "summary": "Alpen Logistik AG, AL-55090, 12500.00", "app_language": "de",
        "text": W101, "text_source": "application", "text_en": None,
        "field": None, "label": None, "value": None, "answer": "option",
        "options": [{"say": "Ja", "say_en": None, "send": "Ja"},
                    {"say": "Nein", "say_en": None, "send": "Nein"}],
        "may_always": False, "since": "2026-12-18T13:00:09Z",
    }
    case.update(over)
    return case


def run(coro):
    return asyncio.run(coro)


# --- english ---------------------------------------------------------------------------------

def test_english_translates_and_caches_per_text():
    fake = FakeTranslate()
    r = Renderer(fake)
    assert r.enabled

    async def go():
        a = await r.english("Beleg buchen?", "de")
        b = await r.english("Beleg buchen?", "de")
        c = await r.english("Nein", "de")
        return a, b, c

    assert run(go()) == ("EN[Beleg buchen?]", "EN[Beleg buchen?]", "EN[Nein]")
    assert fake.calls == [("Beleg buchen?", "de"), ("Nein", "de")]


def test_cache_is_per_language():
    fake = FakeTranslate()
    r = Renderer(fake)

    async def go():
        await r.english("Ja", "de")
        await r.english("Ja", "unknown")

    run(go())
    assert fake.calls == [("Ja", "de"), ("Ja", "unknown")]


def test_no_translator_gives_none():
    r = Renderer(None)
    assert not r.enabled
    assert run(r.english("Beleg buchen?", "de")) is None


@pytest.mark.parametrize("lang", ["en", "EN", "En"])
def test_english_application_needs_no_rendering(lang):
    fake = FakeTranslate()
    assert run(Renderer(fake).english("Book anyway?", lang)) is None
    assert fake.calls == []


@pytest.mark.parametrize("text", ["", "   ", "\r\n"])
def test_blank_text_gives_none(text):
    fake = FakeTranslate()
    assert run(Renderer(fake).english(text, "de")) is None
    assert fake.calls == []


def test_failure_is_not_cached():
    fake = FakeTranslate(fail=1)
    r = Renderer(fake)

    async def go():
        return await r.english("Nein", "de"), await r.english("Nein", "de"), await r.english("Nein", "de")

    assert run(go()) == (None, "EN[Nein]", "EN[Nein]")
    assert len(fake.calls) == 2


def test_slow_translator_gives_none_and_is_not_cached():
    fake = FakeTranslate(delay=0.5)
    r = Renderer(fake, timeout=0.05)
    assert run(r.english("Nein", "de")) is None
    fake.delay = 0.0
    assert run(r.english("Nein", "de")) == "EN[Nein]"


def test_an_empty_rendering_counts_as_failure():
    calls = []

    async def blank(text, lang):
        calls.append(text)
        return "   "

    r = Renderer(blank)
    assert run(r.english("Nein", "de")) is None
    assert run(r.english("Nein", "de")) is None
    assert len(calls) == 2


# --- render_case -----------------------------------------------------------------------------

def test_question_case_gets_text_en_and_say_en():
    fake = FakeTranslate()
    case = question_case()
    out = run(Renderer(fake).render_case(case))
    assert out["text_en"] == f"EN[{W101}]"
    assert [o["say_en"] for o in out["options"]] == ["EN[Ja]", "EN[Nein]"]
    # the application's words stay unchanged
    assert out["text"] == W101
    assert [(o["say"], o["send"]) for o in out["options"]] == [("Ja", "Ja"), ("Nein", "Nein")]


def test_render_case_does_not_change_the_input():
    case = question_case()
    before = copy.deepcopy(case)
    out = run(Renderer(FakeTranslate()).render_case(case))
    assert case == before
    assert out is not case and out["options"] is not case["options"]
    assert all(a is not b for a, b in zip(out["options"], case["options"]))


def test_service_text_gets_no_rendering():
    fake = FakeTranslate()
    case = question_case(kind="format", text_source="service", text="'invoice_date' (BelDat): ...",
                         options=[{"say": "2026-12-03", "say_en": "stale", "send": "2026-12-03"}],
                         text_en="stale")
    out = run(Renderer(fake).render_case(case))
    assert out["text_en"] is None and out["options"][0]["say_en"] is None
    assert fake.calls == []


def test_english_application_case_gets_no_rendering():
    fake = FakeTranslate()
    case = question_case(app_language="en", text="Book anyway?",
                         options=[{"say": "Yes", "say_en": None, "send": "Yes"}])
    out = run(Renderer(fake).render_case(case))
    assert out["text_en"] is None and out["options"][0]["say_en"] is None
    assert fake.calls == []


def test_without_translator_case_has_nulls():
    out = run(Renderer(None).render_case(question_case()))
    assert out["text_en"] is None
    assert all(o["say_en"] is None for o in out["options"])


def test_value_case_without_options():
    fake = FakeTranslate()
    case = question_case(kind="refused_fixable", answer="value", options=[],
                         text="Fehler E012: IBAN ungültig (Prüfziffer).")
    out = run(Renderer(fake).render_case(case))
    assert out["text_en"] == "EN[Fehler E012: IBAN ungültig (Prüfziffer).]"
    assert out["options"] == []


def test_a_failed_rendering_leaves_null():
    out = run(Renderer(FakeTranslate(fail=99)).render_case(question_case()))
    assert out["text_en"] is None
    assert all(o["say_en"] is None for o in out["options"])


# --- from_settings ---------------------------------------------------------------------------

@dataclass
class FakeSettings:
    xai_api_key: str = "test-key"
    xai_base_url: str = ""
    xai_model: str = "grok-test"
    xai_timeout: float = 5.0
    llm: str = "auto"


class StandIn:
    """An OpenAI-compatible endpoint on 127.0.0.1, so no request leaves the machine."""

    def __init__(self, reply: str = "Amount above the approval limit. Book anyway?"):
        self.calls: list[dict] = []
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                stand_in.calls.append({"path": self.path, "body": body,
                                       "auth": self.headers.get("Authorization")})
                payload = {"id": "c1", "object": "chat.completion", "created": 0, "model": body["model"],
                           "choices": [{"index": 0, "finish_reason": "stop",
                                        "message": {"role": "assistant", "content": f"  {reply}\n"}}]}
                data = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d/v1" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def stand_in():
    s = StandIn()
    yield s
    s.close()


@pytest.mark.parametrize("over", [{"xai_api_key": ""}, {"xai_api_key": "   "}, {"llm": "off"}])
def test_from_settings_without_a_key_or_with_the_model_off_is_not_enabled(over):
    r = Renderer.from_settings(FakeSettings(**over))
    assert not r.enabled
    assert run(r.english("Nein", "de")) is None


def test_from_settings_renders_through_the_model(stand_in):
    r = Renderer.from_settings(FakeSettings(xai_base_url=stand_in.url))
    assert r.enabled
    assert run(r.english(W101, "de")) == "Amount above the approval limit. Book anyway?"
    assert len(stand_in.calls) == 1
    call = stand_in.calls[0]
    assert call["path"].endswith("/chat/completions")
    assert call["body"]["model"] == "grok-test"
    assert call["body"]["temperature"] == 0
    assert call["auth"] == "Bearer test-key"
    messages = call["body"]["messages"]
    assert messages[0]["role"] == "system"
    assert W101 in messages[-1]["content"]


def test_from_settings_unreachable_model_gives_none():
    r = Renderer.from_settings(FakeSettings(xai_base_url="http://127.0.0.1:9/v1", xai_timeout=2.0))
    assert run(r.english("Nein", "de")) is None
