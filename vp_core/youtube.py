"""YouTube Shorts через официальный YouTube Data API v3.

Нужен свой проект в Google Cloud: включить «YouTube Data API v3», создать OAuth-клиент типа
«Приложение для ПК» (Desktop app) и вписать в программу Client ID и Client secret.
Shorts — это обычное вертикальное видео до 3 минут; #shorts в названии помогает YouTube его распознать.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

from .tiktok import Account, TikTokError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
SCOPES = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly"

PRIVACY = [("public", "Всем"), ("unlisted", "По ссылке"), ("private", "Только мне")]
SHORTS_MAX_SEC = 180
CHUNK = 8 * 1024 * 1024


class YouTubeError(TikTokError):
    """Ошибка YouTube (наследуем, чтобы очередь публикаций обрабатывала одинаково)."""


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
            status, raw, rh = r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        status, raw, rh = e.code, e.read(), dict(e.headers or {})
    except urllib.error.URLError as e:
        raise YouTubeError(f"Нет связи с YouTube: {e.reason}") from None
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else {}
    except ValueError:
        payload = {"_raw": raw[:300].decode("utf-8", "replace")}
    return status, payload, rh


def _err(status, p) -> str:
    e = p.get("error") if isinstance(p, dict) else None
    if isinstance(e, dict):
        reason = ""
        errs = e.get("errors") or []
        if errs and isinstance(errs[0], dict):
            reason = errs[0].get("reason", "")
        msg = e.get("message") or str(e)
        if reason == "quotaExceeded":
            msg = "закончилась дневная квота YouTube API (она обновляется раз в сутки; лимит можно попросить увеличить в Google Cloud)"
        elif reason == "uploadLimitExceeded":
            msg = "YouTube ограничил число загрузок на этом канале на сегодня"
        return f"{msg}" + (f" ({reason})" if reason and reason not in ("quotaExceeded",) else "")
    if isinstance(e, str):
        return f"{e}: {p.get('error_description', '')}"
    return f"HTTP {status}: {str(p)[:200]}"


def redirect_uri(port: int) -> str:
    return f"http://127.0.0.1:{int(port)}/"


def _apply_token(acc: Account, t: dict):
    acc.access_token = t.get("access_token", acc.access_token)
    if t.get("refresh_token"):
        acc.refresh_token = t["refresh_token"]
    acc.expires_at = time.time() + float(t.get("expires_in") or 3600)


def login(client_id: str, client_secret: str, port: int = 8766, timeout: float = 300,
          cancel_event: threading.Event | None = None) -> Account:
    if not client_id or not client_secret:
        raise YouTubeError("Сначала впишите Client ID и Client secret своего проекта Google")
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe(16)
    redirect = redirect_uri(port)
    result: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}
            if "code" not in q and "error" not in q:
                self.send_response(404)
                self.end_headers()
                return
            result.update(q)
            ok = "code" in q and q.get("state") == state
            text = ("Готово! Канал подключён — вернитесь в программу SlopMaker."
                    if ok else "Вход не выполнен: " + (q.get("error") or "нет кода"))
            html = (f"<html><meta charset='utf-8'><body style='font-family:sans-serif;background:#111;color:#eee;"
                    f"display:flex;height:90vh;align-items:center;justify-content:center'><h2>{text}</h2></body></html>")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html.encode("utf-8"))

        def log_message(self, *_a):
            pass

    try:
        srv = http.server.HTTPServer(("127.0.0.1", int(port)), Handler)
    except OSError:
        raise YouTubeError(f"Порт {port} занят — поменяйте порт YouTube в «Ключи API»") from None
    srv.timeout = 0.5
    params = {"client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": SCOPES,
              "access_type": "offline", "prompt": "consent select_account", "state": state,
              "code_challenge": challenge, "code_challenge_method": "S256"}
    webbrowser.open(AUTH_URL + "?" + urllib.parse.urlencode(params))
    deadline = time.time() + timeout
    try:
        while not result and time.time() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                raise YouTubeError("Вход отменён")
            srv.handle_request()
    finally:
        srv.server_close()
    if not result:
        raise YouTubeError("Не дождались входа в браузере (5 минут)")
    if result.get("state") != state or "code" not in result:
        raise YouTubeError("Вход не выполнен: " + (result.get("error") or "ответ не прошёл проверку"))
    status, t, _h = _request("POST", TOKEN_URL, form={
        "code": result["code"], "client_id": client_id, "client_secret": client_secret,
        "redirect_uri": redirect, "grant_type": "authorization_code", "code_verifier": verifier})
    if "access_token" not in t:
        raise YouTubeError("Google не выдал токен: " + _err(status, t))
    acc = Account(open_id="", platform="youtube", privacy="public", mode="direct")
    _apply_token(acc, t)
    ch = channel_info(acc)
    acc.open_id = "yt:" + ch["id"]
    acc.name = ch.get("title", "")
    acc.username = (ch.get("handle") or "").lstrip("@")
    return acc


def refresh_if_needed(acc: Account, client_id: str, client_secret: str, force=False) -> bool:
    if not force and acc.expires_at - time.time() > 300:
        return False
    if not acc.refresh_token:
        raise YouTubeError("Нет refresh token — переподключите канал")
    status, t, _h = _request("POST", TOKEN_URL, form={
        "client_id": client_id, "client_secret": client_secret, "refresh_token": acc.refresh_token,
        "grant_type": "refresh_token"})
    if "access_token" not in t:
        msg = _err(status, t)
        if "invalid_grant" in msg:
            msg = ("доступ к каналу истёк или отозван — переподключите канал. Если проект Google в режиме "
                   "«Testing», вход действует 7 дней: опубликуйте приложение (Publish app) в настройках OAuth")
        raise YouTubeError("Не удалось обновить вход: " + msg)
    _apply_token(acc, t)
    return True


def channel_info(acc: Account) -> dict:
    status, p, _h = _request("GET", f"{API}/channels?part=snippet,contentDetails&mine=true", token=acc.access_token)
    items = p.get("items") or []
    if status >= 400 or not items:
        raise YouTubeError("Не удалось получить канал: " + (_err(status, p) if status >= 400 else
                                                            "у этого аккаунта Google нет канала YouTube"))
    it = items[0]
    sn = it.get("snippet") or {}
    return {"id": it.get("id", ""), "title": sn.get("title", ""), "handle": sn.get("customUrl", ""),
            "uploads": ((it.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads", "")}


def build_texts(title_tpl: str, desc_tpl: str, title: str, part: int, total: int, tags: str, extra: str = ""):
    """Заголовок (до 100 символов) и описание с хэштегами для Shorts."""
    from .tiktok import normalize_tags

    def fill(t):
        return (t or "").replace("{title}", title).replace("{part}", str(part)).replace("{total}", str(total))

    tag_list = normalize_tags(f"{tags} {extra}")
    head = fill(title_tpl).strip() or title
    if "#shorts" not in head.lower() and len(head) + 8 <= 100:
        head += " #shorts"
    if len(head) > 100:
        head = head[:99].rstrip() + "…"
    desc = fill(desc_tpl).strip()
    if tag_list:
        desc = (desc + "\n\n" + " ".join(tag_list)).strip()
    return head.replace("<", "‹").replace(">", "›"), desc.replace("<", "‹").replace(">", "›")[:4900], \
        [t.lstrip("#") for t in tag_list][:30]


def upload_video(acc: Account, path: str, title: str, description: str, tags, on_progress=None,
                 cancel_event=None) -> str:
    """Загрузка с докачкой (resumable). Возвращает id ролика."""
    size = os.path.getsize(path)
    meta = {"snippet": {"title": title, "description": description, "tags": list(tags or []), "categoryId": "24"},
            "status": {"privacyStatus": acc.privacy if acc.privacy in ("public", "unlisted", "private") else "public",
                       "selfDeclaredMadeForKids": False}}
    status, p, h = _request("POST", UPLOAD_URL + "?uploadType=resumable&part=snippet,status", token=acc.access_token,
                            json_body=meta, headers={"X-Upload-Content-Type": "video/mp4",
                                                     "X-Upload-Content-Length": str(size)})
    loc = h.get("Location") or h.get("location")
    if status >= 400 or not loc:
        raise YouTubeError("YouTube не принял загрузку: " + _err(status, p))
    sent = 0
    retries = 0
    with open(path, "rb") as f:
        while sent < size:
            if cancel_event is not None and cancel_event.is_set():
                raise YouTubeError("Отменено")
            f.seek(sent)
            buf = f.read(min(CHUNK, size - sent))
            end = sent + len(buf) - 1
            status, p, h = _request("PUT", loc, data=buf, timeout=900, headers={
                "Content-Type": "video/mp4", "Content-Length": str(len(buf)),
                "Content-Range": f"bytes {sent}-{end}/{size}"})
            if status in (200, 201):
                vid = p.get("id")
                if not vid:
                    raise YouTubeError(f"YouTube не вернул id ролика: {str(p)[:200]}")
                if on_progress:
                    on_progress(1.0)
                return vid
            if status == 308:  # кусок принят, продолжаем с того места, что сервер подтвердил
                rng = h.get("Range") or h.get("range") or ""
                sent = int(rng.split("-")[-1]) + 1 if "-" in rng else 0
                retries = 0
            elif status >= 500 and retries < 5:
                retries += 1
                time.sleep(2 ** retries)
                st2, _p2, h2 = _request("PUT", loc, data=b"", headers={"Content-Range": f"bytes */{size}",
                                                                      "Content-Length": "0"})
                rng = h2.get("Range") or h2.get("range") or ""
                sent = int(rng.split("-")[-1]) + 1 if "-" in rng else 0
                continue
            else:
                raise YouTubeError("Загрузка прервалась: " + _err(status, p))
            if on_progress:
                on_progress(min(0.99, sent / size))
    raise YouTubeError("Загрузка не завершилась")


def list_videos(acc: Account, count: int = 20):
    """Последние ролики канала со статистикой."""
    ch = channel_info(acc)
    if not ch["uploads"]:
        return []
    status, p, _h = _request("GET", f"{API}/playlistItems?part=contentDetails&maxResults={min(50, count)}"
                                    f"&playlistId={urllib.parse.quote(ch['uploads'])}", token=acc.access_token)
    if status >= 400:
        raise YouTubeError(_err(status, p))
    ids = [it["contentDetails"]["videoId"] for it in p.get("items") or [] if it.get("contentDetails")]
    if not ids:
        return []
    status, p, _h = _request("GET", f"{API}/videos?part=snippet,statistics&id={','.join(ids)}", token=acc.access_token)
    if status >= 400:
        raise YouTubeError(_err(status, p))
    out = []
    for v in p.get("items") or []:
        sn, stt = v.get("snippet") or {}, v.get("statistics") or {}
        out.append({"title": sn.get("title", ""), "published": sn.get("publishedAt", ""),
                    "views": int(stt.get("viewCount", 0)), "likes": int(stt.get("likeCount", 0)),
                    "comments": int(stt.get("commentCount", 0)), "shares": 0,
                    "url": f"https://youtube.com/shorts/{v.get('id')}"})
    return out
