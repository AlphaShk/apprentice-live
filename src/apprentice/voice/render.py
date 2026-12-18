"""English renderings of the application's words, used only for speaking.

Percept-1 speaks English only, while the application may speak German. When a case quotes
the application (`text_source` "application") in another language, the gateway adds
`text_en` and each option's `say_en` so the agent can say what the screen says. The
application's own words (`text`, `say`, `send`) are never changed, and a rendering is kept
only in this process's memory: it is never stored, relayed or logged as the application's
words (docs/ARCHITECTURE.md, "Voice gateway", "A case").

Without XAI_API_KEY, or with APPRENTICE_LLM=off, every rendering is null and the agent
renders the text itself, saying so.
"""

from __future__ import annotations

import asyncio
import copy
import logging
from collections.abc import Awaitable, Callable

log = logging.getLogger("apprentice.voice.render")

Translate = Callable[[str, str], Awaitable[str]]  # (text, app_language) -> English

SYSTEM = (
    "You render text that a business application shows on screen into plain spoken English, "
    "so a voice agent can read it aloud. Keep codes (such as E012 or W101), numbers, amounts, "
    "dates, names and invoice numbers exactly as written. Reply with the rendering only."
)


class Renderer:
    def __init__(self, translate: Translate | None, timeout: float = 8.0):
        self._translate = translate
        self._timeout = timeout
        self._cache: dict[tuple[str, str], str] = {}

    @classmethod
    def from_settings(cls, settings) -> Renderer:
        key = (settings.xai_api_key or "").strip()
        if not key or settings.llm == "off":
            return cls(None)
        # A tool waits on the gateway, so the model gets less time than while teaching.
        timeout = min(float(settings.xai_timeout), 8.0)
        return cls(_xai_translator(key, settings.xai_base_url, settings.xai_model, timeout),
                   timeout=timeout)

    @property
    def enabled(self) -> bool:
        return self._translate is not None

    async def english(self, text: str, app_language: str) -> str | None:
        if self._translate is None or not isinstance(text, str) or not text.strip():
            return None
        lang = str(app_language or "").lower()
        if lang == "en":
            return None
        key = (lang, text)
        if key in self._cache:
            return self._cache[key]
        try:
            rendered = await asyncio.wait_for(self._translate(text, lang), self._timeout)
        except Exception as exc:  # a missing rendering only means the agent renders it itself
            log.warning("No English rendering: %s", type(exc).__name__)
            return None
        rendered = rendered.strip() if isinstance(rendered, str) else ""
        if not rendered:
            return None
        self._cache[key] = rendered
        return rendered

    async def render_case(self, case: dict) -> dict:
        out = copy.deepcopy(case)
        options = out.get("options") or []
        lang = str(out.get("app_language") or "")
        speak = out.get("text_source") == "application" and lang.lower() != "en"
        out["text_en"] = await self.english(out.get("text") or "", lang) if speak else None
        for option in options:
            option["say_en"] = await self.english(option.get("say") or "", lang) if speak else None
        return out


def _xai_translator(api_key: str, base_url: str, model: str, timeout: float) -> Translate:
    import openai

    client = openai.AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=0)

    async def translate(text: str, app_language: str) -> str:
        reply = await client.chat.completions.create(
            model=model,
            temperature=0,
            messages=[
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"Application language: {app_language}\n\n{text}"},
            ],
        )
        return (reply.choices[0].message.content or "").strip()

    return translate
