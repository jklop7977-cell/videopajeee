"""Подпись к ролику со стрима, которую придумывает ИИ (Claude): две строки в стиле TikTok-нарезок.

Пример: «ЭВЕЛОН С ВХ УГАРАЕТ» / «НАД СИМПЛОМ». Первая строка — кто и что делает (белая),
вторая — добивка (жёлтая). Берём то, что реально есть в отрывке: речь стримера, реакцию чата,
название эфира и игру.
"""
from __future__ import annotations

import json
import os

MODEL = "claude-opus-5-5"

SYSTEM = """Ты пишешь подписи для коротких нарезок со стримов в TikTok (русскоязычная аудитория).
Подпись — две строки поверх ролика, как у популярных клип-каналов:
  строка 1 (белая): кто и что делает — «ЭВЕЛОН С ВХ УГАРАЕТ»
  строка 2 (жёлтая): добивка, над кем / над чем / чем кончилось — «НАД СИМПЛОМ»

Правила:
- Пиши только о том, что видно из речи стримера, чата и названия эфира. Не выдумывай события и людей,
  которых там нет. Если ясно мало — пиши проще и общее, но всё равно цепляюще.
- Стримера называй так, как его зовут зрители, кириллицей (evelone2004 → ЭВЕЛОН, buster → БУСТЕР,
  mokrivskyi → МОКРИВСКИЙ), если не дано другое имя.
- Разговорный живой язык нарезок: «УГАРАЕТ», «ЖЁСТКО», «СГОРЕЛ», «ВЫДАЛ БАЗУ», «НЕ ВЫДЕРЖАЛ», «ОРЁТ».
  Без кликбейтной лжи, без эмодзи, без хэштегов, без кавычек и точек в конце.
- Строка 1: 2–5 слов, до 26 символов. Строка 2: 1–4 слова, до 22 символов. Всё ЗАГЛАВНЫМИ.
- Без оскорблений по признакам группы, без мата в подписи."""

SCHEMA = {
    "type": "object",
    "properties": {
        "line1": {"type": "string", "description": "белая строка: кто и что делает"},
        "line2": {"type": "string", "description": "жёлтая строка: добивка"},
    },
    "required": ["line1", "line2"],
    "additionalProperties": False,
}


class AIError(Exception):
    pass


def available() -> bool:
    import importlib.util

    return importlib.util.find_spec("anthropic") is not None


def has_key(key: str = "") -> bool:
    return bool((key or "").strip() or os.environ.get("ANTHROPIC_API_KEY"))


def _client(key: str):
    import anthropic

    key = (key or "").strip()
    return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()


def _clean(t: str, limit: int) -> str:
    t = " ".join(str(t or "").replace("\n", " ").split()).strip(" .\"«»'")
    return t.upper()[:limit].strip()


def build_prompt(streamer: str, title: str, game: str, speech: str, chat: list[str], hint: str = "") -> str:
    parts = []
    if streamer:
        parts.append(f"Стример: {streamer}")
    if title:
        parts.append(f"Название эфира / видео: {title}")
    if game:
        parts.append(f"Игра / категория: {game}")
    parts.append("Речь в отрывке (распознана автоматически, может быть с ошибками):\n"
                 + (speech.strip()[:3000] if speech and speech.strip() else "(речи нет или не распознана)"))
    if chat:
        parts.append("Чат в этот момент:\n" + "\n".join(c[:120] for c in chat[:80]))
    if hint and hint.strip():
        parts.append("Пожелания автора канала: " + hint.strip()[:500])
    parts.append("Придумай подпись к этому отрывку.")
    return "\n\n".join(parts)


def make_hook(key: str, streamer: str = "", title: str = "", game: str = "", speech: str = "",
              chat: list[str] | None = None, hint: str = "") -> tuple[str, str]:
    """(строка 1, строка 2). Бросает AIError с понятным текстом, если не вышло."""
    if not available():
        raise AIError("Модуль anthropic не установлен — обновите SlopMaker")
    import anthropic

    try:
        client = _client(key)
        resp = client.beta.messages.create(
            model=MODEL,
            max_tokens=2000,
            system=SYSTEM,
            messages=[{"role": "user", "content": build_prompt(streamer, title, game, speech, chat or [], hint)}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            timeout=90,
        )
    except anthropic.AuthenticationError:
        raise AIError("Ключ Anthropic API не подошёл — проверьте его в «Надписях»") from None
    except anthropic.PermissionDeniedError:
        raise AIError("У ключа Anthropic API нет доступа к модели") from None
    except anthropic.RateLimitError:
        raise AIError("Слишком много запросов к ИИ — попробуйте позже") from None
    except anthropic.APIConnectionError:
        raise AIError("Нет связи с ИИ (api.anthropic.com)") from None
    except anthropic.APIStatusError as e:
        raise AIError(f"ИИ ответил ошибкой {e.status_code}") from None
    except TypeError as e:
        if "authentication" in str(e):
            raise AIError("Не задан ключ Anthropic API — впишите его в «Надписях»") from None
        raise
    except anthropic.AnthropicError as e:
        msg = str(e)
        if "api_key" in msg or "auth" in msg.lower():
            raise AIError("Не задан ключ Anthropic API — впишите его в «Надписях»") from None
        raise AIError(f"ИИ: {msg[:120]}") from None
    if resp.stop_reason == "refusal":
        raise AIError("ИИ отказался подписывать этот отрывок")
    text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
    try:
        data = json.loads(text)
    except ValueError:
        raise AIError("ИИ вернул непонятный ответ") from None
    l1, l2 = _clean(data.get("line1", ""), 40), _clean(data.get("line2", ""), 34)
    if not l1:
        raise AIError("ИИ вернул пустую подпись")
    return l1, l2
