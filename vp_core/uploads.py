"""Очередь публикаций в TikTok: аккаунты работают параллельно, внутри аккаунта — по одному
ролику с паузой между публикациями."""
from __future__ import annotations

import csv
import datetime as dt
import itertools
import json
import os
import re
import threading
import time

from . import tiktok, youtube
from .config import app_dir
from .qc import check_for_upload

_ids = itertools.count(1)

QUEUED, WAITING, RUNNING, DONE, FAILED, CANCELLED = (
    "В очереди", "Ждёт паузу", "Загрузка", "Готово", "Ошибка", "Отменено")

def parse_slots(text: str):
    """«10:00, 14:30, 19:00» → [(10,0), (14,30), (19,0)]"""
    out = set()
    for m in re.finditer(r"(\d{1,2})[:.](\d{2})", text or ""):
        h, mi = int(m.group(1)), int(m.group(2))
        if 0 <= h < 24 and 0 <= mi < 60:
            out.add((h, mi))
    return sorted(out)


def next_slot(after: float, slots) -> float:
    """Ближайшее время из списка слотов не раньше after (по местному времени)."""
    if not slots:
        return after
    base = dt.datetime.fromtimestamp(after)
    for day in range(0, 8):
        d = (base + dt.timedelta(days=day)).date()
        for h, mi in slots:
            t = dt.datetime(d.year, d.month, d.day, h, mi).timestamp()
            if t >= after:
                return t
    return after


def log_publication(task, acc, status: str):
    """Строка в журнал публикаций (CSV в папке настроек, открывается в Excel)."""
    path = os.path.join(app_dir(), "publications.csv")
    new = not os.path.exists(path)
    try:
        with open(path, "a", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            if new:
                w.writerow(["Дата", "Аккаунт", "Ролик", "Подпись", "Статус", "publish_id"])
            w.writerow([time.strftime("%Y-%m-%d %H:%M"), acc.title if acc else task.account_title,
                        os.path.basename(task.path), task.caption, status, task.publish_id])
    except OSError:
        pass


_PART_RE = re.compile(r"^(?P<title>.*?)\s*-\s*часть\s*(?P<n>\d+)$", re.IGNORECASE)


def title_part_from_file(path: str):
    stem = os.path.splitext(os.path.basename(path))[0]
    m = _PART_RE.match(stem)
    if m:
        return m.group("title").strip(), int(m.group("n"))
    return stem, 1


class UploadTask:
    def __init__(self, path, account: tiktok.Account, caption, title="", description="", tags=None):
        self.id = next(_ids)
        self.path = path
        self.open_id = account.open_id
        self.platform = account.platform
        self.account_title = account.title
        self.caption = caption          # TikTok: подпись; YouTube: заголовок
        self.title = title
        self.description = description
        self.tags = list(tags or [])
        self.url = ""
        self.state = QUEUED
        self.detail = ""
        self.progress = 0.0
        self.error = ""
        self.publish_id = ""
        self.sid = 0                    # id стримера, если ролик пришёл из слежки
        self.at = 0.0                   # своё время публикации (календарь); 0 — по очереди
        self.done_at = 0.0
        self.eta = 0.0                  # когда примерно выйдет (для календаря)
        self.cancel_event = threading.Event()
        self.thread = None

    @property
    def finished(self):
        return self.state in (DONE, FAILED, CANCELLED)


class UploadManager:
    def __init__(self, store: tiktok.AccountStore, creds, log=print):
        """creds() -> dict(key, secret, interval, schedule, slots)"""
        self.store = store
        self.creds = creds
        self.log = log
        self.tasks: list[UploadTask] = []
        self.lock = threading.RLock()
        self.next_allowed: dict[str, float] = {}
        self._rr = 0
        self._rr_by = {}
        self.history: list[tuple[int, float]] = []   # (id стримера, когда вышло) — для «Вышло за сутки»
        self._saved_sig = None
        self._load()
        threading.Thread(target=self._scheduler, daemon=True).start()

    # -------------------------------------------------------------- сохранение очереди
    # Запланированные публикации переживают перезапуск программы: очередь лежит в queue.json.
    @staticmethod
    def _qpath():
        return os.path.join(app_dir(), "queue.json")

    def _load(self):
        try:
            with open(self._qpath(), "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        n = 0
        for d in data if isinstance(data, list) else []:
            acc = self.store.get(d.get("open_id", ""))
            if not acc or not os.path.isfile(d.get("path", "")):
                continue
            t = UploadTask(d["path"], acc, d.get("caption", ""), d.get("title", ""), d.get("description", ""), d.get("tags"))
            t.at = float(d.get("at") or 0)
            t.sid = int(d.get("sid") or 0)
            self.tasks.append(t)
            n += 1
        if n:
            self.log(f"[публикации] из прошлого запуска в очереди: {n}")

    def _save(self):
        rows = [{"path": t.path, "open_id": t.open_id, "caption": t.caption, "title": t.title,
                 "description": t.description, "tags": t.tags, "at": t.at, "sid": t.sid}
                for t in self.tasks if t.state in (QUEUED, WAITING)]
        sig = json.dumps(rows, ensure_ascii=False, sort_keys=True)
        if sig == self._saved_sig:
            return
        try:
            tmp = self._qpath() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(sig)
            os.replace(tmp, self._qpath())
            self._saved_sig = sig
        except OSError:
            pass

    # -------------------------------------------------------------- календарь
    def schedule(self, t: UploadTask, at: float):
        with self.lock:
            if t.state in (QUEUED, WAITING) and t.thread is None:
                t.at = max(0.0, float(at or 0))
                return True
        return False

    def plan(self, tasks, start: float, interval_min: float, slots):
        """Раздать ролики по времени начиная со start: у каждого аккаунта — через интервал или по слотам."""
        cur = {}
        for t in tasks:
            c = cur.get(t.open_id, start)
            at = next_slot(c, slots) if slots else c
            t.at = at
            cur[t.open_id] = at + max(1.0, float(interval_min)) * 60

    # -------------------------------------------------------------- постановка
    def add(self, path, account: tiktok.Account, caption, title="", description="", tags=None):
        t = UploadTask(path, account, caption, title, description, tags)
        with self.lock:
            self.tasks.append(t)
        return t

    def enqueue_files(self, files, accounts, distribution, template, tags, total=None, title=None, yt=None, sid=0):
        """distribution: 'round' — по очереди на аккаунты, 'all' — каждый ролик во все.
        Раздача идёт отдельно внутри каждой площадки: ролик уходит и в TikTok, и на канал Shorts.
        yt — шаблоны YouTube: {"title": ..., "description": ..., "tags": ...}."""
        if not accounts:
            raise tiktok.TikTokError("Нет включённых аккаунтов TikTok или каналов YouTube")
        yt = yt or {}
        files = list(files)
        total = total or len(files)
        groups = {}
        for a in accounts:
            groups.setdefault(a.platform, []).append(a)
        added = []
        for f in files:
            f_title, part = title_part_from_file(f)
            f_title = title or f_title
            for platform, accs in groups.items():
                if distribution == "all":
                    targets = accs
                else:
                    k = self._rr_by.get(platform, 0)
                    targets = [accs[k % len(accs)]]
                    self._rr_by[platform] = k + 1
                for acc in targets:
                    if platform == "youtube":
                        head, desc, tg = youtube.build_texts(
                            yt.get("title", "{title} — часть {part}"), yt.get("description", "{title}"),
                            f_title, part, total, yt.get("tags", tags), acc.extra_tags)
                        added.append(self.add(f, acc, head, head, desc, tg))
                        added[-1].sid = sid
                    else:
                        cap = tiktok.build_caption(template, f_title, part, total, tags, acc.extra_tags)
                        added.append(self.add(f, acc, cap))
                        added[-1].sid = sid
        return added

    # -------------------------------------------------------------- управление
    def cancel(self, t: UploadTask):
        t.cancel_event.set()
        with self.lock:
            if t.state in (QUEUED, WAITING) and t.thread is None:
                t.state = CANCELLED

    def retry(self, t: UploadTask):
        with self.lock:
            if t.state in (FAILED, CANCELLED) and t in self.tasks:
                acc = self.store.get(t.open_id)
                if acc:
                    n = UploadTask(t.path, acc, t.caption, t.title, t.description, t.tags)
                    n.sid = t.sid
                    n.at = t.at if t.at > time.time() else 0.0
                    self.tasks[self.tasks.index(t)] = n

    def remove(self, t: UploadTask):
        with self.lock:
            if t.finished and t in self.tasks:
                self.tasks.remove(t)

    def clear_finished(self):
        with self.lock:
            self.tasks = [t for t in self.tasks if not t.finished]

    # -------------------------------------------------------------- работа
    def _scheduler(self):
        while True:
            try:
                self._tick()
            except Exception as e:  # noqa: BLE001
                self.log(f"[TikTok] планировщик: {e}")
            time.sleep(1)

    def _tick(self):
        now = time.time()
        cfg = self.creds()
        slots = parse_slots(cfg.get("slots", "")) if cfg.get("schedule") == "slots" else []
        with self.lock:
            busy = {t.open_id for t in self.tasks if t.state == RUNNING}
            for t in self.tasks:
                if t.state not in (QUEUED, WAITING) or t.thread is not None:
                    continue
                if t.at > now:   # своё время из календаря — ждёт его, остальным не мешает
                    t.state = WAITING
                    same_day = time.localtime(t.at).tm_yday == time.localtime(now).tm_yday
                    t.detail = "Запланировано на " + time.strftime("%H:%M" if same_day else "%d.%m %H:%M", time.localtime(t.at))
                    continue
                if t.open_id in busy:
                    continue
                busy.add(t.open_id)  # дальше по этому аккаунту — только после текущего
                allowed = 0 if t.at else self.next_allowed.get(t.open_id, 0)
                if slots and allowed == 0:
                    # по расписанию: первый ролик аккаунта ждёт ближайшего слота
                    allowed = self.next_allowed[t.open_id] = next_slot(now - 30, slots)
                if now < allowed:
                    t.state = WAITING
                    same_day = time.localtime(allowed).tm_yday == time.localtime(now).tm_yday
                    t.detail = "Публикация в " + time.strftime("%H:%M" if same_day else "%d.%m %H:%M",
                                                               time.localtime(allowed))
                    continue
                t.state = RUNNING
                t.thread = threading.Thread(target=self._run, args=(t,), daemon=True)
                t.thread.start()
            self._estimate(now, cfg, slots)
            self._save()

    def _estimate(self, now, cfg, slots):
        """Примерное время выхода каждого ролика в очереди — для календаря."""
        step = max(0.0, float(cfg.get("interval") or 0)) * 60
        cur = {}
        for t in self.tasks:
            if t.state == RUNNING:
                t.eta = now
                cur[t.open_id] = max(cur.get(t.open_id, 0), now + step)
        for t in self.tasks:
            if t.state not in (QUEUED, WAITING):
                continue
            if t.at:
                t.eta = max(t.at, now)
                continue
            c = max(now, cur.get(t.open_id, 0), self.next_allowed.get(t.open_id, 0))
            t.eta = next_slot(c, slots) if slots else c
            cur[t.open_id] = t.eta + max(step, 60)

    def _run_youtube(self, t: UploadTask, acc, cfg):
        t.detail = "Проверка входа…"
        if youtube.refresh_if_needed(acc, cfg.get("yt_id", ""), cfg.get("yt_secret", "")):
            self.store.save()
        t.detail = "Проверка ролика…"
        problem = check_for_upload(t.path, youtube.SHORTS_MAX_SEC)
        if problem:
            raise youtube.YouTubeError(f"Ролик не подходит для Shorts: {problem}")

        def prog(frac):
            t.progress = frac
            t.detail = f"Загрузка {frac * 100:.0f}%"

        vid = youtube.upload_video(acc, t.path, t.title or t.caption, t.description, t.tags, prog, t.cancel_event)
        t.publish_id = vid
        t.url = f"https://youtube.com/shorts/{vid}"
        t.progress = 1.0
        t.state = DONE
        t.detail = {"public": "Опубликовано", "unlisted": "Загружено (по ссылке)",
                    "private": "Загружено (только мне)"}.get(acc.privacy, "Загружено") + " · " + t.url
        self.log(f"[YouTube] {acc.title}: {os.path.basename(t.path)} — {t.detail}")
        log_publication(t, acc, t.detail)

    def _run(self, t: UploadTask):
        cfg = self.creds()
        key, secret = cfg["key"], cfg["secret"]
        acc = self.store.get(t.open_id)
        try:
            if acc is None:
                raise tiktok.TikTokError("Аккаунт отключён в программе")
            if not os.path.exists(t.path):
                raise tiktok.TikTokError("Файл ролика не найден")
            if t.platform == "youtube":
                self._run_youtube(t, acc, cfg)
                return
            t.detail = "Проверка входа…"
            if tiktok.refresh_if_needed(acc, key, secret):
                self.store.save()
            t.detail = "Проверка ролика…"
            max_sec = None
            try:
                max_sec = int(tiktok.creator_info(acc).get("max_video_post_duration_sec") or 0) or None
            except tiktok.TikTokError:
                pass
            problem = check_for_upload(t.path, max_sec)
            if problem:
                raise tiktok.TikTokError(f"Ролик не прошёл проверку: {problem}")
            t.detail = "Загрузка…"

            def prog(frac):
                t.progress = frac * 0.9
                t.detail = f"Загрузка {frac * 100:.0f}%"

            pid = tiktok.upload_video(acc, t.path, t.caption, prog, t.cancel_event)
            t.publish_id = pid
            t.detail = "TikTok обрабатывает…"
            st = tiktok.wait_status(acc, pid, t.cancel_event,
                                    on_status=lambda s: setattr(t, "detail", f"Статус: {s}"))
            if t.cancel_event.is_set():
                t.state = CANCELLED
                t.detail = "Отменено (TikTok мог успеть получить ролик)"
            else:
                t.progress = 1.0
                t.state = DONE
                t.detail = {"PUBLISH_COMPLETE": "Опубликовано",
                            "SEND_TO_USER_INBOX": "Во входящих TikTok — опубликуйте в приложении"}.get(st, st)
                self.log(f"[TikTok] {acc.title}: {os.path.basename(t.path)} — {t.detail}")
                log_publication(t, acc, t.detail)
        except Exception as e:  # noqa: BLE001
            if t.cancel_event.is_set():
                t.state = CANCELLED
                t.detail = ""
            else:
                t.state = FAILED
                t.error = str(e)
                t.detail = str(e).splitlines()[0][:150]
                self.log(f"[{'YouTube' if t.platform == 'youtube' else 'TikTok'}] {t.account_title}: ошибка — {e}")
        finally:
            with self.lock:
                if t.state == DONE:
                    now = time.time()
                    t.done_at = now
                    self.history = [h for h in self.history if h[1] > now - 86400] + [(t.sid, now)]
                    if cfg.get("schedule") == "slots" and parse_slots(cfg.get("slots", "")):
                        self.next_allowed[t.open_id] = next_slot(time.time() + 60, parse_slots(cfg["slots"]))
                    else:
                        self.next_allowed[t.open_id] = time.time() + max(0, float(cfg["interval"])) * 60
