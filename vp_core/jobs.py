"""Очередь задач: каждая задача = одно видео (скачать -> нарезать -> собрать)."""
import copy
import itertools
import os
import re
import threading
import time

from .config import Settings, fmt_time
from .downloader import download
from .ffmpeg_utils import Cancelled, make_thumb, probe, run_ffmpeg
from .captions import Layout, build_ass
from .config import app_dir
from .fonts import fonts_dir
from .moments import loudness_per_second, pick_best, snap_to_speech
from .qc import check_clip
from .render import (FillerPicker, banner_timeline, banners_for_clip, build_clip_args, frame_layout, plan_segments,
                     shift_words)
from .transcribe import available as speech_available
from .transcribe import transcribe, words_in

_ids = itertools.count(1)
_YT_ID = re.compile(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})")

QUEUED, RUNNING, DONE, FAILED, CANCELLED = "В очереди", "В работе", "Готово", "Ошибка", "Отменено"

# насколько ярким должен быть момент (строгость 1–3): по чату и по звуку
CHAT_MIN = {1: 1.8, 2: 2.5, 3: 3.5}
AUDIO_MIN = {1: 0.35, 2: 0.7, 3: 1.1}


class NoMoments(Exception):
    """В записи нет достаточно ярких моментов — это не ошибка, просто нечего резать."""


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
    def __init__(self, source: str, settings: Settings, title: str = ""):
        self.id = next(_ids)
        self.source = source.strip()
        self.is_url = self.source.lower().startswith(("http://", "https://", "www.", "youtu"))
        m = _YT_ID.search(self.source) if self.is_url else None
        self.thumb = f"https://i.ytimg.com/vi/{m.group(1)}/mqdefault.jpg" if m else ""
        self.duration = 0.0
        self.phase = ""  # download | probe | speech | cut
        self.settings = copy.deepcopy(settings)
        self.fixed_title = title.strip()
        self.title = self.fixed_title or (self.source if self.is_url else os.path.basename(self.source))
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
        self.clip_chat = []  # для хайлайтов стрима: сообщения чата в каждом моменте (для ИИ-подписи)

    @property
    def finished(self):
        return self.state in (DONE, FAILED, CANCELLED)

    # ------------------------------------------------------------------ хайлайты стрима
    def _stream(self, log, src_dir):
        """Найти моменты стрима (по чату или звуку) и скачать только их.
        Возвращает [(файл, начало, длина)] и список временных файлов для удаления."""
        from . import stream as st

        s = self.settings
        temp = []
        self.phase = "chat"
        local = not self.is_url
        url = None
        if local:
            path = self.source
            self.title = self.fixed_title or os.path.splitext(os.path.basename(path))[0]
            dur = probe(path)["duration"]
            info = {}
            if not self.thumb:
                self.thumb = make_thumb(path, min(dur / 2, 5))
        else:
            url = self.source if "://" in self.source else "https://" + self.source
            self.detail = "Открываю стрим…"
            info = st.fetch_info(url)
            self.title = info.get("title") or self.title
            if not s.ctx_streamer:
                s.ctx_streamer = info.get("uploader") or info.get("channel") or ""
            if not s.ctx_title:
                s.ctx_title = info.get("title") or ""
            dur = float(info.get("duration") or 0) or st.url_duration(info)
            if not self.thumb and info.get("thumbnail"):
                self.thumb = info["thumbnail"]
            if dur <= 0:
                raise RuntimeError("Не удалось узнать длину записи стрима")
        self.duration = dur
        L = max(5.0, float(s.seg_seconds))
        n = max(1, int(s.parts))
        start, end = max(0.0, s.skip_start), dur - max(0.0, s.skip_end)

        # 1) чат
        messages, chat_from = [], ""
        if s.stream_source in ("auto", "chat"):
            self.detail = "Собираю чат…"
            try:
                if s.stream_chat_file and os.path.isfile(s.stream_chat_file):
                    messages, chat_from = st.read_chat_file(s.stream_chat_file), "файл чата"
                elif url and "live_chat" in (info.get("subtitles") or {}):
                    tmp = st.tmpdir()
                    messages, chat_from = st.youtube_chat(url, info, tmp, self.cancel_event), "чат YouTube"
                elif url and str(info.get("extractor_key", "")).lower().startswith("twitch"):
                    def ch_prog(frac):
                        self.progress = 0.15 * frac
                        self.detail = f"Собираю чат Twitch {frac * 100:.0f}%"
                    messages, chat_from = st.twitch_chat(info.get("id", ""), dur, ch_prog, self.cancel_event), "чат Twitch"
            except Cancelled:
                raise
            except Exception as e:  # noqa: BLE001
                log(f"[{self.id}] Чат не получен: {e}")
                messages = []
            if messages:
                log(f"[{self.id}] {chat_from}: {len(messages)} сообщений")
            if s.stream_source == "chat" and not st.enough_chat(messages, dur):
                raise RuntimeError("Чат не найден или в нём слишком мало сообщений. Загрузите файл чата "
                                   "или выберите поиск «Авто» / «По звуку».")

        # 2) моменты
        if s.stream_ranges:
            # выбраны вручную во «Записях стримов» — ничего не ищем
            moments = [(max(0.0, float(r[0])), max(3.0, float(r[1])), f"выбрано: оценка {int(r[2]) if len(r) > 2 else '—'}")
                       for r in s.stream_ranges]
            moments = [(a, min(ln, dur - a), w) for a, ln, w in moments if a < dur - 1]
            how = "выбор вручную"
        elif messages and st.enough_chat(messages, dur):
            moments = st.pick_from_chat(messages, dur, n, L, delay=float(s.stream_chat_delay), start=start, end=end,
                                        min_score=CHAT_MIN.get(int(s.stream_strict), 0.0))
            how = chat_from
        else:
            self.detail = "Качаю звук стрима…"
            if local:
                apath = self.source
            else:
                def a_prog(frac):
                    self.progress = 0.15 * frac
                    self.detail = f"Качаю звук стрима {frac * 100:.0f}%"
                apath = st.download_audio(url, os.path.join(src_dir, "_звук"), a_prog, self.cancel_event)
                temp.append(apath)
            self.detail = "Ищу самые громкие моменты…"
            loud = loudness_per_second(apath, None, dur, self.cancel_event)
            moments = [(a, b, "звук: громко и резко") for a, b in
                       pick_best(loud, n, L, start=start, end=end, min_z=AUDIO_MIN.get(int(s.stream_strict)))]
            how = "звук"
        if not moments:
            if s.stream_strict:
                raise NoMoments()
            raise RuntimeError("Не нашлось подходящих моментов")
        for i, (a, ln, why) in enumerate(moments, 1):
            log(f"[{self.id}] Момент {i}: {fmt_time(a)}–{fmt_time(a + ln)} ({why})")
        dl = max(0.0, float(s.stream_chat_delay))
        self.clip_chat = [[t for x, t in messages if a <= x <= a + ln + dl] for a, ln, _w in moments]
        self.detail = f"Найдено моментов: {len(moments)} ({how})"

        # 3) скачать только эти куски
        items = []
        if local:
            items = [(self.source, a, ln) for a, ln, _w in moments]
        else:
            os.makedirs(src_dir, exist_ok=True)
            for i, (a, ln, _w) in enumerate(moments):
                if self.cancel_event.is_set():
                    raise Cancelled()

                def s_prog(frac, i=i):
                    self.progress = 0.15 + 0.15 * (i + frac) / len(moments)
                    self.detail = f"Качаю момент {i + 1}/{len(moments)}"
                base = os.path.join(src_dir, f"{safe_name(self.title, 40)} [момент {i + 1:02d}]")
                pad = 6.0 if s.snap_speech else 1.0   # запас, чтобы границу можно было сдвинуть на паузу в речи
                p = st.download_section(url, a - pad, a + ln + pad, base, s.max_height, s_prog, self.cancel_event)
                temp.append(p)
                d = probe(p)["duration"] if os.path.getsize(p) > 2048 else 0.0
                if d < 1.0:
                    raise RuntimeError(f"Момент {i + 1} скачался пустым. Сайт не отдаёт кусок записи — "
                                       "попробуйте ещё раз или обновите yt-dlp (перезапуск через «Запустить.bat»).")
                items.append((p, max(0.0, (d - ln) / 2), min(ln, d)))
        return items, temp

    # ------------------------------------------------------------------ вебка
    def _auto_cam(self, path, log):
        """Найти вебку в видео; стрим без отдельной вебки — ролик на весь кадр."""
        from . import camfind

        s = self.settings
        if not camfind.available():
            return
        self.detail = "Ищу вебку…"
        try:
            r = camfind.find_cam(path)
        except Exception as e:  # noqa: BLE001
            r = {"error": str(e)}
        if r.get("full"):
            s.layout = "full"
            self.warnings.append("Отдельной вебки нет (стример на весь кадр) — ролики сделаны на весь кадр")
            log(f"[{self.id}] Вебка: стример на весь кадр — раскладка «только видео»")
        elif r.get("rect"):
            s.cam_rect = list(r["rect"])
            x, y, w, h = r["rect"]
            log(f"[{self.id}] Вебка найдена: x {x:.0%}, y {y:.0%}, {w:.0%} × {h:.0%} кадра")
        else:
            self.warnings.append(f"Вебку не нашёл сам ({r.get('error', '')}) — взята область из настроек")
            log(f"[{self.id}] Вебка не найдена: {r.get('error', '')}")

    # ------------------------------------------------------------------ ИИ-подпись
    def _ai_hook(self, i, src, cs, cl, words_by, log):
        """Две строки подписи от ИИ или None (тогда берётся обычный текст заголовка)."""
        from .ai_caption import AIError, ai_keys, has_key, make_hook

        s = self.settings
        keys = ai_keys(s)
        if not has_key(s.ai_provider, keys):
            if i == 0:
                self.warnings.append("Подписи ИИ нет: не задан ключ (Надписи → Ключ)")
                log(f"[{self.id}] Подпись ИИ: не задан ключ {s.ai_provider} — ролики без подписи")
            return []
        self.detail = f"ИИ придумывает подпись {i + 1}"
        speech = " ".join(w for w, _a, _b in words_in(words_by.get(src, []), cs, cl))
        chat = self.clip_chat[i] if i < len(self.clip_chat) else []
        try:
            l1, l2 = make_hook(s.ai_provider, keys, s.ai_models, s.ai_name or s.ctx_streamer, s.ctx_title or self.title, s.ctx_game,
                               speech, chat, s.ai_hint)
        except AIError as e:
            self.warnings.append(f"Часть {i + 1:02d}: подпись ИИ не получилась — {e}")
            log(f"[{self.id}] Подпись ИИ: {e}")
            return []  # без подписи лучше, чем с названием файла записи
        log(f"[{self.id}] Подпись {i + 1}: {l1} / {l2}")
        return [l1, l2]

    # ------------------------------------------------------------------ основной ход
    def run(self, log):
        s = self.settings
        self.state = RUNNING
        downloaded = None
        temp_files = []
        try:
            src_dir = os.path.join(s.output_dir, "_исходники")
            if s.split_mode == "stream":
                items, temp_files = self._stream(log, src_dir)
                segs = [(cs, cl) for _p, cs, cl in items]
                srcs = [p for p, _a, _b in items]
                infos = {p: probe(p) for p in set(srcs)}
                if not self.thumb:
                    self.thumb = make_thumb(srcs[0], min(infos[srcs[0]]["duration"] / 2, 5))
                base_prog = 0.3
                rest = 0.7
            else:
                # 1. источник
                if self.is_url:
                    self.phase = "download"
                    self.detail = "Скачивание…"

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
                    self.title = self.fixed_title or os.path.splitext(os.path.basename(path))[0]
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
                srcs = [path] * len(segs)
                infos = {path: info}
            self.clips_total = len(segs)
            if s.layout in ("cam", "camover") and s.cam_auto:
                self._auto_cam(srcs[0], log)

            picker = None
            if s.filler_enabled and s.layout == "filler":
                picker = FillerPicker(s.filler_dir)
                if not len(picker):
                    raise RuntimeError(
                        "Включены сдвг-видео, но в выбранной папке нет видеофайлов. "
                        "Укажите папку или выключите эту опцию."
                    )

            # 3. речь → слова с таймкодами (для субтитров), отдельно для каждого исходного файла
            words_by = {}
            use_ai = bool(s.hook_enabled and s.ai_hook)
            snap = bool(s.snap_speech and s.split_mode in ("stream", "best") and speech_available())
            check_mat = bool(s.yt_no_mat and s.tt_auto and s.yt_active and speech_available())
            need_words = s.sub_enabled or (use_ai and speech_available()) or snap or check_mat
            if need_words and any(infos[p]["has_audio"] for p in infos):
                if not speech_available():
                    raise RuntimeError("Модуль распознавания речи не установлен (faster-whisper). "
                                       "Перезапустите через «Запустить.bat» или скачайте свежий SlopMaker.exe")
                self.phase = "speech"
                w = rest * 0.35
                files = [p for p in dict.fromkeys(srcs) if infos[p]["has_audio"]]
                for fi, p in enumerate(files):
                    def sp_prog(frac, fi=fi):
                        self.progress = base_prog + w * (fi + frac) / len(files)
                        self.detail = f"Распознаю речь {(fi + frac) / len(files) * 100:.0f}%"

                    def sp_status(msg):
                        self.detail = msg

                    self.detail = "Распознаю речь…"
                    ext = 6.0 if snap else 0.0
                    ranges = _merge([(max(0.0, cs - ext), cs + cl + ext) for (cs, cl), sp in zip(segs, srcs) if sp == p])
                    words_by[p] = transcribe(p, ranges, s.sub_model, s.sub_lang, s.sub_translate,
                                             sp_prog, sp_status, self.cancel_event)
                log(f"[{self.id}] Распознано слов: {sum(len(v) for v in words_by.values())}")
                base_prog += w
                rest -= w
                if snap:
                    # законченная мысль: границы — на паузах в речи, а не посреди фразы
                    segs = list(segs)
                    moved = 0
                    for k, ((cs, cl), p) in enumerate(zip(segs, srcs)):
                        ncs, ncl = snap_to_speech(words_by.get(p, []), cs, cl, 0.0, infos[p]["duration"])
                        if abs(ncs - cs) > 0.05 or abs(ncl - cl) > 0.05:
                            moved += 1
                        segs[k] = (ncs, ncl)
                    if moved:
                        log(f"[{self.id}] Границы по паузам в речи подвинуты у {moved} из {len(segs)} отрывков")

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
                src = srcs[i]
                info = infos[src]
                self.detail = f"Отрывок {i + 1}/{len(segs)}"
                filler = picker.pick(cl) if picker else None
                if picker and not filler:
                    raise RuntimeError("Ни один файл из папки сдвг-видео не удалось прочитать")
                out = os.path.join(self.out_dir, f"{short} - часть {i + 1:02d}.mp4")
                aspect = info["width"] / info["height"] if info.get("width") and info.get("height") else None
                bns, pauses, out_len = banner_timeline(banners_for_clip(cs, cl, s, i, info["duration"]), cl)
                ass_rel = None
                hook_lines = None
                if use_ai:
                    hook_lines = self._ai_hook(i, src, cs, cl, words_by, log)
                if need_ass:
                    W, H, main_top, main_h, seam, _f = frame_layout(s, bool(filler), aspect)
                    words = shift_words(words_in(words_by.get(src, []), cs, cl), pauses)
                    text = build_ass(s, Layout(W, H, main_top, main_h, seam), words, out_len,
                                     [(ls, ls + ld) for _b, ls, ld, _o in bns], self.title, i + 1, len(segs),
                                     hook_lines)
                    if text:
                        ass_rel = f"work/job{self.id}_{i + 1}.ass"
                        with open(os.path.join(app_dir(), ass_rel), "w", encoding="utf-8") as f:
                            f.write(text)
                args = build_clip_args(src, cs, cl, filler, bns, s, info["has_audio"], out, ass_rel, pauses, aspect)

                def clip_prog(frac, i=i):
                    self.progress = base_prog + span * (i + frac) / len(segs)

                try:
                    run_ffmpeg(args, out_len, clip_prog, self.cancel_event, cwd=app_dir())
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
                    for issue in check_clip(out, out_len):
                        self.warnings.append(f"Часть {i + 1:02d}: {issue}")
                if words_by and s.yt_no_mat:
                    from .profanity import has_mat, mark

                    bad = has_mat(words_in(words_by.get(src, []), cs, cl))
                    if bad:
                        mark(out)
                        self.warnings.append(f"Часть {i + 1:02d}: мат в речи ({len(bad)}) — на YouTube не пойдёт")
                self.clips_done = i + 1
                self.files.append(out)

            self.progress = 1.0
            self.state = DONE
            self.detail = f"{self.clips_total} отрывков" + (f" · предупреждений: {len(self.warnings)}" if self.warnings else "")
            log(f"[{self.id}] Готово: {self.out_dir}")
        except NoMoments:
            self.progress = 1.0
            self.state = DONE
            self.detail = "Ярких моментов не нашлось — роликов нет"
            log(f"[{self.id}] {self.title}: ярких моментов не нашлось")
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
            # куски стрима и его звук — временные: ролики уже готовы
            if not s.keep_source:
                for p in temp_files:
                    try:
                        os.remove(p)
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

    def add(self, source: str, settings: Settings, title: str = "") -> Job:
        job = Job(source, settings, title)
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
            new = Job(job.source, job.settings, job.fixed_title)
            self.jobs[self.jobs.index(job)] = new
        self.pump()
        return new

    def active_count(self):
        return sum(1 for j in self.jobs if j.state == RUNNING)
