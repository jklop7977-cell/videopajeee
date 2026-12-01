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
from .captions import Layout, build_ass
from .config import app_dir
from .fonts import fonts_dir
from .moments import loudness_per_second, pick_best
from .qc import check_clip
from .render import FillerPicker, banners_for_clip, build_clip_args, frame_layout, plan_segments
from .transcribe import available as speech_available
from .transcribe import transcribe, words_in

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


def _merge(ranges, pad=0.5):
    """Слить пересекающиеся куски (с небольшим запасом), чтобы не распознавать одно место дважды."""
    out = []
    for a, b in sorted(ranges):
        a = max(0.0, a - pad)
        b = b + pad
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


class Job:
    def __init__(self, source: str, settings: Settings):
        self.id = next(_ids)
        self.source = source.strip()
        self.is_url = self.source.lower().startswith(("http://", "https://", "www.", "youtu"))
        m = _YT_ID.search(self.source) if self.is_url else None
        self.thumb = f"https://i.ytimg.com/vi/{m.group(1)}/mqdefault.jpg" if m else ""
        self.duration = 0.0
        self.phase = ""  # download | probe | speech | cut
        self.settings = copy.deepcopy(settings)
        self.title = self.source if self.is_url else os.path.basename(self.source)
        self.state = QUEUED
        self.detail = ""
        self.progress = 0.0
        self.clips_done = 0
        self.clips_total = 0
        self.out_dir = ""
        self.files = []
        self.warnings = []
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
            rest = 1.0 - base_prog
            if s.split_mode == "best":
                if not info["has_audio"]:
                    raise RuntimeError("«Лучшие моменты» ищутся по звуку, а в этом видео его нет")
                self.detail = "Ищу лучшие моменты…"
                w = rest * 0.08

                def loud_prog(frac):
                    self.progress = base_prog + w * frac
                    self.detail = f"Ищу лучшие моменты {frac * 100:.0f}%"

                loud = loudness_per_second(path, loud_prog, info["duration"], self.cancel_event)
                end = info["duration"] - max(0.0, s.skip_end)
                segs = pick_best(loud, max(1, int(s.parts)), max(1.0, s.seg_seconds),
                                 start=max(0.0, s.skip_start), end=end)
                if not segs:
                    raise RuntimeError("Не нашлось подходящих моментов: видео короче, чем длина отрывка")
                base_prog += w
                rest -= w
            else:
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

            # 3. речь → слова с таймкодами (для субтитров)
            words = []
            if s.sub_enabled and info["has_audio"]:
                if not speech_available():
                    raise RuntimeError("Модуль распознавания речи не установлен (faster-whisper). "
                                       "Перезапустите через «Запустить.bat» или скачайте свежий SlopMaker.exe")
                self.phase = "speech"
                w = rest * 0.35

                def sp_prog(frac):
                    self.progress = base_prog + w * frac
                    self.detail = f"Распознаю речь {frac * 100:.0f}%"

                def sp_status(msg):
                    self.detail = msg

                self.detail = "Распознаю речь…"
                ranges = _merge([(cs, cs + cl) for cs, cl in segs])
                words = transcribe(path, ranges, s.sub_model, s.sub_lang, s.sub_translate,
                                   sp_prog, sp_status, self.cancel_event)
                log(f"[{self.id}] Распознано слов: {len(words)}")
                base_prog += w
                rest -= w

            self.out_dir = unique_dir(os.path.join(s.output_dir, safe_name(self.title)))
            short = safe_name(self.title, 40)
            need_ass = s.sub_enabled or s.hook_enabled or any(str(t.get("text", "")).strip() for t in s.texts or [])
            work = os.path.join(app_dir(), "work")
            if need_ass:
                fonts_dir()
                os.makedirs(work, exist_ok=True)

            # 4. отрывки
            self.phase = "cut"
            span = rest
            for i, (cs, cl) in enumerate(segs):
                if self.cancel_event.is_set():
                    raise Cancelled()
                self.detail = f"Отрывок {i + 1}/{len(segs)}"
                filler = picker.pick(cl) if picker else None
                if picker and not filler:
                    raise RuntimeError("Ни один файл из папки сдвг-видео не удалось прочитать")
                out = os.path.join(self.out_dir, f"{short} - часть {i + 1:02d}.mp4")
                bns = banners_for_clip(cs, cl, s, i, info["duration"])
                ass_rel = None
                if need_ass:
                    W, H, main_top, main_h, seam, _f = frame_layout(s, bool(filler))
                    text = build_ass(s, Layout(W, H, main_top, main_h, seam), words_in(words, cs, cl), cl,
                                     [(ls, ls + ld) for _b, ls, ld, _o in bns], self.title, i + 1, len(segs))
                    if text:
                        ass_rel = f"work/job{self.id}_{i + 1}.ass"
                        with open(os.path.join(app_dir(), ass_rel), "w", encoding="utf-8") as f:
                            f.write(text)
                args = build_clip_args(path, cs, cl, filler, bns, s, info["has_audio"], out, ass_rel)

                def clip_prog(frac, i=i):
                    self.progress = base_prog + span * (i + frac) / len(segs)

                try:
                    run_ffmpeg(args, cl, clip_prog, self.cancel_event, cwd=app_dir())
                except Cancelled:
                    try:
                        os.remove(out)
                    except OSError:
                        pass
                    raise
                finally:
                    if ass_rel:
                        try:
                            os.remove(os.path.join(app_dir(), ass_rel))
                        except OSError:
                            pass
                if s.qc_enabled:
                    self.detail = f"Проверяю часть {i + 1}"
                    for issue in check_clip(out, cl):
                        self.warnings.append(f"Часть {i + 1:02d}: {issue}")
                self.clips_done = i + 1
                self.files.append(out)

            self.progress = 1.0
            self.state = DONE
            self.detail = f"{self.clips_total} отрывков" + (f" · предупреждений: {len(self.warnings)}" if self.warnings else "")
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
