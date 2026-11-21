"""Очередь публикаций в TikTok: аккаунты работают параллельно, внутри аккаунта — по одному
ролику с паузой между публикациями."""
from __future__ import annotations

import itertools
import os
import re
import threading
import time

from . import tiktok

_ids = itertools.count(1)

QUEUED, WAITING, RUNNING, DONE, FAILED, CANCELLED = (
    "В очереди", "Ждёт паузу", "Загрузка", "Готово", "Ошибка", "Отменено")

_PART_RE = re.compile(r"^(?P<title>.*?)\s*-\s*часть\s*(?P<n>\d+)$", re.IGNORECASE)


def title_part_from_file(path: str):
    stem = os.path.splitext(os.path.basename(path))[0]
    m = _PART_RE.match(stem)
    if m:
        return m.group("title").strip(), int(m.group("n"))
    return stem, 1


class UploadTask:
    def __init__(self, path, account: tiktok.Account, caption):
        self.id = next(_ids)
        self.path = path
        self.open_id = account.open_id
        self.account_title = account.title
        self.caption = caption
        self.state = QUEUED
        self.detail = ""
        self.progress = 0.0
        self.error = ""
        self.cancel_event = threading.Event()
        self.thread = None

    @property
    def finished(self):
        return self.state in (DONE, FAILED, CANCELLED)


class UploadManager:
    def __init__(self, store: tiktok.AccountStore, creds, log=print):
        """creds() -> (client_key, client_secret, interval_minutes)"""
        self.store = store
        self.creds = creds
        self.log = log
        self.tasks: list[UploadTask] = []
        self.lock = threading.RLock()
        self.next_allowed: dict[str, float] = {}
        self._rr = 0
        threading.Thread(target=self._scheduler, daemon=True).start()

    # -------------------------------------------------------------- постановка
    def add(self, path, account: tiktok.Account, caption):
        t = UploadTask(path, account, caption)
        with self.lock:
            self.tasks.append(t)
        return t

    def enqueue_files(self, files, accounts, distribution, template, tags, total=None, title=None):
        """distribution: 'round' — по очереди на аккаунты, 'all' — каждый ролик во все."""
        if not accounts:
            raise tiktok.TikTokError("Нет включённых аккаунтов TikTok")
        files = list(files)
        total = total or len(files)
        added = []
        for f in files:
            f_title, part = title_part_from_file(f)
            f_title = title or f_title
            if distribution == "all":
                targets = accounts
            else:
                targets = [accounts[self._rr % len(accounts)]]
                self._rr += 1
            for acc in targets:
                cap = tiktok.build_caption(template, f_title, part, total, tags, acc.extra_tags)
                added.append(self.add(f, acc, cap))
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
                    n = UploadTask(t.path, acc, t.caption)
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
        with self.lock:
            busy = {t.open_id for t in self.tasks if t.state == RUNNING}
            for t in self.tasks:
                if t.state not in (QUEUED, WAITING) or t.thread is not None or t.open_id in busy:
                    continue
                busy.add(t.open_id)  # дальше по этому аккаунту — только после текущего
                allowed = self.next_allowed.get(t.open_id, 0)
                if now < allowed:
                    t.state = WAITING
                    t.detail = "Следующая публикация в " + time.strftime("%H:%M", time.localtime(allowed))
                    continue
                t.state = RUNNING
                t.thread = threading.Thread(target=self._run, args=(t,), daemon=True)
                t.thread.start()

    def _run(self, t: UploadTask):
        key, secret, interval_min = self.creds()
        acc = self.store.get(t.open_id)
        try:
            if acc is None:
                raise tiktok.TikTokError("Аккаунт отключён в программе")
            if not os.path.exists(t.path):
                raise tiktok.TikTokError("Файл ролика не найден")
            t.detail = "Проверка входа…"
            if tiktok.refresh_if_needed(acc, key, secret):
                self.store.save()
            t.detail = "Загрузка…"

            def prog(frac):
                t.progress = frac * 0.9
                t.detail = f"Загрузка {frac * 100:.0f}%"

            pid = tiktok.upload_video(acc, t.path, t.caption, prog, t.cancel_event)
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
        except Exception as e:  # noqa: BLE001
            if t.cancel_event.is_set():
                t.state = CANCELLED
                t.detail = ""
            else:
                t.state = FAILED
                t.error = str(e)
                t.detail = str(e).splitlines()[0][:150]
                self.log(f"[TikTok] {t.account_title}: ошибка — {e}")
        finally:
            with self.lock:
                if t.state == DONE:
                    self.next_allowed[t.open_id] = time.time() + max(0, float(interval_min)) * 60
