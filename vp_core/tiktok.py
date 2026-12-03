"""Официальный TikTok Content Posting API: вход в аккаунт (OAuth + PKCE) и загрузка видео.

Нужно своё приложение на developers.tiktok.com с продуктами Login Kit и Content Posting API
и скоупами user.info.basic, video.upload, video.publish. Пока TikTok не проверил (audit)
ваше приложение, ролики через Direct Post публикуются только как приватные (SELF_ONLY).
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import asdict, dataclass, fields

from .config import app_dir

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
API = "https://open.tiktokapis.com/v2"
SCOPES = "user.info.basic,video.upload,video.publish"
SCOPE_STATS = ",video.list"  # статистика: нужен продукт Display API в кабинете TikTok

PRIVACY_LEVELS = [
    ("PUBLIC_TO_EVERYONE", "Всем"),
    ("MUTUAL_FOLLOW_FRIENDS", "Друзьям"),
    ("FOLLOWER_OF_CREATOR", "Подписчикам"),
    ("SELF_ONLY", "Только мне"),
]
MODES = [
    ("direct", "Сразу публиковать"),
    ("inbox", "В черновики (доделать в приложении)"),
]

MB = 1024 * 1024
MAX_CAPTION = 2200


class TikTokError(Exception):
    pass


def redirect_uri(port: int) -> str:
    return f"http://localhost:{int(port)}/callback/"


# ------------------------------------------------------------------ HTTP
def _request(method, url, *, token=None, json_body=None, form=None, data=None, headers=None, timeout=60):
    h = {"User-Agent": "SlopMaker/1.0"}
    h.update(headers or {})
    body = None
    if token:
        h["Authorization"] = f"Bearer {token}"
    if json_body is not None:
        body = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        h["Content-Type"] = "application/json; charset=UTF-8"
    elif form is not None:
        body = urllib.parse.urlencode(form).encode("ascii")
        h["Content-Type"] = "application/x-www-form-urlencoded"
    elif data is not None:
        body = data
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    except urllib.error.URLError as e:
        raise TikTokError(f"Нет связи с TikTok: {e.reason}") from None
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else {}
    except ValueError:
        payload = {"_raw": raw[:300].decode("utf-8", "replace")}
    return status, payload


def _api(method, path, token, json_body=None):
    status, p = _request(method, API + path, token=token,
                         json_body=json_body if json_body is not None else ({} if method == "POST" else None))
    err = p.get("error") if isinstance(p, dict) else None
    if isinstance(err, dict) and err.get("code") not in (None, "", "ok"):
        raise TikTokError(f"{err.get('code')}: {err.get('message') or 'ошибка TikTok'}")
    if status >= 400:
        raise TikTokError(f"HTTP {status}: {str(p)[:300]}")
    return p.get("data") or {}


# ------------------------------------------------------------------ аккаунты
@dataclass
class Account:
    open_id: str
    platform: str = "tiktok"    # tiktok | youtube
    name: str = ""
    username: str = ""
    access_token: str = ""
    refresh_token: str = ""
    expires_at: float = 0.0
    refresh_expires_at: float = 0.0
    enabled: bool = True
    mode: str = "direct"
    privacy: str = "SELF_ONLY"
    extra_tags: str = ""
    disable_comment: bool = False
    disable_duet: bool = False
    disable_stitch: bool = False

    @property
    def title(self):
        if self.username and self.name:
            return f"{self.name} (@{self.username})"
        return self.name or (f"@{self.username}" if self.username else self.open_id[:10])


class AccountStore:
    """Аккаунты и их токены хранятся только у вас на компьютере (папка настроек программы)."""

    def __init__(self, path=None):
        self.path = path or os.path.join(app_dir(), "tiktok_accounts.json")
        self.lock = threading.RLock()
        self.accounts: list[Account] = []
        self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            names = {fl.name for fl in fields(Account)}
            self.accounts = [Account(**{k: v for k, v in a.items() if k in names}) for a in data]
        except Exception:  # noqa: BLE001
            self.accounts = []

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump([asdict(a) for a in self.accounts], f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)

    def get(self, open_id):
        return next((a for a in self.accounts if a.open_id == open_id), None)

    def upsert(self, acc: Account):
        with self.lock:
            old = self.get(acc.open_id)
            if old:
                # при повторном входе сохраняем пользовательские настройки аккаунта
                for k in ("enabled", "mode", "privacy", "extra_tags", "disable_comment",
                          "disable_duet", "disable_stitch"):
                    setattr(acc, k, getattr(old, k))
                self.accounts[self.accounts.index(old)] = acc
            else:
                self.accounts.append(acc)
            self.save()

    def remove(self, open_id):
        with self.lock:
            self.accounts = [a for a in self.accounts if a.open_id != open_id]
            self.save()

    def enabled(self):
        return [a for a in self.accounts if a.enabled]


# ------------------------------------------------------------------ вход
def _apply_token(acc: Account, t: dict):
    now = time.time()
    acc.access_token = t.get("access_token", acc.access_token)
    acc.refresh_token = t.get("refresh_token", acc.refresh_token)
    acc.expires_at = now + float(t.get("expires_in") or 0)
    if t.get("refresh_expires_in"):
        acc.refresh_expires_at = now + float(t["refresh_expires_in"])


def _token_call(form):
    status, p = _request("POST", TOKEN_URL, form=form)
    if "access_token" not in p:
        msg = p.get("error_description") or p.get("message") or p.get("error") or str(p)[:300]
        raise TikTokError(f"TikTok не выдал токен: {msg}")
    return p


def login(client_key: str, client_secret: str, port: int = 8765, timeout: float = 300,
          cancel_event: threading.Event | None = None, stats: bool = False) -> Account:
    """Открывает браузер со входом в TikTok и ждёт возврата на localhost."""
    if not client_key or not client_secret:
        raise TikTokError("Сначала впишите Client key и Client secret своего приложения TikTok")
    verifier = secrets.token_urlsafe(48)[:64]
    # Login Kit for Desktop: code_challenge = SHA256(code_verifier) в hex
    challenge = hashlib.sha256(verifier.encode("ascii")).hexdigest()
    state = secrets.token_urlsafe(16)
    redirect = redirect_uri(port)
    result: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            u = urllib.parse.urlparse(self.path)
            if not u.path.startswith("/callback"):
                self.send_response(404)
                self.end_headers()
                return
            q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
            result.update(q)
            ok = "code" in q and q.get("state") == state
            text = ("Готово! Аккаунт подключён — вернитесь в программу SlopMaker."
                    if ok else "Вход не выполнен: " + (q.get("error_description") or q.get("error") or "нет кода"))
            html = (f"<html><meta charset='utf-8'><body style='font-family:sans-serif;background:#111;"
                    f"color:#eee;display:flex;height:90vh;align-items:center;justify-content:center'>"
                    f"<h2>{text}</h2></body></html>")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html.encode("utf-8"))

        def log_message(self, *_a):
            pass

    try:
        srv = http.server.HTTPServer(("127.0.0.1", int(port)), Handler)
    except OSError:
        raise TikTokError(f"Порт {port} занят. Поменяйте порт в настройках TikTok "
                          f"(и Redirect URI в кабинете разработчика).") from None
    srv.timeout = 0.5
    params = {
        "client_key": client_key,
        "scope": SCOPES + (SCOPE_STATS if stats else ""),
        "response_type": "code",
        "redirect_uri": redirect,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "disable_auto_auth": "1",  # всегда спрашивать аккаунт — удобно для нескольких аккаунтов
    }
    webbrowser.open(AUTH_URL + "?" + urllib.parse.urlencode(params))
    deadline = time.time() + timeout
    try:
        while not result and time.time() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                raise TikTokError("Вход отменён")
            srv.handle_request()
    finally:
        srv.server_close()
    if not result:
        raise TikTokError("Не дождались входа в браузере (5 минут)")
    if result.get("state") != state:
        raise TikTokError("Ответ от TikTok не прошёл проверку (state). Попробуйте ещё раз.")
    if "code" not in result:
        raise TikTokError("Вход не выполнен: " + (result.get("error_description") or result.get("error") or "?"))

    t = _token_call({
        "client_key": client_key,
        "client_secret": client_secret,
        "code": result["code"],
        "grant_type": "authorization_code",
        "redirect_uri": redirect,
        "code_verifier": verifier,
    })
    acc = Account(open_id=t.get("open_id") or "")
    _apply_token(acc, t)
    fill_profile(acc)
    if not acc.open_id:
        raise TikTokError("TikTok не вернул id аккаунта")
    return acc


def refresh_if_needed(acc: Account, client_key: str, client_secret: str, force=False) -> bool:
    """Обновляет access token (живёт ~сутки). Возвращает True, если токен обновился."""
    if not force and acc.expires_at - time.time() > 600:
        return False
    if not acc.refresh_token:
        raise TikTokError("Нет refresh token — переподключите аккаунт")
    if acc.refresh_expires_at and acc.refresh_expires_at < time.time():
        raise TikTokError("Срок входа истёк — переподключите аккаунт")
    t = _token_call({
        "client_key": client_key,
        "client_secret": client_secret,
        "grant_type": "refresh_token",
        "refresh_token": acc.refresh_token,
    })
    _apply_token(acc, t)
    return True


def fill_profile(acc: Account):
    try:
        d = _api("GET", "/user/info/?fields=open_id,display_name,avatar_url", acc.access_token)
        u = d.get("user") or {}
        acc.open_id = u.get("open_id") or acc.open_id
        acc.name = u.get("display_name") or acc.name
    except TikTokError:
        pass
    try:
        ci = creator_info(acc)
        acc.username = ci.get("creator_username") or acc.username
        acc.name = acc.name or ci.get("creator_nickname") or ""
    except TikTokError:
        pass


def list_videos(acc: Account, count: int = 20) -> list[dict]:
    """Последние ролики аккаунта со статистикой (нужен доступ video.list)."""
    fields = "id,title,create_time,share_url,duration,view_count,like_count,comment_count,share_count"
    d = _api("POST", f"/video/list/?fields={fields}", acc.access_token, {"max_count": max(1, min(20, count))})
    return d.get("videos") or []


def creator_info(acc: Account) -> dict:
    return _api("POST", "/post/publish/creator_info/query/", acc.access_token)


# ------------------------------------------------------------------ загрузка
def normalize_tags(text: str) -> list[str]:
    out, seen = [], set()
    for t in re.split(r"[\s,;]+", text or ""):
        t = t.strip().lstrip("#").strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append("#" + t)
    return out


def build_caption(template: str, title: str, part: int, total: int, tags: str, extra: str = "") -> str:
    text = (template or "").replace("{title}", title).replace("{part}", str(part)).replace("{total}", str(total))
    caption = " ".join(x for x in [text.strip(), " ".join(normalize_tags(f"{tags} {extra}"))] if x)
    return caption[:MAX_CAPTION]


def _chunks(size: int):
    """(chunk_size, count): файл до 64 МБ — одним куском, больше — по 10 МБ, остаток в последний кусок."""
    if size <= 64 * MB:
        return size, 1
    chunk = 10 * MB
    return chunk, size // chunk


def upload_video(acc: Account, path: str, caption: str, on_progress=None, cancel_event=None) -> str:
    size = os.path.getsize(path)
    chunk, count = _chunks(size)
    source = {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": count}
    if acc.mode == "inbox":
        data = _api("POST", "/post/publish/inbox/video/init/", acc.access_token, {"source_info": source})
    else:
        data = _api("POST", "/post/publish/video/init/", acc.access_token, {
            "post_info": {
                "title": caption[:MAX_CAPTION],
                "privacy_level": acc.privacy,
                "disable_comment": bool(acc.disable_comment),
                "disable_duet": bool(acc.disable_duet),
                "disable_stitch": bool(acc.disable_stitch),
                "video_cover_timestamp_ms": 1000,
            },
            "source_info": source,
        })
    publish_id, upload_url = data.get("publish_id"), data.get("upload_url")
    if not publish_id or not upload_url:
        raise TikTokError(f"TikTok не дал адрес для загрузки: {data}")

    with open(path, "rb") as f:
        for i in range(count):
            if cancel_event is not None and cancel_event.is_set():
                raise TikTokError("Отменено")
            start = i * chunk
            end = size - 1 if i == count - 1 else start + chunk - 1
            f.seek(start)
            buf = f.read(end - start + 1)
            status, p = _request("PUT", upload_url, data=buf, timeout=900, headers={
                "Content-Type": "video/mp4",
                "Content-Length": str(len(buf)),
                "Content-Range": f"bytes {start}-{end}/{size}",
            })
            if status not in (200, 201, 206):
                raise TikTokError(f"Загрузка куска {i + 1}/{count} не прошла: HTTP {status} {str(p)[:200]}")
            if on_progress:
                on_progress((i + 1) / count)
    return publish_id


def wait_status(acc: Account, publish_id: str, cancel_event=None, timeout=900, on_status=None) -> str:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        if cancel_event is not None and cancel_event.is_set():
            return last or "CANCELLED"
        d = _api("POST", "/post/publish/status/fetch/", acc.access_token, {"publish_id": publish_id})
        st = d.get("status") or ""
        if st != last and on_status:
            on_status(st)
        last = st
        if st in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX"):
            return st
        if st == "FAILED":
            raise TikTokError(f"TikTok отклонил ролик: {d.get('fail_reason') or 'без причины'}")
        time.sleep(5)
    return last or "TIMEOUT"
