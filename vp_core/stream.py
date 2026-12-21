"""Хайлайты стрима: чат (или звук) → самые ржачные/хайповые моменты → скачать только их.

Источники чата по порядку:
  1) файл чата, который выбрал пользователь (TwitchDownloader JSON, YouTube live_chat.json, текст с таймкодами);
  2) повтор чата прошедшего стрима на YouTube (через yt-dlp);
  3) чат записи (VOD) на Twitch.
Если чата нет — моменты ищутся по звуку (скачивается только звуковая дорожка).
"""
from __future__ import annotations

import json
import os
import re

import tempfile
import threading
import time
import urllib.error
import urllib.request

from .ffmpeg_utils import Cancelled, ffmpeg_path

# смех и реакции в чате (рус/англ, эмоуты Twitch, эмодзи)
LAUGH = re.compile(
    r"(?:[ах]{2,}){2,}|(?:ха){2,}|(?:хе){2,}|(?:хи){2,}|ору|орну|ржу|ржака|ржач|угар|лол|кек|"
    r"kekw|kekl|kek|lul|lulw|omegalul|lmao|lmfao|haha|ahah|xd|icant|😂|🤣|😆|😹|\){3,}", re.I)
HYPE = re.compile(
    r"pog|poggers|pogchamp|monkas|wtf|wow|omg|вау|жесть|офиг|имба|капец|пипец|нифига|ничего себе|"
    r"\+{2,}|!{3,}|😱|🔥|😳|💀", re.I)
_TS = re.compile(r"^\s*\[?(\d{1,2}:)?(\d{1,2}):(\d{2})(?:[.,]\d+)?\]?\s*(.*)$")


# ------------------------------------------------------------------ yt-dlp
def _ydl_opts(**extra):
    o = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True,
         "ffmpeg_location": os.path.dirname(ffmpeg_path()), "windowsfilenames": True,
         "retries": 5, "fragment_retries": 5}
    o.update(extra)
    return o


def fetch_info(url: str) -> dict:
    """Сведения о видео/стриме без скачивания."""
    import yt_dlp

    with yt_dlp.YoutubeDL(_ydl_opts(skip_download=True)) as y:
        try:
            info = y.extract_info(url, download=False)
        except yt_dlp.utils.DownloadError as e:
            raise RuntimeError("Не получилось открыть ссылку: " + str(e).replace("ERROR: ", "").split("; please report")[0]) from None
    if info.get("_type") == "playlist" and info.get("entries"):
        info = next(iter(info["entries"]))
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise RuntimeError("Стрим ещё идёт. Хайлайты делаются по записи (VOD): дождитесь конца эфира и вставьте ссылку на запись.")
    return info


def url_duration(info: dict) -> float:
    """Длина по прямой ссылке на файл (если сайт не сообщил её сам)."""
    import subprocess

    from .ffmpeg_utils import popen_kwargs

    direct = info.get("url") or ""
    if not direct:
        for f in reversed(info.get("formats") or []):
            if f.get("url"):
                direct = f["url"]
                break
    if not direct:
        return 0.0
    hdr = "".join(f"{k}: {v}\r\n" for k, v in (info.get("http_headers") or {}).items())
    cmd = [ffmpeg_path(), "-hide_banner"] + (["-headers", hdr] if hdr else []) + ["-i", direct]
    try:
        p = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60, **popen_kwargs())
    except Exception:  # noqa: BLE001
        return 0.0
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", p.stderr.decode("utf-8", "ignore"))
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


def _hook(on_progress, cancel_event):
    def hook(d):
        if cancel_event is not None and cancel_event.is_set():
            raise Cancelled()
        if on_progress and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if total:
                on_progress(min(1.0, (d.get("downloaded_bytes") or 0) / total))
    return hook


def download_audio(url: str, out_dir: str, on_progress=None, cancel_event=None) -> str:
    """Только звук стрима (лёгкий файл) — для поиска моментов по громкости."""
    import yt_dlp

    os.makedirs(out_dir, exist_ok=True)
    opts = _ydl_opts(format="bestaudio/worstaudio/worst", outtmpl=os.path.join(out_dir, "audio [%(id)s].%(ext)s"),
                     progress_hooks=[_hook(on_progress, cancel_event)])
    with yt_dlp.YoutubeDL(opts) as y:
        info = y.extract_info(url, download=True)
        for rd in info.get("requested_downloads") or []:
            p = rd.get("filepath")
            if p and os.path.exists(p):
                return p
        return y.prepare_filename(info)


def download_section(url: str, start: float, end: float, out_path_noext: str, max_height=1080,
                     on_progress=None, cancel_event=None) -> str:
    """Скачать только кусок [start, end] секунд."""
    import yt_dlp
    from yt_dlp.utils import download_range_func

    h = int(max_height)
    opts = _ydl_opts(
        format=f"bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b",
        merge_output_format="mp4",
        outtmpl=out_path_noext + ".%(ext)s",
        download_ranges=download_range_func(None, [(max(0.0, start), end)]),
        progress_hooks=[_hook(on_progress, cancel_event)],
    )
    with yt_dlp.YoutubeDL(opts) as y:
        try:
            info = y.extract_info(url, download=True)
        except yt_dlp.utils.DownloadError as e:
            if cancel_event is not None and cancel_event.is_set():
                raise Cancelled()
            raise RuntimeError("Не получилось скачать кусок стрима: " + str(e).replace("ERROR: ", "").split("; please report")[0]) from None
        for rd in info.get("requested_downloads") or []:
            p = rd.get("filepath")
            if p and os.path.exists(p):
                return p
    for ext in (".mp4", ".mkv", ".webm"):
        if os.path.exists(out_path_noext + ext):
            return out_path_noext + ext
    raise RuntimeError("Кусок стрима не скачался")


# ------------------------------------------------------------------ чат: разбор файлов
def _yt_chat_line(obj):
    """Одна строка YouTube live_chat.json → (секунда, текст) или None."""
    rep = obj.get("replayChatItemAction") or {}
    off = rep.get("videoOffsetTimeMsec")
    if off is None:
        return None
    for act in rep.get("actions") or []:
        item = (act.get("addChatItemAction") or {}).get("item") or {}
        r = item.get("liveChatTextMessageRenderer") or item.get("liveChatPaidMessageRenderer")
        if not r:
            continue
        parts = []
        for run in (r.get("message") or {}).get("runs") or []:
            if "text" in run:
                parts.append(run["text"])
            elif "emoji" in run:
                e = run["emoji"]
                sc = (e.get("shortcuts") or [""])[0]
                parts.append(e.get("emojiId") if len(e.get("emojiId", "")) <= 2 else sc)
        return int(off) / 1000.0, " ".join(p for p in parts if p)
    return None


def parse_chat_text(text: str):
    """Чат из файла любого из поддерживаемых видов → [(секунда, текст)]."""
    text = text.lstrip("﻿")
    st = text.lstrip()
    out = []
    # TwitchDownloader / Twitch JSON
    if st.startswith("{") or st.startswith("["):
        try:
            data = json.loads(st)
            comments = data.get("comments") if isinstance(data, dict) else data
            if isinstance(comments, list) and comments and isinstance(comments[0], dict):
                for c in comments:
                    t = c.get("content_offset_seconds", c.get("contentOffsetSeconds", c.get("t")))
                    msg = c.get("message")
                    body = msg.get("body") if isinstance(msg, dict) else (msg or c.get("text") or c.get("body") or "")
                    if t is not None:
                        out.append((float(t), str(body)))
                if out:
                    return sorted(out)
        except ValueError:
            pass
    # YouTube live_chat.json: JSON по строке
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                r = _yt_chat_line(json.loads(line))
            except ValueError:
                r = None
            if r:
                out.append(r)
    if out:
        return sorted(out)
    # текст: «[1:23:45] ник: сообщение» или «1:23:45 сообщение»
    for line in text.splitlines():
        m = _TS.match(line)
        if not m:
            continue
        h = int(m.group(1)[:-1]) if m.group(1) else 0
        sec = h * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        out.append((float(sec), m.group(4)))
    return sorted(out)


def read_chat_file(path: str):
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            with open(path, "r", encoding=enc) as f:
                return parse_chat_text(f.read())
        except UnicodeDecodeError:
            continue
    return []


# ------------------------------------------------------------------ чат: из сети
def youtube_chat(url: str, info: dict, tmp_dir: str, cancel_event=None):
    """Повтор чата прошедшего стрима YouTube (если он есть)."""
    subs = info.get("subtitles") or {}
    if "live_chat" not in subs:
        return []
    import yt_dlp

    base = os.path.join(tmp_dir, "chat")
    opts = _ydl_opts(skip_download=True, writesubtitles=True, subtitleslangs=["live_chat"], outtmpl=base + ".%(ext)s",
                     progress_hooks=[_hook(None, cancel_event)])
    with yt_dlp.YoutubeDL(opts) as y:
        y.download([url])
    for n in os.listdir(tmp_dir):
        if n.startswith("chat") and "live_chat" in n:
            return read_chat_file(os.path.join(tmp_dir, n))
    return []


_TWITCH_GQL = "https://gql.twitch.tv/gql"
_TWITCH_CLIENT = "kimne78kx3ncx6brgo4mv6wki5h1ko"  # публичный client-id сайта twitch.tv
_TWITCH_HASH = "b70a3591ff0f4e0313d126c6a1502d79a1c02baebb288227c582044aa76adf6a"


def _twitch_comments(vid: str, offset: int):
    """Одна страница чата записи начиная с секунды offset: [(секунда, id, текст)]."""
    var = {"videoID": vid, "contentOffsetSeconds": int(offset)}
    body = json.dumps([{"operationName": "VideoCommentsByOffsetOrCursor", "variables": var,
                        "extensions": {"persistedQuery": {"version": 1, "sha256Hash": _TWITCH_HASH}}}]).encode()
    req = urllib.request.Request(_TWITCH_GQL, data=body, method="POST", headers={
        "Client-Id": _TWITCH_CLIENT, "Content-Type": "text/plain;charset=UTF-8",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    last = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode("utf-8"))
            break
        except (urllib.error.URLError, ValueError, OSError) as e:
            last = e
            time.sleep(0.6 * (attempt + 1))
    else:
        raise RuntimeError(f"чат Twitch недоступен: {last}")
    d = data[0] if isinstance(data, list) else data
    comments = (((d.get("data") or {}).get("video") or {}).get("comments")) or {}
    if d.get("errors") and not comments:
        raise RuntimeError("чат Twitch недоступен: " + str(d["errors"])[:200])
    out = []
    for e in comments.get("edges") or []:
        n = e.get("node") or {}
        frags = ((n.get("message") or {}).get("fragments")) or []
        out.append((float(n.get("contentOffsetSeconds", 0)), n.get("id") or "", "".join(f.get("text", "") for f in frags)))
    return out


def twitch_chat(video_id: str, duration: float, on_progress=None, cancel_event=None, workers: int = 6):
    """Чат записи Twitch. Листаем по времени записи (по курсору Twitch теперь отдаёт только первую страницу):
    запись делится на участки, каждый участок читается своим потоком, повторы убираются по id сообщения."""
    import concurrent.futures as cf

    vid = str(video_id).lstrip("v")
    duration = max(1.0, float(duration or 0))
    first = _twitch_comments(vid, 0)   # заодно проверка, что чат вообще отдаётся
    n = max(1, min(int(workers), int(duration // 600) + 1))
    bounds = [duration * i / n for i in range(n + 1)]
    done = [0.0] * n
    seen, out, lock = set(), [], threading.Lock()

    def add(rows):
        with lock:
            for t, mid, text in rows:
                key = mid or (t, text)
                if key not in seen:
                    seen.add(key)
                    out.append((t, text))

    add(first)

    def part(k):
        pos, end = bounds[k], bounds[k + 1]
        while pos < end:
            if cancel_event is not None and cancel_event.is_set():
                return
            rows = _twitch_comments(vid, int(pos))
            add(rows)
            if not rows:
                pos += 30          # тишина в чате — шагаем дальше
            else:
                last = max(t for t, _m, _x in rows)
                # следующая страница — с секунды последнего сообщения (+1, если страница не сдвинулась)
                pos = last + 1 if last <= pos else last
            done[k] = min(1.0, (pos - bounds[k]) / max(1.0, end - bounds[k]))
            if on_progress:
                on_progress(sum(done) / n)

    with cf.ThreadPoolExecutor(max_workers=n) as ex:
        futs = [ex.submit(part, k) for k in range(n)]
        errors = []
        for f in futs:
            try:
                f.result()
            except Exception as e:  # noqa: BLE001
                errors.append(e)
    if cancel_event is not None and cancel_event.is_set():
        raise Cancelled()
    if errors and len(out) < 50:
        raise RuntimeError(str(errors[0]))
    out.sort(key=lambda x: x[0])
    return out


# ------------------------------------------------------------------ оценка моментов
def chat_series(messages, duration: float):
    """По секундам: (вес, сообщений, смеха). Смех весит больше, хайп — чуть больше обычного."""
    n = int(duration) + 1
    w = [0.0] * n
    cnt = [0] * n
    lol = [0] * n
    for t, text in messages:
        i = int(t)
        if 0 <= i < n:
            low = str(text).lower()
            is_lol = bool(LAUGH.search(low))
            w[i] += 1.0 + (2.5 if is_lol else 0.0) + (1.0 if HYPE.search(low) else 0.0)
            cnt[i] += 1
            lol[i] += is_lol
    return w, cnt, lol


def _smooth(x, k):
    out, acc, q = [], 0.0, []
    for v in x:
        q.append(v)
        acc += v
        if len(q) > k:
            acc -= q.pop(0)
        out.append(acc / len(q))
    # центрируем окно
    sh = k // 2
    return out[sh:] + [out[-1]] * sh if len(out) > sh else out


def pick_from_chat(messages, duration, count, length, delay=5.0, start=0.0, end=None, min_gap=4.0, min_score=0.0):
    """Моменты по всплескам чата. Окно ставится так, чтобы реакция чата (минус задержка)
    была ближе к концу ролика: сначала то, что вызвало реакцию, потом сама реакция.
    Возвращает [(начало, длина, описание)] по времени."""
    end = min(duration, end or duration)
    w, cnt, lol = chat_series(messages, duration)
    sm = _smooth(w, 4)
    base = _smooth(w, 240)  # фон: насколько чат активен в этой части стрима
    score = [s / (b + 0.5) * (1 + s) ** 0.5 for s, b in zip(sm, base)]
    ratio = [s / (b + 0.5) for s, b in zip(sm, base)]  # во сколько раз чат оживился против фона
    L = max(3.0, float(length))
    post = min(8.0, L * 0.3)
    order = sorted(range(len(score)), key=lambda i: score[i], reverse=True)
    chosen = []
    for i in order:
        if len(chosen) >= count or score[i] <= 0:
            break
        if ratio[i] < min_score:
            continue
        moment = i - delay
        a = max(start, min(moment - (L - post), end - L))
        b = a + L
        if b > end or a < start:
            continue
        if any(not (b + min_gap <= x or y + min_gap <= a) for x, y, _ in chosen):
            continue
        lo, hi = max(0, int(a + delay)), min(len(cnt), int(b + delay) + 1)
        msg, laughs = sum(cnt[lo:hi]), sum(lol[lo:hi])
        chosen.append((a, b, f"чат: {msg} сообщ., смех: {laughs}"))
    return sorted((round(a, 2), round(b - a, 2), why) for a, b, why in chosen)


def enough_chat(messages, duration) -> bool:
    return len(messages) >= max(40, duration / 90)


def tmpdir():
    return tempfile.mkdtemp(prefix="slop_stream_")



