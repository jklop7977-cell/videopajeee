"""Слежка за стримерами: кто в эфире → запись кусками → из каждого куска сразу моменты (по чату и звуку)
→ обычная нарезка со сдвг-видео, баннерами, субтитрами → по желанию автопубликация.

Twitch: статус эфира одним запросом на всех (тот же публичный запрос, что делает сайт), чат — анонимно
через IRC (только чтение). Другие площадки (YouTube, Kick и т. п.) — через yt-dlp, реже и без чата
(моменты ищутся по звуку).
"""
from __future__ import annotations

import calendar
import collections
import copy
import itertools
import json
import os
import re
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request

from .config import app_dir, fmt_time
from .ffmpeg_utils import ffmpeg_path, popen_kwargs, probe

_ids = itertools.count(1)
_LOGIN = re.compile(r"^[A-Za-z0-9_]{2,25}$")
_TW_URL = re.compile(r"(?:https?://)?(?:www\.|m\.)?twitch\.tv/([A-Za-z0-9_]{2,25})/?(?:\?.*)?$", re.I)
_SEG_NAME = re.compile(r"(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})")

GQL = "https://gql.twitch.tv/gql"
CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"  # публичный client-id сайта twitch.tv
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"

OFFLINE, LIVE, RECORDING, WAITING, ERROR, CHECKING = "offline", "live", "recording", "waiting", "error", "checking"


def parse_entry(text: str):
    """«ник», «twitch.tv/ник» или любая ссылка → (kind, key, name). None — если не похоже ни на что."""
    t = (text or "").strip().strip("@").strip()
    if not t:
        return None
    m = _TW_URL.match(t)
    if m:
        return "twitch", m.group(1).lower(), m.group(1)
    if _LOGIN.match(t):
        return "twitch", t.lower(), t
    if re.match(r"^(https?://)?[\w.-]+\.[a-z]{2,}/", t, re.I):
        url = t if "://" in t else "https://" + t
        name = re.sub(r"^https?://(www\.)?", "", url).rstrip("/")
        return "url", url, name[:40]
    return None


class Streamer:
    def __init__(self, kind, key, name, enabled=True, sid=None):
        self.id = sid or next(_ids)
        self.kind = kind          # twitch | url
        self.key = key            # логин twitch или ссылка
        self.name = name
        self.enabled = enabled
        self.status = CHECKING if enabled else OFFLINE
        self.title = ""
        self.game = ""
        self.viewers = 0
        self.avatar = ""
        self.live_since = 0.0
        self.error = ""
        self.last_check = 0.0
        # запись
        self.proc: subprocess.Popen | None = None
        self.rec_dir = ""
        self.rec_started = 0.0
        self.rec_bytes = 0
        self.seen_segments: set[str] = set()
        self.chunks = 0
        self.clips = 0
        self.saved = 0
        self.fails = 0
        self.retry_at = 0.0
        self.cam = None           # где вебка в кадре [x, y, ш, в] (доли) — для раскладки «вебка + геймплей»
        self.last_frame = ""      # свежий кусок записи — из него берём кадр для выбора вебки
        self.edit = True          # монтировать моменты (выкл — только сохранять запись)
        self.pub = True           # выкладывать его моменты (если включена автопубликация)
        self.clip_log: list[float] = []   # когда собраны ролики — для «за сутки»
        self.recent: list[str] = []       # последние готовые ролики — для ручной выкладки
        self.cam_auto = False     # вебка найдена автоматически (а не выделена вручную)
        self.full_cam = False     # стример на весь кадр — отдельной вебки нет
        self.cam_tries = 0

    def to_json(self):
        d = {"id": self.id, "kind": self.kind, "key": self.key, "name": self.name, "enabled": self.enabled}
        if self.cam:
            d["cam"] = self.cam
            if self.cam_auto:
                d["cam_auto"] = True
        if not self.edit:
            d["edit"] = False
        if not self.pub:
            d["pub"] = False
        return d

    def view(self, chat_n=0):
        return {"id": self.id, "kind": self.kind, "key": self.key, "name": self.name, "enabled": self.enabled,
                "status": self.status, "title": self.title, "game": self.game, "viewers": self.viewers,
                "avatar": self.avatar, "error": self.error,
                "liveFor": fmt_time(int(time.time() - self.live_since)) if self.live_since and self.status in (LIVE, RECORDING, WAITING) else "",
                "recFor": fmt_time(int(time.time() - self.rec_started)) if self.status == RECORDING and self.rec_started else "",
                "recMb": round(self.rec_bytes / 1048576), "chunks": self.chunks, "clips": self.clips,
                "saved": self.saved, "chat": chat_n, "cam": self.cam, "edit": self.edit, "pub": self.pub,
                "camAuto": self.cam_auto, "fullCam": self.full_cam,
                "clipsDay": sum(1 for t in self.clip_log if t > time.time() - 86400),
                "lastClip": int(time.time() - self.clip_log[-1]) if self.clip_log else -1,
                "liveSince": time.strftime("%H:%M", time.localtime(self.live_since)) if self.live_since and self.status in (LIVE, RECORDING, WAITING) else "",
                "fails": self.fails, "recent": self.recent[-5:][::-1],
                "url": f"https://twitch.tv/{self.key}" if self.kind == "twitch" else self.key}


# ------------------------------------------------------------------ статус эфира
def _gql(query: str):
    req = urllib.request.Request(GQL, data=json.dumps({"query": query}).encode(), method="POST",
                                 headers={"Client-Id": CLIENT_ID, "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def twitch_status(logins):
    """{логин: {live, title, game, viewers, avatar, name, since}} одним запросом на пачку до 35 стримеров."""
    out = {}
    logins = [x for x in logins if _LOGIN.match(x)]
    for i in range(0, len(logins), 35):
        part = logins[i:i + 35]
        q = "query{" + " ".join(
            f'u{j}:user(login:"{lg}"){{login displayName profileImageURL(width:70) '
            f'stream{{id title viewersCount createdAt game{{displayName}}}}}}' for j, lg in enumerate(part)) + "}"
        data = _gql(q)
        if data.get("errors") and not data.get("data"):
            raise RuntimeError("Twitch не ответил: " + str(data["errors"])[:200])
        d = data.get("data") or {}
        for j, lg in enumerate(part):
            u = d.get(f"u{j}")
            if not u:
                out[lg] = {"missing": True}
                continue
            stv = u.get("stream") or {}
            since = 0.0
            if stv.get("createdAt"):
                try:
                    since = float(calendar.timegm(time.strptime(stv["createdAt"][:19], "%Y-%m-%dT%H:%M:%S")))
                except ValueError:
                    since = 0.0
            out[lg] = {"live": bool(stv), "title": stv.get("title") or "", "viewers": stv.get("viewersCount") or 0,
                       "game": (stv.get("game") or {}).get("displayName") or "", "avatar": u.get("profileImageURL") or "",
                       "name": u.get("displayName") or lg, "since": since}
    return out


def ytdlp_live(url: str, height: int):
    """Через yt-dlp: идёт ли эфир по ссылке, и если да — прямая ссылка на поток."""
    import yt_dlp

    from .stream import _ydl_opts

    h = int(height)
    opts = _ydl_opts(skip_download=True, format=f"best[height<={h}]/best", live_from_start=False)
    with yt_dlp.YoutubeDL(opts) as y:
        try:
            info = y.extract_info(url, download=False)
        except yt_dlp.utils.DownloadError as e:
            msg = str(e).lower()
            if any(k in msg for k in ("not currently live", "is offline", "will begin", "premieres", "not live",
                                      "no video formats", "this live event")):
                return {"live": False}
            raise RuntimeError(str(e).replace("ERROR: ", "").split("; please report")[0][:200]) from None
    if info.get("_type") == "playlist" and info.get("entries"):
        info = next(iter(info["entries"]))
    if not (info.get("is_live") or info.get("live_status") == "is_live"):
        return {"live": False, "title": info.get("title") or ""}
    direct = info.get("url")
    if not direct:
        for f in reversed(info.get("formats") or []):
            if f.get("url") and (f.get("height") or 0) <= h:
                direct = f["url"]
                break
    return {"live": True, "url": direct, "headers": info.get("http_headers") or {}, "title": info.get("title") or "",
            "avatar": info.get("thumbnail") or "", "viewers": info.get("concurrent_view_count") or 0,
            "name": info.get("uploader") or info.get("channel") or ""}


def resolve_stream(st: Streamer, height: int):
    """Прямая ссылка на поток для записи: {url, headers}."""
    url = f"https://www.twitch.tv/{st.key}" if st.kind == "twitch" else st.key
    r = ytdlp_live(url, height)
    if not r.get("live") or not r.get("url"):
        raise RuntimeError("эфир недоступен для записи")
    return r


# ------------------------------------------------------------------ чат Twitch (анонимно, только чтение)
class TwitchChat:
    """Одно соединение на все каналы. Хранит последние сообщения с временем прихода."""

    def __init__(self, log=print, keep_sec=3600):
        self.log = log
        self.keep = keep_sec
        self.want: set[str] = set()
        self.joined: set[str] = set()
        self.msgs: dict[str, collections.deque] = collections.defaultdict(collections.deque)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._sock = None
        self._thread = None

    def set_channels(self, chans):
        with self._lock:
            self.want = {c.lower() for c in chans}
        if self.want and (self._thread is None or not self._thread.is_alive()):
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def add(self, chan, text, t=None):
        with self._lock:
            q = self.msgs[chan.lower()]
            q.append((t or time.time(), text))
            lim = time.time() - self.keep
            while q and q[0][0] < lim:
                q.popleft()

    def between(self, chan, t0, t1):
        with self._lock:
            return [(t - t0, m) for t, m in self.msgs.get(chan.lower(), ()) if t0 <= t <= t1]

    def count(self, chan, since):
        with self._lock:
            return sum(1 for t, _m in self.msgs.get(chan.lower(), ()) if t >= since)

    def stop(self):
        self._stop.set()
        try:
            if self._sock:
                self._sock.close()
        except OSError:
            pass

    def _send(self, line):
        self._sock.sendall((line + "\r\n").encode("utf-8"))

    def _loop(self):
        delay = 2
        while not self._stop.is_set() and self.want:
            try:
                raw = socket.create_connection(("irc.chat.twitch.tv", 6697), timeout=30)
                self._sock = ssl.create_default_context().wrap_socket(raw, server_hostname="irc.chat.twitch.tv")
                self._sock.settimeout(1.0)
                self._send("PASS SCHMOOPIIE")
                self._send(f"NICK justinfan{int(time.time()) % 90000 + 10000}")
                self.joined = set()
                buf = b""
                last_rx = time.time()
                last_join = 0.0
                delay = 2
                while not self._stop.is_set():
                    with self._lock:
                        add, rem = self.want - self.joined, self.joined - self.want
                    if add and time.time() - last_join > 0.6:
                        c = sorted(add)[0]
                        self._send(f"JOIN #{c}")
                        self.joined.add(c)
                        last_join = time.time()
                    for c in rem:
                        self._send(f"PART #{c}")
                        self.joined.discard(c)
                    if not self.want:
                        break
                    try:
                        self._sock.settimeout(0.3 if self.want - self.joined else 1.0)
                        chunk = self._sock.recv(65536)
                    except socket.timeout:
                        if time.time() - last_rx > 360:
                            raise ConnectionError("чат молчит слишком долго") from None
                        continue
                    if not chunk:
                        raise ConnectionError("чат закрыл соединение")
                    last_rx = time.time()
                    buf += chunk
                    *lines, buf = buf.split(b"\r\n")
                    for ln in lines:
                        s = ln.decode("utf-8", "ignore")
                        if s.startswith("PING"):
                            self._send("PONG" + s[4:])
                            continue
                        m = re.match(r"^(?:@\S+ )?:\S+ PRIVMSG #(\w+) :(.*)$", s)
                        if m:
                            self.add(m.group(1), m.group(2))
            except Exception as e:  # noqa: BLE001
                if self._stop.is_set():
                    break
                self.log(f"[стримеры] Чат Twitch: {e}. Переподключаюсь через {delay} с")
                self._stop.wait(delay)
                delay = min(60, delay * 2)
            finally:
                try:
                    if self._sock:
                        self._sock.close()
                except OSError:
                    pass
                self._sock = None


# ------------------------------------------------------------------ монитор
class Monitor:
    """Фоновый поток: опрос эфиров, запуск/остановка записи, разбор готовых кусков."""

    def __init__(self, get_settings, add_job, log=print, remove_job=None):
        self.get_settings = get_settings  # () -> Settings (текущие настройки)
        self.remove_job = remove_job      # (Job) -> None: убрать из очереди пустой разбор
        self.add_job = add_job            # (path, Settings, title) -> Job
        self.log = log
        self.streamers: list[Streamer] = []
        self.jobs: list = []              # (streamer, job, chunk_path, chat_path)
        self.running = False
        self.last_poll = 0.0
        self.error = ""
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._closed = threading.Event()
        self._watch_thread = None
        self.chat = TwitchChat(log=log)
        # подменяются в тестах
        self.check_twitch = twitch_status
        self.check_url = ytdlp_live
        self.resolve = resolve_stream
        self.load()

    # ---------------- список стримеров
    def _path(self):
        return os.path.join(app_dir(), "streamers.json")

    def load(self):
        try:
            with open(self._path(), "r", encoding="utf-8") as f:
                data = json.load(f)
            for d in data:
                st = Streamer(d["kind"], d["key"], d.get("name") or d["key"], bool(d.get("enabled", True)))
                st.status = CHECKING if st.enabled else OFFLINE
                cam = d.get("cam")
                if isinstance(cam, list) and len(cam) == 4:
                    st.cam = [float(v) for v in cam]
                st.cam_auto = bool(d.get("cam_auto", False))
                st.edit = bool(d.get("edit", True))
                st.pub = bool(d.get("pub", True))
                self.streamers.append(st)
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def save(self):
        try:
            with open(self._path(), "w", encoding="utf-8") as f:
                json.dump([s.to_json() for s in self.streamers], f, ensure_ascii=False, indent=1)
        except OSError:
            pass

    def add(self, text: str):
        added, bad = [], []
        with self._lock:
            for line in re.split(r"[\n,;\s]+", text or ""):
                if not line.strip():
                    continue
                e = parse_entry(line)
                if not e:
                    bad.append(line.strip())
                    continue
                kind, key, name = e
                if any(s.kind == kind and s.key == key for s in self.streamers):
                    continue
                st = Streamer(kind, key, name)
                st.status = CHECKING
                self.streamers.append(st)
                added.append(st)
            self.save()
        if added:
            self.last_poll = 0
            self._wake.set()
        return added, bad

    def get(self, sid):
        return next((s for s in self.streamers if s.id == int(sid)), None)

    def remove(self, sid):
        with self._lock:
            st = self.get(sid)
            if not st:
                return False
            self._stop_rec(st, final=True)
            self.streamers.remove(st)
            self.save()
        return True

    def set_enabled(self, sid, on: bool):
        with self._lock:
            st = self.get(sid)
            if not st:
                return False
            st.enabled = bool(on)
            if not on:
                self._stop_rec(st, final=True)
                st.status = OFFLINE
            else:
                st.status = CHECKING
                self.last_poll = 0
                self._wake.set()
            self.save()
        return True

    def move(self, sid, delta):
        with self._lock:
            st = self.get(sid)
            if not st:
                return
            i = self.streamers.index(st)
            j = max(0, min(len(self.streamers) - 1, i + int(delta)))
            self.streamers.insert(j, self.streamers.pop(i))
            self.save()

    # ---------------- запуск/остановка
    def start(self):
        if self.running:
            return
        self.running = True
        self.error = ""
        self._stop.clear()
        for st in self.streamers:
            st.status = CHECKING if st.enabled else OFFLINE
            st.fails = 0
            st.retry_at = 0.0
        self.last_poll = 0
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        self.log("[стримеры] Слежка включена")

    def stop(self, process_tail=True):
        if not self.running:
            return
        self._stop.set()
        self._wake.set()
        with self._lock:
            for st in self.streamers:
                was_rec = st.status == RECORDING
                self._stop_rec(st, final=process_tail)
                # кто в эфире — остаётся «В эфире»: статусы проверяются и без слежки
                if was_rec or st.status == WAITING:
                    st.status = LIVE
            self.running = False
        self.chat.set_channels([])
        self.chat.stop()
        self.log("[стримеры] Слежка выключена")

    def recording_count(self):
        return sum(1 for s in self.streamers if s.status == RECORDING)

    # ---------------- статусы без слежки
    def watch(self):
        """Фоновая проверка «кто в эфире», пока программа открыта — даже если слежка (запись) выключена."""
        if self._watch_thread is None or not self._watch_thread.is_alive():
            self._watch_thread = threading.Thread(target=self._watch_loop, daemon=True)
            self._watch_thread.start()

    def close(self):
        self._closed.set()
        self._wake.set()

    def _watch_loop(self):
        while not self._closed.is_set():
            try:
                s = self.get_settings()
                if not self.running and any(st.enabled for st in self.streamers) \
                        and time.time() - self.last_poll >= max(15, int(s.mon_poll)):
                    self.last_poll = time.time()
                    self._poll(s)
            except Exception as e:  # noqa: BLE001
                self.error = str(e)
            if self.running:
                self._closed.wait(2.0)       # пока идёт слежка, статусы проверяет её цикл
            else:
                self._wake.wait(2.0)
                self._wake.clear()

    # ---------------- основной цикл
    def _loop(self):
        while not self._stop.is_set():
            try:
                s = self.get_settings()
                if time.time() - self.last_poll >= max(15, int(s.mon_poll)):
                    self._poll(s)
                    self.last_poll = time.time()
                self._tick(s)
            except Exception as e:  # noqa: BLE001
                self.error = str(e)
                self.log(f"[стримеры] {e}")
            self._wake.wait(2.0)
            self._wake.clear()

    def _poll(self, s):
        with self._lock:
            tw = [st for st in self.streamers if st.enabled and st.kind == "twitch"]
            others = [st for st in self.streamers if st.enabled and st.kind != "twitch"]
        if tw:
            try:
                res = self.check_twitch([st.key for st in tw])
                self.error = ""
            except Exception as e:  # noqa: BLE001
                self.log(f"[стримеры] Twitch не ответил ({e}), проверяю через yt-dlp")
                res, fails = {}, 0
                for st in tw:
                    try:
                        res[st.key] = self.check_url(f"https://www.twitch.tv/{st.key}", s.mon_height)
                    except Exception as e2:  # noqa: BLE001
                        fails += 1
                        st.status, st.error = ERROR, str(e2)[:160]
                self.error = f"Не получилось узнать, кто в эфире: {e}" if fails == len(tw) else ""
            for st in tw:
                r = res.get(st.key)
                if r is None:
                    continue
                if r.get("missing"):
                    st.status, st.error = ERROR, "Такого канала на Twitch нет"
                    continue
                self._apply(st, r, s)
        for st in others:
            # yt-dlp медленный: внешние ссылки проверяем не чаще раза в 3 минуты, кроме тех, что уже пишутся
            if st.status == RECORDING or time.time() - st.last_check < max(180, int(s.mon_poll)):
                continue
            st.last_check = time.time()
            try:
                r = self.check_url(st.key, s.mon_height)
            except Exception as e:  # noqa: BLE001
                st.status, st.error = ERROR, str(e)[:160]
                continue
            self._apply(st, r, s)

    def _apply(self, st, r, s):
        st.error = ""
        for k in ("title", "game", "viewers", "avatar"):
            if r.get(k):
                setattr(st, k, r[k])
        if r.get("name") and st.kind == "twitch":
            st.name = r["name"]
        if r.get("live"):
            if not st.live_since:
                st.live_since = r.get("since") or time.time()
            if st.status not in (RECORDING,):
                st.status = LIVE
        else:
            if st.status == RECORDING:
                self.log(f"[стримеры] {st.name}: эфир закончился")
                self._stop_rec(st, final=True)
            st.status = OFFLINE
            st.live_since = 0.0
            st.viewers = 0
            st.title = st.game = ""

    def _tick(self, s):
        """Запустить запись тем, кто в эфире (с учётом лимита), разобрать готовые куски, убрать отработанное."""
        with self._lock:
            live = [st for st in self.streamers if st.enabled and st.status in (LIVE, WAITING, RECORDING)]
            rec = [st for st in live if st.status == RECORDING]
            # упавшая запись: ffmpeg вышел сам
            for st in rec:
                if st.proc and st.proc.poll() is not None:
                    code = st.proc.returncode
                    st.proc = None
                    self._collect(st, s, final=True)
                    st.status = LIVE
                    st.fails += 1
                    st.retry_at = time.time() + min(120, 10 * st.fails)
                    self.log(f"[стримеры] {st.name}: запись прервалась (код {code}), перезапущу")
                    self.last_poll = 0
            slots = max(1, int(s.mon_max_rec)) - self.recording_count()
            starts = []
            for st in live:
                if st.status == RECORDING:
                    continue
                if slots <= 0:
                    st.status = WAITING
                    continue
                if time.time() < st.retry_at:
                    continue
                starts.append(st)
                slots -= 1
        for st in starts:
            if self._stop.is_set() or st not in self.streamers or not st.enabled:
                continue
            try:
                self._start_rec(st, s)
            except Exception as e:  # noqa: BLE001
                st.fails += 1
                st.retry_at = time.time() + min(300, 15 * st.fails)
                st.error = f"Не получилось начать запись: {str(e)[:150]}"
                self.log(f"[стримеры] {st.name}: {st.error}")
        with self._lock:
            for st in list(self.streamers):
                if st.status == RECORDING:
                    self._collect(st, s, final=False)
            self.chat.set_channels([st.key for st in self.streamers
                                    if st.kind == "twitch" and st.status == RECORDING])
            self._reap(s)

    # ---------------- запись
    def _rec_root(self, s):
        return os.path.join(s.output_dir, "_записи стримов")

    def _start_rec(self, st, s):
        info = self.resolve(st, s.mon_height)
        folder = os.path.join(self._rec_root(s), re.sub(r"[^\w.-]+", "_", st.name)[:40] or "stream")
        os.makedirs(folder, exist_ok=True)
        st.rec_dir = folder
        seg = max(15, int(float(s.mon_chunk_min) * 60))
        hdr = "".join(f"{k}: {v}\r\n" for k, v in (info.get("headers") or {}).items())
        base = re.sub(r"[^\w-]+", "_", st.key)[-30:] or "stream"
        cmd = [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y"]
        if info.get("re"):  # только для проверки: локальный файл проигрывается как живой эфир
            cmd += ["-re"]
        if hdr:
            cmd += ["-headers", hdr]
        cmd += ["-i", info["url"], "-map", "0:v:0?", "-map", "0:a:0?", "-c", "copy",
                "-f", "segment", "-segment_time", str(seg), "-segment_format", "mpegts", "-reset_timestamps", "1",
                "-strftime", "1", os.path.join(folder, base + "_%Y-%m-%d_%H-%M-%S.ts")]
        st.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   **popen_kwargs())
        st.rec_started = time.time()
        st.rec_bytes = 0
        st.status = RECORDING
        st.error = ""
        st.seen_segments = set(os.listdir(folder))  # старые файлы не трогаем
        self.log(f"[стримеры] {st.name}: в эфире — пишу ({s.mon_height}p, куски по {fmt_time(seg)})")

    def _stop_rec(self, st, final=True):
        p = st.proc
        if p and p.poll() is None:
            try:
                p.stdin.write(b"q")
                p.stdin.flush()
            except (OSError, ValueError):
                pass
            try:
                p.wait(timeout=8)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        st.proc = None
        if st.rec_dir and final and self.running:
            try:
                self._collect(st, self.get_settings(), final=True)
            except Exception as e:  # noqa: BLE001
                self.log(f"[стримеры] {st.name}: {e}")
        if st.status == RECORDING:
            st.status = LIVE

    def _segments(self, st):
        try:
            names = sorted(n for n in os.listdir(st.rec_dir) if n.endswith(".ts") and _SEG_NAME.search(n))
        except OSError:
            return []
        return [n for n in names if n not in st.seen_segments]

    def _collect(self, st, s, final):
        """Готовые куски записи → в работу. Последний кусок пишется, его берём только при final."""
        names = self._segments(st)
        total = 0
        for n in names:
            try:
                total += os.path.getsize(os.path.join(st.rec_dir, n))
            except OSError:
                pass
        st.rec_bytes = total
        ready = names if final else names[:-1]
        for n in ready:
            st.seen_segments.add(n)
            self._chunk_ready(st, os.path.join(st.rec_dir, n), s)

    def _chunk_ready(self, st, path, s):
        try:
            dur = probe(path)["duration"] if os.path.getsize(path) > 65536 else 0.0
        except Exception:  # noqa: BLE001
            dur = 0.0
        if dur < max(10.0, float(s.mon_seconds)):
            try:
                os.remove(path)
            except OSError:
                pass
            return
        st.chunks += 1
        st.last_frame = path
        m = _SEG_NAME.search(os.path.basename(path))
        t0 = time.mktime(time.strptime(m.group(1), "%Y-%m-%d_%H-%M-%S")) if m else os.path.getmtime(path) - dur
        if s.mon_mode == "save" or not st.edit:
            st.saved += 1
            self.log(f"[стримеры] {st.name}: сохранён кусок записи {fmt_time(dur)} → {path}")
            return
        chat_path = ""
        if st.kind == "twitch":
            msgs = self.chat.between(st.key, t0, t0 + dur)
            if msgs:
                chat_path = os.path.splitext(path)[0] + ".chat.txt"
                with open(chat_path, "w", encoding="utf-8") as f:
                    for off, text in msgs:
                        f.write(f"[{fmt_clock(off)}] {text.replace(chr(10), ' ')}\n")
        js = copy.deepcopy(s)
        js.split_mode = "stream"
        js.stream_rights = True
        js.stream_source = "auto"
        js.stream_chat_file = chat_path
        js.stream_strict = max(1, min(3, int(s.mon_strict)))
        js.parts = max(1, int(s.mon_parts))
        js.seg_seconds = max(5.0, float(s.mon_seconds))
        js.skip_start = js.skip_end = 0.0
        js.tt_auto = bool(s.mon_upload) and st.pub
        js.ctx_sid = st.id
        js.output_dir = os.path.join(s.output_dir, "Стримеры", safe_dir(st.name))
        js.ctx_streamer, js.ctx_game, js.ctx_title = st.name, st.game, st.title
        if s.mon_layout in ("cam", "camover", "full", "filler"):
            js.layout = s.mon_layout
        if js.layout in ("cam", "camover") and not st.cam and not st.full_cam and s.cam_auto and st.cam_tries < 3:
            self._find_cam(st, path)
        if st.full_cam and js.layout in ("cam", "camover"):
            js.layout = "full"
        if st.cam:
            js.cam_rect = list(st.cam)
            js.cam_auto = False   # уже знаем, где вебка — не ищем в каждом куске
        if s.mon_ai:
            js.hook_enabled = js.ai_hook = True
            js.hook_style = "outline"
            js.hook_duration = 0
            js.hook_size = max(int(js.hook_size), 88)
            if js.layout in ("cam", "camover") or (js.layout == "filler" and js.filler_enabled):
                js.hook_position = "seam"
        job = self.add_job(path, js, f"{st.name} {time.strftime('%d.%m %H-%M', time.localtime(t0))}")
        self.jobs.append((st, job, path, chat_path))
        self.log(f"[стримеры] {st.name}: кусок {fmt_time(dur)} ушёл на поиск моментов"
                 + (f" (чат: {len(self.chat.between(st.key, t0, t0 + dur))} сообщ.)" if st.kind == "twitch" else ""))

    def _find_cam(self, st, path):
        from . import camfind

        st.cam_tries += 1
        if not camfind.available():
            return
        try:
            r = camfind.find_cam(path)
        except Exception as e:  # noqa: BLE001
            r = {"error": str(e)}
        if r.get("full"):
            st.full_cam = True
            self.log(f"[стримеры] {st.name}: отдельной вебки нет — ролики будут на весь кадр")
        elif r.get("rect"):
            st.cam, st.cam_auto = list(r["rect"]), True
            self.save()
            self.log(f"[стримеры] {st.name}: вебка найдена автоматически ({r['rect'][2]:.0%} × {r['rect'][3]:.0%} кадра)")
        else:
            self.log(f"[стримеры] {st.name}: вебку не нашёл ({r.get('error', '')}), попытка {st.cam_tries} из 3")

    def _reap(self, s):
        keep = []
        for st, job, path, chat in self.jobs:
            if not job.finished:
                keep.append((st, job, path, chat))
                continue
            st.clips += len(job.files)
            if job.files:
                now = time.time()
                st.clip_log = [t for t in st.clip_log if t > now - 86400] + [now] * len(job.files)
                st.recent = (st.recent + list(job.files))[-10:]
            # кусок без ярких моментов — не засоряем им очередь (за ночь их были бы сотни)
            if job.state == "Готово" and not job.files and self.remove_job:
                self.remove_job(job)
            if job.state == "Готово" and not s.mon_keep:
                for p in (path, chat):
                    if p:
                        try:
                            os.remove(p)
                        except OSError:
                            pass
        self.jobs = keep

    def view(self):
        s = self.get_settings()
        since = time.time() - 60
        rows = [st.view(self.chat.count(st.key, since) if st.kind == "twitch" else 0) for st in list(self.streamers)]
        return {"running": self.running, "error": self.error, "streamers": rows,
                "live": sum(1 for r in rows if r["status"] in (LIVE, RECORDING, WAITING)),
                "recording": sum(1 for r in rows if r["status"] == RECORDING),
                "clips": sum(r["clips"] for r in rows), "pending": len(self.jobs),
                "nextPoll": max(0, int(self.last_poll + max(15, int(s.mon_poll)) - time.time())) if self.running else 0,
                "folder": self._rec_root(s)}


def safe_dir(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", name).strip("._") or "stream"


def fmt_clock(sec: float) -> str:
    sec = max(0, int(sec))
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"
