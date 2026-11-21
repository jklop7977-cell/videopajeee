"""Очередь задач: каждая задача = одно видео (скачать -> нарезать -> собрать)."""
import copy
import itertools
import os
import re
import threading
import time

from .config import Settings
from .downloader import download
from .ffmpeg_utils import Cancelled, make_thumb, probe, run_ffmpeg
from .render import FillerPicker, banners_for_clip, build_clip_args, plan_segments

_ids = itertools.count(1)
_YT_ID = re.compile(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})")

QUEUED, RUNNING, DONE, FAILED, CANCELLED = "В очереди", "В работе", "Готово", "Ошибка", "Отменено"


def safe_name(name: str, limit: int = 60) -> str:
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:limit].rstrip(" .") or "video"


def unique_dir(base: str) -> str:
    """Создаёт папку с уникальным именем (атомарно, без гонок между задачами)."""
    os.makedirs(os.path.dirname(base) or ".", exist_ok=True)
    for i in range(1, 1000):
        p = base if i == 1 else f"{base} ({i})"
        try:
            os.mkdir(p)
            return p
        except FileExistsError:
            continue
    p = f"{base} ({int(time.time() * 1000)})"
    os.makedirs(p, exist_ok=True)
    return p


class Job:
    def __init__(self, source: str, settings: Settings):
        self.id = next(_ids)
        self.source = source.strip()
        self.is_url = self.source.lower().startswith(("http://", "https://", "www.", "youtu"))
        m = _YT_ID.search(self.source) if self.is_url else None
        self.thumb = f"https://i.ytimg.com/vi/{m.group(1)}/mqdefault.jpg" if m else ""
        self.duration = 0.0
        self.phase = ""  # download | probe | cut
        self.settings = copy.deepcopy(settings)
        self.title = self.source if self.is_url else os.path.basename(self.source)
        self.state = QUEUED
        self.detail = ""
        self.progress = 0.0
        self.clips_done = 0
        self.clips_total = 0
        self.out_dir = ""
        self.files = []
        self.error = ""
        self.cancel_event = threading.Event()
        self.thread = None

    @property
    def finished(self):
        return self.state in (DONE, FAILED, CANCELLED)

    def run(self, log):
        s = self.settings
        self.state = RUNNING
        downloaded = None
        try:
            # 1. источник
            if self.is_url:
                self.phase = "download"
                self.detail = "Скачивание…"
                src_dir = os.path.join(s.output_dir, "_исходники")

                def dl_prog(frac, _fmt=""):
                    self.progress = frac * 0.3
                    self.detail = f"Скачивание {frac * 100:.0f}%"

                url = self.source if "://" in self.source else "https://" + self.source
                path, title = download(url, src_dir, s.max_height, dl_prog, self.cancel_event)
                downloaded = path
                self.title = title
                log(f"[{self.id}] Скачано: {title}")
                base_prog = 0.3
            else:
                path = self.source
                self.title = os.path.splitext(os.path.basename(path))[0]
                base_prog = 0.0

            # 2. анализ
            self.phase = "probe"
            self.detail = "Анализ…"
            info = probe(path)
            self.duration = info["duration"]
            if not self.thumb:
                self.thumb = make_thumb(path, min(info["duration"] * 0.2, 30))
            if not info["has_video"] or info["duration"] <= 0:
                raise RuntimeError("Не удалось прочитать видео (нет видеодорожки или длительности)")
            segs = plan_segments(info["duration"], s)
            self.clips_total = len(segs)

            picker = None
            if s.filler_enabled:
                picker = FillerPicker(s.filler_dir)
                if not len(picker):
                    raise RuntimeError(
                        "Включены сдвг-видео, но в выбранной папке нет видеофайлов. "
                        "Укажите папку или выключите эту опцию."
                    )

            self.out_dir = unique_dir(os.path.join(s.output_dir, safe_name(self.title)))
            short = safe_name(self.title, 40)

            # 3. отрывки
            self.phase = "cut"
            span = 1.0 - base_prog
            for i, (cs, cl) in enumerate(segs):
                if self.cancel_event.is_set():
                    raise Cancelled()
                self.detail = f"Отрывок {i + 1}/{len(segs)}"
                filler = picker.pick(cl) if picker else None
                if picker and not filler:
                    raise RuntimeError("Ни один файл из папки сдвг-видео не удалось прочитать")
                out = os.path.join(self.out_dir, f"{short} - часть {i + 1:02d}.mp4")
                args = build_clip_args(
                    path, cs, cl, filler, banners_for_clip(cs, cl, s), s, info["has_audio"], out
                )

                def clip_prog(frac, i=i):
                    self.progress = base_prog + span * (i + frac) / len(segs)

                try:
                    run_ffmpeg(args, cl, clip_prog, self.cancel_event)
                except Cancelled:
                    try:
                        os.remove(out)
                    except OSError:
                        pass
                    raise
                self.clips_done = i + 1
                self.files.append(out)

            self.progress = 1.0
            self.state = DONE
            self.detail = f"{self.clips_total} отрывков"
            log(f"[{self.id}] Готово: {self.out_dir}")
        except Cancelled:
            self.state = CANCELLED
            self.detail = ""
            log(f"[{self.id}] Отменено")
        except Exception as e:  # noqa: BLE001
            self.state = FAILED
            self.error = str(e) or type(e).__name__
            self.detail = self.error.splitlines()[0][:150]
            log(f"[{self.id}] Ошибка: {self.error}")
        finally:
            if downloaded and not s.keep_source and self.state == DONE:
                try:
                    os.remove(downloaded)
                except OSError:
                    pass


class JobManager:
    """Запускает до N задач одновременно, остальные ждут в очереди."""

    def __init__(self, log=print, parallel=2, on_done=None):
        self.on_done = on_done
        self.jobs = []
        self.parallel = max(1, int(parallel))
        self._lock = threading.RLock()
        self._log = log

    def add(self, source: str, settings: Settings) -> Job:
        job = Job(source, settings)
        with self._lock:
            self.jobs.append(job)
        self.pump()
        return job

    def set_parallel(self, n: int):
        self.parallel = max(1, int(n))
        self.pump()

    def pump(self):
        with self._lock:
            active = sum(1 for j in self.jobs if j.thread is not None and not j.finished)
            for j in self.jobs:
                if active >= self.parallel:
                    break
                if j.state == QUEUED and j.thread is None:
                    j.thread = threading.Thread(target=self._run, args=(j,), daemon=True)
                    j.thread.start()
                    active += 1

    def _run(self, job: Job):
        job.run(self._log)
        if job.state == DONE and self.on_done:
            try:
                self.on_done(job)
            except Exception as e:  # noqa: BLE001
                self._log(f"[{job.id}] {e}")
        self.pump()

    def cancel(self, job: Job):
        job.cancel_event.set()
        with self._lock:
            if job.state == QUEUED and job.thread is None:
                job.state = CANCELLED
        self.pump()

    def remove(self, job: Job):
        with self._lock:
            if job.finished and job in self.jobs:
                self.jobs.remove(job)

    def clear_finished(self):
        with self._lock:
            self.jobs = [j for j in self.jobs if not j.finished]

    def retry(self, job: Job):
        with self._lock:
            if job.state not in (FAILED, CANCELLED) or job not in self.jobs:
                return job
            new = Job(job.source, job.settings)
            self.jobs[self.jobs.index(job)] = new
        self.pump()
        return new

    def active_count(self):
        return sum(1 for j in self.jobs if j.state == RUNNING)
