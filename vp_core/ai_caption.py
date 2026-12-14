"""Подпись к ролику со стрима, которую придумывает ИИ: две строки в стиле TikTok-нарезок.

Провайдеры: Claude (Anthropic), Gemini (Google), DeepSeek, OpenRouter (есть бесплатные модели), Ollama (локально).

Пример: «ЭВЕЛОН С ВХ УГАРАЕТ» / «НАД СИМПЛОМ». Первая строка — кто и что делает (белая),
вторая — добивка (жёлтая). Берём то, что реально есть в отрывке: речь стримера, реакцию чата,
название эфира и игру.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

PROVIDERS = {
    # id: (название, модель по умолчанию, нужен ли ключ, переменная окружения с ключом)
    "claude": ("Claude", "claude-opus-5-5", True, "ANTHROPIC_API_KEY"),
    "gemini": ("Gemini", "gemini-2.5-flash", True, "GEMINI_API_KEY"),
    "deepseek": ("DeepSeek", "deepseek-chat", True, "DEEPSEEK_API_KEY"),
    "openrouter": ("OpenRouter", "", True, "OPENROUTER_API_KEY"),  # пусто — первая бесплатная модель
    "ollama": ("Ollama", "qwen2.5:7b", False, ""),
}
CLAUDE_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
JSON_RULE = '\n\nОтвет — только JSON без пояснений: {"line1": "...", "line2": "..."}'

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


def available(provider: str = "claude") -> bool:
    if provider != "claude":
        return True  # остальные работают через обычный HTTP
    import importlib.util

    return importlib.util.find_spec("anthropic") is not None


def get_key(provider: str, keys: dict | None) -> str:
    k = str((keys or {}).get(provider) or "").strip()
    env = PROVIDERS.get(provider, ("", "", False, ""))[3]
    if not k and env:
        k = os.environ.get(env, "").strip()
        if not k and provider == "gemini":
            k = os.environ.get("GOOGLE_API_KEY", "").strip()
    return k


def ai_keys(s) -> dict:
    """Ключи из настроек (со старым полем ai_key для Claude)."""
    keys = dict(getattr(s, "ai_keys", None) or {})
    if not keys.get("claude") and getattr(s, "ai_key", ""):
        keys["claude"] = s.ai_key
    return keys


def has_key(provider: str = "claude", keys: dict | None = None) -> bool:
    if provider not in PROVIDERS:
        return False
    return (not PROVIDERS[provider][2]) or bool(get_key(provider, keys))


def _clean(t: str, limit: int) -> str:
    t = " ".join(str(t or "").replace("\n", " ").split()).strip(" .\"«»'*")
    return t.upper()[:limit].strip()


def _parse(text: str) -> tuple[str, str]:
    """JSON из ответа модели (модели попроще любят обернуть его в ```json ...```)."""
    text = (text or "").strip()
    data = None
    for cand in (text, *re.findall(r"\{.*?\}", text, re.S)):
        try:
            data = json.loads(cand)
            if isinstance(data, dict):
                break
        except ValueError:
            data = None
    if not isinstance(data, dict):
        raise AIError("ИИ вернул непонятный ответ")
    l1, l2 = _clean(data.get("line1", ""), 40), _clean(data.get("line2", ""), 34)
    if not l1:
        raise AIError("ИИ вернул пустую подпись")
    return l1, l2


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


# ---------------------------------------------------------------- HTTP
def _http(url, body=None, headers=None, timeout=90, name="ИИ"):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET",
                                 headers={"Content-Type": "application/json", "User-Agent": "SlopMaker", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode("utf-8", "replace")
            j = json.loads(detail)
            err = j.get("error") if isinstance(j, dict) else None
            msg = (err.get("message") if isinstance(err, dict) else err) or detail
        except Exception:  # noqa: BLE001
            msg = ""
        msg = str(msg)[:160]
        if e.code in (401, 403) or (e.code == 400 and "api key" in msg.lower()):
            raise AIError(f"{name}: ключ не подошёл или нет доступа ({e.code}). {msg}".strip()) from None
        if e.code == 402:
            raise AIError(f"{name}: на счёте нет денег — пополните баланс") from None
        if e.code == 429:
            raise AIError(f"{name}: лимит запросов исчерпан — подождите или смените провайдера") from None
        raise _HTTPStatus(e.code, f"{name}: ошибка {e.code}. {msg}".strip()) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        reason = getattr(e, "reason", e)
        hint = " Gemini из России работает только через VPN." if name == "Gemini" else ""
        hint = " Запущена ли программа Ollama?" if name == "Ollama" else hint
        raise AIError(f"{name}: нет связи ({reason}).{hint}") from None
    except ValueError:
        raise AIError(f"{name}: непонятный ответ сервера") from None


class _HTTPStatus(AIError):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def _chat_openai(url, key, model, prompt, name, extra=None):
    """OpenAI-совместимый /chat/completions (DeepSeek, OpenRouter)."""
    body = {"model": model, "temperature": 0.9, "max_tokens": 400,
            "messages": [{"role": "system", "content": SYSTEM + JSON_RULE}, {"role": "user", "content": prompt}]}
    body.update(extra or {})
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    if "openrouter" in url:
        headers.update({"HTTP-Referer": "https://github.com/jklop7977-cell/videopajeee", "X-Title": "SlopMaker"})
    r = _http(url, body, headers, name=name)
    try:
        return r["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise AIError(f"{name}: пустой ответ") from None


def _openrouter_free(key):
    """Бесплатная модель OpenRouter: список меняется, поэтому выбираем на ходу."""
    r = _http("https://openrouter.ai/api/v1/models", headers={"Authorization": f"Bearer {key}"}, name="OpenRouter")
    free = [m.get("id", "") for m in r.get("data", []) if str(m.get("id", "")).endswith(":free")]
    if not free:
        raise AIError("OpenRouter: сейчас нет бесплатных моделей — впишите модель вручную")
    for pref in ("deepseek/deepseek-chat", "deepseek/deepseek-v3", "deepseek", "google/gemini", "qwen/", "meta-llama/"):
        for m in free:
            if m.startswith(pref):
                return m
    return free[0]


def _gemini(key, model, prompt):
    def call(m):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
        body = {"systemInstruction": {"parts": [{"text": SYSTEM}]},
                "contents": [{"role": "user", "parts": [{"text": prompt + JSON_RULE}]}],
                "generationConfig": {"temperature": 0.9, "responseMimeType": "application/json",
                                     "responseSchema": {"type": "OBJECT", "properties": {
                                         "line1": {"type": "STRING"}, "line2": {"type": "STRING"}},
                                         "required": ["line1", "line2"]}}}
        return _http(url, body, {"x-goog-api-key": key}, name="Gemini")

    try:
        r = call(model)
    except _HTTPStatus as e:
        if e.code != 404:
            raise
        # модель убрали — берём самую свежую flash из списка
        lst = _http("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
                    headers={"x-goog-api-key": key}, name="Gemini")
        names = [m["name"].split("/")[-1] for m in lst.get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", []) and "flash" in m.get("name", "")
                 and not re.search(r"image|tts|audio|live|thinking|exp", m.get("name", ""))]
        if not names:
            raise
        r = call(sorted(names, key=lambda n: ("lite" in n, "preview" in n, [-int(x) for x in re.findall(r"\d+", n)]))[0])
    if r.get("promptFeedback", {}).get("blockReason"):
        raise AIError("Gemini отказался подписывать этот отрывок")
    try:
        return "".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError, TypeError):
        raise AIError("Gemini: пустой ответ (возможно, отрывок заблокирован фильтром)") from None


def _ollama(model, prompt, base="http://127.0.0.1:11434"):
    body = {"model": model, "stream": False, "format": "json", "options": {"temperature": 0.9},
            "messages": [{"role": "system", "content": SYSTEM + JSON_RULE}, {"role": "user", "content": prompt}]}
    try:
        r = _http(base + "/api/chat", body, timeout=240, name="Ollama")
    except _HTTPStatus as e:
        if e.code == 404:
            raise AIError(f"Ollama: модели {model} нет — выполните в терминале «ollama pull {model}»") from None
        raise
    return (r.get("message") or {}).get("content", "")


def _claude(key, model, prompt):
    if not available("claude"):
        raise AIError("Модуль anthropic не установлен — обновите SlopMaker")
    import anthropic

    try:
        client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        kw = {}
        if model in ("claude-opus-5-5", "claude-sonnet-5-5"):
            # если модель откажется, запрос сам уйдёт на запасную
            kw = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        resp = client.beta.messages.create(
            model=model, max_tokens=2000, system=SYSTEM,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            timeout=90, **kw)
    except anthropic.AuthenticationError:
        raise AIError("Claude: ключ не подошёл — проверьте его в «Надписях»") from None
    except anthropic.PermissionDeniedError:
        raise AIError("Claude: у ключа нет доступа к модели") from None
    except anthropic.RateLimitError:
        raise AIError("Claude: слишком много запросов — попробуйте позже") from None
    except anthropic.APIConnectionError:
        raise AIError("Claude: нет связи с api.anthropic.com") from None
    except anthropic.APIStatusError as e:
        raise AIError(f"Claude: ошибка {e.status_code}") from None
    except TypeError as e:
        if "authentication" in str(e):
            raise AIError("Claude: не задан ключ — впишите его в «Надписях»") from None
        raise
    except anthropic.AnthropicError as e:
        raise AIError(f"Claude: {str(e)[:120]}") from None
    if resp.stop_reason == "refusal":
        raise AIError("Claude отказался подписывать этот отрывок")
    return next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")


def make_hook(provider: str = "claude", keys: dict | None = None, models: dict | None = None,
              streamer: str = "", title: str = "", game: str = "", speech: str = "",
              chat: list[str] | None = None, hint: str = "") -> tuple[str, str]:
    """(строка 1, строка 2). Бросает AIError с понятным текстом, если не вышло."""
    if provider not in PROVIDERS:
        raise AIError(f"Неизвестный провайдер ИИ: {provider}")
    name, default_model, need_key, _env = PROVIDERS[provider]
    key = get_key(provider, keys)
    if need_key and not key:
        raise AIError(f"{name}: не задан ключ — впишите его в «Надписях»")
    model = str((models or {}).get(provider) or "").strip() or default_model
    prompt = build_prompt(streamer, title, game, speech, chat or [], hint)
    if provider == "claude":
        text = _claude(key, model, prompt)
    elif provider == "gemini":
        text = _gemini(key, model, prompt)
    elif provider == "deepseek":
        text = _chat_openai("https://api.deepseek.com/chat/completions", key, model, prompt, "DeepSeek",
                            {"response_format": {"type": "json_object"}})
    elif provider == "openrouter":
        text = _chat_openai("https://openrouter.ai/api/v1/chat/completions", key, model or _openrouter_free(key),
                            prompt, "OpenRouter")
    else:
        text = _ollama(model, prompt)
    return _parse(text)
