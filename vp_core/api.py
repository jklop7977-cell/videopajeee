"""Мост между интерфейсом (HTML) и ядром: все действия, которые может вызвать окно."""
from __future__ import annotations

import copy
import os
import subprocess
import sys
import threading
import time
from dataclasses import asdict, fields

from . import tiktok
from .config import Banner, Settings, app_dir, banner_from_dict, fmt_time, load_settings, parse_time, save_settings
from .jobs import CANCELLED, DONE, FAILED, QUEUED, RUNNING, JobManager
from .monitor import Monitor, safe_dir
from .render import BANNER_EXT, IMAGE_EXT, VIDEO_EXT, FillerPicker, clip_count_preview, detect_key_color, parse_ranges
from .updater import Updater
from .uploads import UploadManager, title_part_from_file
from .uploads import CANCELLED as U_CANCELLED
from .uploads import DONE as U_DONE
from .uploads import FAILED as U_FAILED
from .uploads import RUNNING as U_RUNNING
from .uploads import WAITING as U_WAITING

THEMES = ("dark", "neon", "mint")
TIME_FIELDS = {"seg_seconds", "skip_start", "skip_end", "min_tail"}

_JOB_KEY = {QUEUED: "queued", DONE: "done", FAILED: "failed", CANCELLED: "cancelled"}
_PHASE = {"download": ("download", "Скачивание"), "probe": ("download", "Анализ"), "speech": ("speech", "Речь"),
          "cut": ("cut", "Нарезка"), "chat": ("download", "Стрим")}
PRESET_SKIP = {"mon_on", "mon_rights", "ai_key", "ai_keys", "ctx_streamer", "ctx_game", "ctx_title", "ctx_sid", "stream_ranges", "yt_active", "tt_client_key", "tt_client_secret", "tt_port", "theme", "yt_client_id", "yt_client_secret", "yt_port"}
_UP_KEY = {U_RUNNING: "upload", U_DONE: "done", U_FAILED: "failed", U_CANCELLED: "cancelled", U_WAITING: "wait"}


def open_path(path):
    if not path or not os.path.exists(path):
        return False
    try:
        if sys.platform == "win32":
            os.startfile(path)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except OSError:
        return False
    return True


def reveal_path(path):
    """Показать файл выделенным в Проводнике / Finder."""
    if not path or not os.path.exists(path):
        return False
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path)])
    except OSError:
        return False
    return True


def settings_to_dict(s: Settings) -> dict:
    d = asdict(s)
    d["banners"] = [asdict(b) if isinstance(b, Banner) else dict(b) for b in s.banners]
    return d


def settings_from_dict(d: dict, base: Settings) -> Settings:
    s = copy.deepcopy(base)
    for f in fields(Settings):
        if f.name not in d:
            continue
        v, cur = d[f.name], getattr(s, f.name)
        try:
            if f.name in TIME_FIELDS:
                v = parse_time(v)
            elif f.name == "banners":
                v = [_banner(b) for b in (v or [])]
            elif f.name == "texts":
                v = [_text_item(t) for t in (v or []) if isinstance(t, dict)]
            elif isinstance(cur, dict):
                v = dict(v or {})
            elif isinstance(cur, bool):
                v = bool(v)
            elif isinstance(cur, int):
                v = int(float(str(v).replace(",", ".")))
            elif isinstance(cur, float):
                v = float(str(v).replace(",", "."))
            else:
                v = "" if v is None else str(v)
        except (TypeError, ValueError):
            raise ValueError(_FIELD_NAMES.get(f.name, f.name) + ": непонятное значение") from None
        setattr(s, f.name, v)
    s.main_ratio = max(30, min(70, s.main_ratio))
    if s.main_format not in ("ratio", "source", "16:9", "4:3", "1:1", "4:5"):
        s.main_format = "ratio"
    s.parallel = max(1, min(16, s.parallel))
    s.mon_chunk_min = max(2.0, min(60.0, s.mon_chunk_min))
    s.mon_parts = max(1, min(10, s.mon_parts))
    s.mon_seconds = max(10.0, min(180.0, s.mon_seconds))
    s.mon_strict = max(1, min(3, s.mon_strict))
    s.mon_max_rec = max(1, min(30, s.mon_max_rec))
    s.mon_poll = max(30, min(600, s.mon_poll))
    s.stream_strict = max(0, min(3, s.stream_strict))
    if s.mon_height not in (360, 480, 720, 1080):
        s.mon_height = 720
    if s.mon_mode not in ("clips", "save"):
        s.mon_mode = "clips"
    if s.theme not in THEMES:
        s.theme = "dark"
    s.tt_interval = max(0.0, s.tt_interval)
    if s.split_mode in ("parts", "both") and s.parts < 1:
        raise ValueError("Количество частей должно быть от 1")
    if s.split_mode in ("length", "both", "ranges") and s.seg_seconds < 1:
        raise ValueError("Длительность отрывка — хотя бы 1 секунда")
    if s.split_mode == "ranges":
        parse_ranges(s.ranges)  # бросит понятную ошибку
    return s


def _text_item(t: dict) -> dict:
    st = str(t.get("start", 0)).strip()
    if not st.endswith("%"):
        parse_time(st)  # проверка формата
    return {"text": str(t.get("text", "")), "start": st or "0", "duration": parse_time(t.get("duration", 3)),
            "position": str(t.get("position", "top")), "size": int(float(t.get("size", 60))),
            "color": str(t.get("color", "#FFFFFF")), "box": bool(t.get("box", True)),
            "box_color": str(t.get("box_color", "#000000")), "font": str(t.get("font", ""))}


def _banner(d: dict) -> Banner:
    d = dict(d)
    st = str(d.get("start", 0)).strip()
    if st.endswith("%"):
        d["start_pct"] = max(0.0, min(100.0, float(st[:-1].replace(",", ".") or 0)))
        d["start"] = 0
    elif "start" in d:
        d["start_pct"] = -1.0
    b = banner_from_dict(d)
    b.path = str(b.path or "")
    b.start = parse_time(b.start)
    b.start_pct = float(b.start_pct)
    b.group = str(b.group or "").strip()
    b.duration = parse_time(b.duration)
    b.width_pct = int(float(b.width_pct))
    b.similarity = float(b.similarity)
    b.blend = float(b.blend)
    b.duck_level = int(float(b.duck_level))
    b.dim = max(0, min(95, int(float(b.dim or 0))))
    try:
        b.speed = max(0.25, min(4.0, float(str(b.speed).replace(",", ".") or 1)))
    except ValueError:
        b.speed = 1.0
    for k in ("chroma", "audio", "duck", "pause", "blur", "speed_fit"):
        setattr(b, k, bool(getattr(b, k)))
    return b


_FIELD_NAMES = {"seg_seconds": "Длительность отрывка", "parts": "Количество частей", "skip_start": "Пропуск в начале",
                "skip_end": "Пропуск в конце", "min_tail": "Короткий хвост", "parallel": "Одновременно",
                "tt_interval": "Пауза между постами", "tt_port": "Порт"}


class Api:
    """Методы без «_» вызываются из окна (pywebview js_api или локальный HTTP-мост)."""

    def __init__(self):
        self._window = None
        self._settings = load_settings()
        self._log_lines: list[str] = []
        self._log_lock = threading.Lock()
        self._manager = JobManager(log=self._log, parallel=self._settings.parallel, on_done=self._on_job_done)
        self._store = tiktok.AccountStore()
        self._uploads = UploadManager(self._store, self._tt_creds, log=self._log)
        self._updater = Updater(log=self._log)
        self._login: dict = {"state": "idle"}
        self._login_cancel = threading.Event()
        self.last_ping = 0.0
        self._monitor = Monitor(lambda: self._settings, self._manager.add, log=self._log, remove_job=self._manager.remove)
        if self._settings.mon_on and self._settings.mon_rights and self._monitor.streamers:
            self._monitor.start()
        self._monitor.watch()

    # ------------------------------------------------------------ служебное
    def _log(self, msg):
        with self._log_lock:
            self._log_lines.append(time.strftime("%H:%M:%S  ") + str(msg))
            if len(self._log_lines) > 2000:
                del self._log_lines[:500]

    def _tt_creds(self):
        s = self._settings
        return {"key": s.tt_client_key, "secret": s.tt_client_secret, "interval": s.tt_interval,
                "schedule": s.tt_schedule, "slots": s.tt_slots,
                "win": (s.tt_win_from, s.tt_win_to), "warm": (int(s.warm_days), int(s.warm_start), int(s.warm_full)),
                "yt_id": s.yt_client_id, "yt_secret": s.yt_client_secret}

    def _dialog(self, kind, title="", multiple=False, types=None, directory=""):
        """Системный диалог выбора файлов/папки: pywebview, а без окна — tkinter."""
        if self._window is not None:
            import webview

            fd = getattr(webview, "FileDialog", None)
            dtype = {"open": getattr(fd, "OPEN", None) if fd else None,
                     "folder": getattr(fd, "FOLDER", None) if fd else None}[kind]
            if dtype is None:
                dtype = webview.OPEN_DIALOG if kind == "open" else webview.FOLDER_DIALOG
            kw = {"allow_multiple": multiple, "directory": directory or ""}
            if types:
                kw["file_types"] = types
            res = self._window.create_file_dialog(dtype, **kw)
            if not res:
                return [] if multiple else ""
            res = list(res) if isinstance(res, (list, tuple)) else [res]
            return res if multiple else res[0]
        try:
            import tkinter as tk
            from tkinter import filedialog

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            if kind == "folder":
                r = filedialog.askdirectory(title=title, initialdir=directory or None)
            elif multiple:
                r = list(filedialog.askopenfilenames(title=title))
            else:
                r = filedialog.askopenfilename(title=title)
            root.destroy()
            return r or ([] if multiple else "")
        except Exception:  # noqa: BLE001
            return [] if multiple else ""

    @staticmethod
    def _types(label, exts):
        return (f"{label} ({';'.join('*' + e for e in sorted(exts))})", "Все файлы (*.*)")

    def _preview(self, s: Settings) -> str:
        if s.split_mode == "stream":
            secs = fmt_time(s.seg_seconds) if s.seg_seconds >= 60 else f"{s.seg_seconds:g} сек"
            src = {"auto": "по чату, а если его нет — по звуку", "chat": "только по чату",
                   "audio": "по звуку"}.get(s.stream_source, "")
            return (f"Найдёт {s.parts} самых ржачных моментов стрима по {secs} — {src}. "
                    "Скачает только эти куски, а не весь стрим.")
        if s.split_mode == "best":
            secs = fmt_time(s.seg_seconds) if s.seg_seconds >= 60 else f"{s.seg_seconds:g} сек"
            return (f"Найдёт {s.parts} самых громких и живых моментов по {secs}: крики, смех, реакции, "
                    "музыка. Ищет по звуку, на анализ уходит несколько секунд.")
        try:
            if s.split_mode == "ranges":
                rngs = parse_ranges(s.ranges)
                if not rngs:
                    return "Впишите таймкоды: каждая строка отдельный ролик, например 1:20 - 2:05"
                txt = ", ".join(f"{fmt_time(a)}–{fmt_time(b)}" for a, b in rngs[:4])
                more = f" и ещё {len(rngs) - 4}" if len(rngs) > 4 else ""
                extra = f" → после дорезки {clip_count_preview(10 ** 7, s)}" if s.ranges_split else ""
                return f"Кусков: {len(rngs)} · {txt}{more}{extra}"
            return "  ·  ".join(f"{m} мин → {clip_count_preview(m * 60, s)}" for m in (1, 10, 30))
        except ValueError as e:
            return str(e)

    def _on_job_done(self, job):
        s = job.settings
        if not s.tt_auto or not job.files:
            return
        accounts = self._store.enabled()
        if not accounts:
            self._log(f"[{job.id}] Автопубликация пропущена: нет включённых аккаунтов TikTok")
            return
        added = self._uploads.enqueue_files(job.files, accounts, s.tt_distribution, s.tt_caption,
                                            s.tt_hashtags, total=len(job.files), title=job.title, yt=self._yt_tpl(s),
                                            sid=s.ctx_sid, no_mat=s.yt_no_mat)
        self._log(f"[{job.id}] В очередь публикаций добавлено: {len(added)}")

    @staticmethod
    def _yt_tpl(s: Settings) -> dict:
        return {"title": s.yt_title, "description": s.yt_description, "tags": s.yt_tags}

    @staticmethod
    def _mode_label(s: Settings) -> str:
        secs = fmt_time(s.seg_seconds) if s.seg_seconds >= 60 else f"{s.seg_seconds:g} сек"
        return {"length": f"по {secs}", "parts": f"{s.parts} частей", "both": f"{s.parts} × {secs}",
                "ranges": "свои моменты", "best": f"{s.parts} лучших по {secs}",
                "stream": f"хайлайты стрима: {s.parts} × {secs}"}.get(s.split_mode, "") + (
            "" if s.split_mode == "ranges" or not (s.skip_start or s.skip_end) else
            f" · обрезка −{fmt_time(s.skip_start)} с начала, −{fmt_time(s.skip_end)} с конца")

    # ------------------------------------------------------------ настройки
    def init(self):
        from . import transcribe
        from .fonts import list_fonts

        return {"settings": settings_to_dict(self._settings), "preview": self._preview(self._settings),
                "fonts": list_fonts(), "speech": transcribe.available(), "models": transcribe.MODELS,
                "presets": self.presets_list(),
                "fillers": self.filler_count(self._settings.filler_dir), "redirect": tiktok.redirect_uri(self._settings.tt_port),
                "yt_redirect": f"http://127.0.0.1:{self._settings.yt_port}/",
                "platform": sys.platform}

    def save_settings(self, d):
        try:
            s = settings_from_dict(d or {}, self._settings)
        except ValueError as e:
            return {"ok": False, "error": str(e), "preview": str(e)}
        self._settings = s
        save_settings(s)
        self._manager.set_parallel(s.parallel)
        return {"ok": True, "preview": self._preview(s), "fillers": self.filler_count(s.filler_dir),
                "redirect": tiktok.redirect_uri(s.tt_port), "yt_redirect": f"http://127.0.0.1:{s.yt_port}/"}

    def filler_count(self, folder):
        if not folder or not os.path.isdir(folder):
            return -1
        return len(FillerPicker(folder))

    def pick_folder(self, current=""):
        return self._dialog("folder", "Выберите папку", directory=current or "")

    def pick_banner(self):
        p = self._dialog("open", "Выберите баннер (видео на зелёном фоне или картинку)",
                         types=self._types("Видео и картинки", BANNER_EXT))
        return self.banner_info(p) if p else None

    def banner_info(self, path):
        """Что за файл баннера: видео или картинка, длина, есть ли звук, цвет фона."""
        from .ffmpeg_utils import probe

        ext = os.path.splitext(path)[1].lower()
        info = {"path": path, "isVideo": ext not in IMAGE_EXT and ext != ".gif", "duration": 0.0,
                "hasAudio": False, "keyColor": "", "greenish": False}
        try:
            pr = probe(path)
            info["duration"] = round(pr["duration"], 2)
            info["hasAudio"] = pr["has_audio"]
        except Exception:  # noqa: BLE001
            pass
        if info["isVideo"]:
            c = detect_key_color(path)
            r, g, b = (int(c[i:i + 2], 16) for i in (1, 3, 5))
            info["keyColor"] = c
            info["greenish"] = (g > 90 and g > r * 1.4 and g > b * 1.2) or (b > 90 and b > r * 1.4 and b > g * 1.2)
        return info

    def banner_preview(self, d):
        """Кадр баннера с вырезанным фоном поверх шахматки — чтобы подобрать чувствительность."""
        import base64
        import subprocess
        import tempfile

        from .ffmpeg_utils import ffmpeg_path, popen_kwargs
        from .render import _despill_type, _key_hex

        b = _banner(d)
        if not os.path.isfile(b.path):
            return ""
        fd, out = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        chain = "[0:v]scale=480:-2,setsar=1"
        if b.chroma:
            key = _key_hex(b)
            chain += (f",format=yuva444p,chromakey={key}:{max(0.01, min(0.6, b.similarity)):.3f}:"
                      f"{max(0.0, min(0.5, b.blend)):.3f},format=rgba")
            sp = _despill_type(key)
            if sp:
                chain += f",despill=type={sp}"
        try:
            from .ffmpeg_utils import probe

            pr = probe(b.path)
            ph = max(60, min(720, int(round(480 * pr["height"] / pr["width"] / 2)) * 2)) if pr["width"] else 270
        except Exception:  # noqa: BLE001
            ph = 270
        fc = (f"{chain}[fg];color=c=0x3A3D45:s=480x{ph},format=rgba,"
              f"geq=r='if(eq(mod(floor(X/24)+floor(Y/24),2),0),58,40)':g='if(eq(mod(floor(X/24)+floor(Y/24),2),0),61,43)':"
              f"b='if(eq(mod(floor(X/24)+floor(Y/24),2),0),69,50)':a=255[bg];"
              f"[bg][fg]overlay=shortest=1:x=0:y=(H-h)/2")
        at = min(1.0, max(0.0, (self._safe_dur(b.path) or 2) / 3))
        try:
            subprocess.run([ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{at:.2f}", "-i", b.path,
                            "-filter_complex", fc, "-frames:v", "1", "-q:v", "4", out],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, **popen_kwargs())
            with open(out, "rb") as f:
                data = f.read()
            return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii") if data else ""
        except Exception:  # noqa: BLE001
            return ""
        finally:
            try:
                os.remove(out)
            except OSError:
                pass

    @staticmethod
    def _safe_dur(path):
        from .ffmpeg_utils import probe

        try:
            return probe(path)["duration"]
        except Exception:  # noqa: BLE001
            return 0

    def open_path(self, path):
        if path and not os.path.exists(path):
            try:
                os.makedirs(path, exist_ok=True)
            except OSError:
                return False
        return open_path(path)

    # ------------------------------------------------------------ нарезка
    def _validate(self, s: Settings):
        warnings = []
        if not s.output_dir:
            return "Укажите папку для сохранения (справа → Сохранение)", warnings
        if s.filler_enabled and s.layout == "filler":
            if not s.filler_dir or not os.path.isdir(s.filler_dir):
                return "Выберите папку со сдвг-видео (справа → Сдвг-видео) или выключите их", warnings
            if not len(FillerPicker(s.filler_dir)):
                return "В папке со сдвг-видео нет видеофайлов", warnings
        missing = [os.path.basename(b.path) or "без файла" for b in s.banner_objs() if not os.path.isfile(b.path)]
        if missing:
            warnings.append("Баннеры без файла пропущены: " + ", ".join(missing))
        if s.split_mode == "stream" and not s.stream_rights:
            return ("Режим «Хайлайты стрима»: отметьте, что автор разрешил нарезку его стримов "
                    "(галочка под кнопками режима)"), warnings
        if s.split_mode == "stream" and s.stream_chat_file and not os.path.isfile(s.stream_chat_file):
            return "Файл чата не найден — выберите его заново или уберите", warnings
        if s.hook_enabled and s.ai_hook:
            from .ai_caption import PROVIDERS, ai_keys, available, has_key
            if not available(s.ai_provider):
                return "ИИ-подписи: модуль anthropic не установлен — обновите SlopMaker", warnings
            if not has_key(s.ai_provider, ai_keys(s)):
                name = PROVIDERS.get(s.ai_provider, ("ИИ",))[0]
                warnings.append(f"ИИ-подписи: не задан ключ {name} (Надписи → Ключ) — подписей не будет")
        if s.tt_auto and not self._store.enabled():
            warnings.append("Автопубликация включена, но нет включённых аккаунтов TikTok")
        return None, warnings

    @staticmethod
    def _trim(trim):
        """{'start': '0:30', 'end': '1:00'} -> {'start': 30.0, 'end': 60.0}. Пустые поля пропускаются
        (тогда действуют общие настройки «Пропустить в начале/в конце»)."""
        out = {}
        for k, name in (("start", "начала"), ("end", "конца")):
            v = str((trim or {}).get(k, "") or "").strip()
            if not v:
                continue
            try:
                out[k] = parse_time(v)
            except ValueError:
                raise ValueError(f"Не понял время обрезки {name}: «{v}». Пишите так: 30, 1:30 или 1:02:03") from None
        return out

    @staticmethod
    def _with_trim(s: Settings, t: dict) -> Settings:
        if not t:
            return s
        s = copy.deepcopy(s)
        if "start" in t:
            s.skip_start = t["start"]
        if "end" in t:
            s.skip_end = t["end"]
        return s

    def _add(self, sources, trim=None):
        s = self._settings
        err, warnings = self._validate(s)
        if err:
            return {"ok": False, "error": err}
        try:
            t = self._trim(trim)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        for src in sources:
            self._manager.add(src, self._with_trim(s, t))
        return {"ok": True, "added": len(sources), "warnings": warnings}

    def job_trim(self, job_id, trim):
        """Нарезать это видео ещё раз с другой обрезкой начала и конца."""
        j = self._job(job_id)
        if not j:
            return {"ok": False, "error": "Видео не найдено в очереди"}
        if not j.finished:
            return {"ok": False, "error": "Дождитесь, пока видео доделается или отмените его"}
        try:
            t = self._trim(trim)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        # пустое поле = общая настройка «Пропустить…», а не обрезка прошлого запуска
        s = copy.deepcopy(j.settings)
        s.skip_start = t.get("start", self._settings.skip_start)
        s.skip_end = t.get("end", self._settings.skip_end)
        if j.duration and s.skip_start + s.skip_end >= j.duration - 1:
            return {"ok": False, "error": f"Обрезка больше самого видео (оно {fmt_time(j.duration)})"}
        self._manager.add(j.source, s, j.fixed_title)
        if j.state != DONE:
            self._manager.remove(j)
        return {"ok": True}

    def import_links(self):
        """Текст ссылок из .txt/.csv файла — для пакетной нарезки."""
        p = self._dialog("open", "Файл со ссылками (по одной на строку)",
                         types=("Текст (*.txt;*.csv)", "Все файлы (*.*)"))
        if not p:
            return ""
        for enc in ("utf-8-sig", "cp1251", "latin-1"):
            try:
                with open(p, "r", encoding=enc) as f:
                    return f.read()
            except (UnicodeDecodeError, OSError):
                continue
        return ""

    def pick_chat_file(self):
        """Файл чата стрима: TwitchDownloader JSON, YouTube live_chat.json или текст с таймкодами."""
        from .stream import read_chat_file

        p = self._dialog("open", "Файл чата стрима",
                         types=("Чат (*.json;*.txt;*.log;*.csv)", "Все файлы (*.*)"))
        if not p:
            return {"ok": False}
        try:
            n = len(read_chat_file(p))
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"Не получилось прочитать чат: {e}"}
        if not n:
            return {"ok": False, "error": "В файле не нашлось сообщений с таймкодами"}
        return {"ok": True, "path": p, "count": n}

    # ------------------------------------------------------------ шрифты
    def fonts_list(self):
        from .fonts import list_fonts

        return list_fonts()

    def add_font(self):
        from .fonts import add_font, list_fonts

        p = self._dialog("open", "Шрифт для субтитров", types=("Шрифты (*.ttf;*.otf)", "Все файлы (*.*)"))
        if not p:
            return {"ok": False, "error": ""}
        try:
            fam = add_font(p)
        except (ValueError, OSError) as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "family": fam, "fonts": list_fonts()}

    # ------------------------------------------------------------ пресеты
    def _presets_dir(self):
        from .config import app_dir

        d = os.path.join(app_dir(), "presets")
        os.makedirs(d, exist_ok=True)
        return d

    def presets_list(self):
        return sorted(os.path.splitext(n)[0] for n in os.listdir(self._presets_dir()) if n.endswith(".json"))

    def preset_save(self, name):
        import json
        import re as _re

        name = _re.sub(r'[\\/:*?"<>|]+', " ", str(name or "")).strip()[:60]
        if not name:
            return {"ok": False, "error": "Введите название пресета"}
        d = {k: v for k, v in settings_to_dict(self._settings).items() if k not in PRESET_SKIP}
        with open(os.path.join(self._presets_dir(), name + ".json"), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        return {"ok": True, "presets": self.presets_list(), "name": name}

    def preset_load(self, name):
        import json

        try:
            with open(os.path.join(self._presets_dir(), str(name) + ".json"), "r", encoding="utf-8") as f:
                d = json.load(f)
            s = settings_from_dict({k: v for k, v in d.items() if k not in PRESET_SKIP}, self._settings)
        except (OSError, ValueError) as e:
            return {"ok": False, "error": f"Не удалось загрузить пресет: {e}"}
        self._settings = s
        save_settings(s)
        self._manager.set_parallel(s.parallel)
        return {"ok": True, "settings": settings_to_dict(s), "preview": self._preview(s),
                "fillers": self.filler_count(s.filler_dir)}

    def preset_delete(self, name):
        try:
            os.remove(os.path.join(self._presets_dir(), str(name) + ".json"))
        except OSError:
            pass
        return self.presets_list()

    def add_sources(self, text, trim=None):
        sources = []
        for ln in (x.strip().strip('"') for x in str(text or "").splitlines()):
            if not ln:
                continue
            if os.path.isfile(ln):
                sources.append(ln)
                continue
            for part in ln.split():
                if part.lower().startswith(("http", "www.", "youtu")) or os.path.isfile(part):
                    sources.append(part)
        if not sources:
            return {"ok": False, "error": "Вставьте ссылки на YouTube, по одной на строку"}
        return self._add(sources, trim)

    def pick_videos(self, trim=None):
        files = self._dialog("open", "Выберите видео", multiple=True, types=self._types("Видео", VIDEO_EXT))
        if not files:
            return {"ok": False, "error": ""}
        return self._add(files, trim)

    def _job(self, job_id):
        return next((j for j in self._manager.jobs if j.id == int(job_id)), None)

    def job_action(self, job_id, action):
        j = self._job(job_id)
        if not j:
            return False
        if action == "cancel":
            self._manager.cancel(j)
        elif action == "retry":
            self._manager.retry(j)
        elif action == "remove":
            self._manager.remove(j)
        elif action == "open":
            return self.open_path(j.out_dir or self._settings.output_dir)
        elif action == "error":
            return j.error
        return True

    def clear_finished(self):
        self._manager.clear_finished()
        self._uploads.clear_finished()
        return True

    # ------------------------------------------------------------ состояние для окна
    def state(self, log_from=0):
        self.last_ping = time.time()
        self._settings.yt_active = any(a.platform == "youtube" and a.enabled for a in self._store.accounts)
        jobs = []
        for j in list(self._manager.jobs):
            if j.state == RUNNING:
                key, label = _PHASE.get(j.phase, ("download", "В работе"))
            else:
                key, label = _JOB_KEY.get(j.state, "queued"), j.state
            jobs.append({
                "id": j.id, "title": j.title, "key": key, "label": label, "detail": j.detail,
                "progress": round(j.progress, 4), "done": j.clips_done, "total": j.clips_total,
                "thumb": j.thumb, "duration": fmt_time(j.duration) if j.duration else "",
                "mode": self._mode_label(j.settings), "hasError": bool(j.error), "outDir": j.out_dir,
                "warnings": list(j.warnings), "stream": j.settings.split_mode == "stream",
            })
        ups = []
        for t in list(self._uploads.tasks):
            ups.append({"id": t.id, "file": os.path.basename(t.path), "account": t.account_title,
                        "platform": getattr(t, "platform", "tiktok"), "url": getattr(t, "url", ""),
                        "key": _UP_KEY.get(t.state, "queued"),
                        "label": "Запланировано" if t.state == U_WAITING and t.at > time.time() else t.state, "detail": t.detail,
                        "progress": round(t.progress, 4), "hasError": bool(t.error),
                        "at": t.at, "eta": t.eta, "caption": t.caption, "path": t.path, "sid": t.sid,
                        "doneAt": t.done_at})
        with self._log_lock:
            start = max(0, min(int(log_from or 0), len(self._log_lines)))
            lines, total = self._log_lines[start:], len(self._log_lines)
        return {"jobs": jobs, "uploads": ups, "log": lines, "logTotal": total,
                "accounts": self.tt_accounts(), "login": dict(self._login), "monitor": self._mon_view(), "update": self._updater.view()}

    # ------------------------------------------------------------ обновление
    def update_check(self):
        return self._updater.check()

    def update_apply(self):
        return self._updater.start()

    # ------------------------------------------------------------ записи стримов
    def vod_list(self, text):
        from . import vods

        try:
            login = vods.login_from(text)
            r = vods.list_vods(login)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}
        r.update(ok=True, login=login)
        return r

    def vod_analyze(self, vid, duration, length=45, delay=None):
        from . import vods

        old = getattr(self, "_vod", None)
        if old and old.state == "chat":
            old.cancel.set()
        a = vods.Analysis(vid, duration, length, self._settings.stream_chat_delay if delay is None else delay)
        self._vod = a
        threading.Thread(target=a.run, daemon=True).start()
        return a.view()

    def vod_state(self):
        a = getattr(self, "_vod", None)
        return a.view() if a else None

    def vod_rescore(self, length):
        a = getattr(self, "_vod", None)
        if not a or a.state != "done":
            return None
        a.rescore(max(5.0, min(180.0, float(length))))
        return a.view()

    def vod_cancel(self):
        a = getattr(self, "_vod", None)
        if a:
            a.cancel.set()
        return True

    def vod_cut(self, picks, title=""):
        """Нарезать выбранные моменты записи. picks — [[начало, длина, оценка], …]."""
        a = getattr(self, "_vod", None)
        if not a or a.state != "done":
            return {"ok": False, "error": "Сначала дождитесь разбора записи"}
        if not picks:
            return {"ok": False, "error": "Отметьте хотя бы один момент"}
        s = copy.deepcopy(self._settings)
        if not s.stream_rights:
            return {"ok": False, "error": "Подтвердите галочкой, что стример разрешил нарезать его эфиры"}
        from .stream import tmpdir

        s.split_mode = "stream"
        s.stream_source = "chat"
        s.stream_ranges = [[float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0] for p in picks]
        s.stream_chat_file = a.chat_file(os.path.join(tmpdir(), f"chat_{a.vid}.txt"))
        s.parts = len(picks)
        s.skip_start = s.skip_end = 0.0
        self._manager.add(f"https://www.twitch.tv/videos/{a.vid}", s, title or "")
        self._log(f"[записи] В очередь нарезки: {len(picks)} момент(ов) из записи {a.vid}")
        return {"ok": True, "added": len(picks)}

    def _mon_view(self):
        m = self._monitor.view()
        day = time.time() - 86400
        hist = [h for h in self._uploads.history if h[1] > day]
        tasks = list(self._uploads.tasks)
        for r in m["streamers"]:
            r["upPlan"] = sum(1 for t in tasks if t.sid == r["id"] and not t.finished)
            r["upFail"] = sum(1 for t in tasks if t.sid == r["id"] and t.state == U_FAILED)
            r["upDay"] = sum(1 for h in hist if h[0] == r["id"])
            r["inWork"] = sum(1 for st, job, *_ in self._monitor.jobs if st.id == r["id"] and not job.finished)
        m["upPlan"] = sum(1 for t in tasks if t.sid and not t.finished)
        m["upDay"] = sum(1 for h in hist if h[0])
        m["clipsDay"] = sum(r["clipsDay"] for r in m["streamers"])
        return m

    # ------------------------------------------------------------ стримеры
    def mon_add(self, text):
        added, bad = self._monitor.add(text)
        if not added and bad:
            return {"ok": False, "error": "Не понял: " + ", ".join(bad[:3]) + ". Пишите ник Twitch или ссылку на канал."}
        if not added:
            return {"ok": False, "error": "Эти стримеры уже в списке"}
        return {"ok": True, "added": len(added), "bad": bad}

    @staticmethod
    def open_url(url):
        import webbrowser

        if not str(url).startswith(("https://", "http://")):
            return False
        webbrowser.open(str(url))
        return True

    def mon_remove(self, sid):
        return self._monitor.remove(sid)

    def mon_enable(self, sid, on):
        return self._monitor.set_enabled(sid, on)

    def mon_flag(self, sid, key, on):
        """Переключатели в «Обзоре»: edit — монтировать моменты, pub — выкладывать их."""
        st = self._monitor.get(sid)
        if not st or key not in ("edit", "pub"):
            return False
        setattr(st, key, bool(on))
        self._monitor.save()
        return True

    def manual_post(self, path):
        """Ручная выкладка без API: открыть загрузку TikTok, показать файл и вернуть подпись для буфера."""
        if not path or not os.path.isfile(path):
            return {"ok": False, "error": "Файл ролика не найден — возможно, его перенесли или удалили"}
        s = self._settings
        title, part = title_part_from_file(path)
        try:
            from . import tiktok
            cap = tiktok.build_caption(s.tt_caption, title, part, part, s.tt_hashtags, "")
        except Exception:  # noqa: BLE001
            cap = title
        self.open_url("https://www.tiktok.com/tiktokstudio/upload")
        reveal_path(path)
        return {"ok": True, "caption": cap}

    def mon_move(self, sid, delta):
        self._monitor.move(sid, delta)
        return True

    def mon_start(self):
        s = self._settings
        if not s.mon_rights:
            return {"ok": False, "error": "Отметьте, что стримеры разрешили нарезать их эфиры"}
        if not self._monitor.streamers:
            return {"ok": False, "error": "Добавьте хотя бы одного стримера"}
        if s.mon_mode == "clips":
            chk = copy.deepcopy(s)
            chk.split_mode = "length"
            if s.mon_layout in ("cam", "camover", "full", "filler"):
                chk.layout = s.mon_layout
            if s.mon_ai:
                chk.hook_enabled = chk.ai_hook = True
            err, _w = self._validate(chk)
            if err:
                return {"ok": False, "error": err}
        self._monitor.start()
        s.mon_on = True
        save_settings(s)
        return {"ok": True}

    def mon_stop(self):
        threading.Thread(target=self._monitor.stop, daemon=True).start()
        self._settings.mon_on = False
        save_settings(self._settings)
        return {"ok": True}

    def mon_check(self):
        self._monitor.last_poll = 0
        for st in self._monitor.streamers:
            st.last_check = 0
        self._monitor._wake.set()
        return True

    def ai_test(self):
        """Пробная подпись по выдуманному отрывку — проверить ключ и провайдера."""
        from .ai_caption import AIError, ai_keys, make_hook

        s = self._settings
        try:
            l1, l2 = make_hook(s.ai_provider, ai_keys(s), s.ai_models, s.ai_name or "evelone2004",
                               "КАТКИ С ПАЦАНАМИ, ЗАХОДИ", "Counter-Strike",
                               "ахаха смотри он вообще не видит что я его вижу, симпл ну ты чего, ахаха",
                               ["KEKW", "ахахах вх", "СИМПЛ ЛОХ", "LUL", "ору", "он с читами KEKW"], s.ai_hint)
        except AIError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"Ошибка: {e}"}
        return {"ok": True, "text": f"{l1} / {l2}"}

    # ------------------------------------------------------------ область вебки
    @staticmethod
    def _grab_frame(path, at=None, width=960):
        """Кадр видео как data:image/jpeg (ширина до width)."""
        import base64

        from .ffmpeg_utils import ffmpeg_path, popen_kwargs, probe

        if at is None:
            try:
                d = probe(path)["duration"]
            except Exception:  # noqa: BLE001
                d = 0.0
            at = min(max(1.0, d * 0.3), 60.0) if d > 2 else 0.0
        for t in (at, 0.0):
            try:
                p = subprocess.run(
                    [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", path,
                     "-frames:v", "1", "-vf", f"scale='min({int(width)},iw)':-2", "-f", "image2", "-c:v", "mjpeg", "-q:v", "4",
                     "pipe:1"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=40, **popen_kwargs())
            except Exception:  # noqa: BLE001
                continue
            if p.stdout[:2] == b"\xff\xd8":
                return "data:image/jpeg;base64," + base64.b64encode(p.stdout).decode()
        return ""

    def cam_frame(self, sid=None, path=""):
        """Кадр, на котором пользователь выделяет вебку: из файла, из записи стримера или превью Twitch."""
        if path:
            img = self._grab_frame(path) if os.path.isfile(path) else ""
            return {"ok": bool(img), "img": img, "src": path, "error": "" if img else "Не получилось взять кадр из видео"}
        if sid is None:
            p = self._dialog("open", "Видео со стрима (чтобы найти вебку)", types=self._types("Видео", VIDEO_EXT))
            if not p:
                return {"ok": False, "error": ""}
            return self.cam_frame(path=p)
        st = self._monitor.get(sid)
        if not st:
            return {"ok": False, "error": "Стример не найден"}
        files = []
        for p in [st.last_frame] + ([os.path.join(st.rec_dir, n) for n in os.listdir(st.rec_dir)]
                                    if st.rec_dir and os.path.isdir(st.rec_dir) else []):
            if p and p.endswith(".ts") and os.path.isfile(p) and os.path.getsize(p) > 512 * 1024:
                files.append(p)
        for p in sorted(set(files), key=os.path.getmtime, reverse=True)[:2]:
            img = self._grab_frame(p, 1.0)
            if img:
                return {"ok": True, "img": img, "src": p}
        if st.kind == "twitch":
            import base64
            import urllib.request

            url = f"https://static-cdn.jtvnw.net/previews-ttv/live_user_{st.key}-1280x720.jpg?t={int(time.time())}"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=15) as r:  # noqa: S310
                    final, data = r.geturl(), r.read()
                if data[:2] == b"\xff\xd8" and "404" not in final:
                    import tempfile

                    src = os.path.join(tempfile.gettempdir(), f"slop_preview_{st.key}.jpg")
                    with open(src, "wb") as f:
                        f.write(data)
                    return {"ok": True, "img": "data:image/jpeg;base64," + base64.b64encode(data).decode(), "src": src}
            except Exception:  # noqa: BLE001
                pass
        return {"ok": False, "error": "Нет кадра: стример не в эфире и записей нет. Выберите видео с его стрима."}

    def cam_find(self, src):
        """Найти вебку на видео/кадре src: {rect, full, conf} или {error}."""
        from . import camfind

        if not src or not os.path.isfile(src):
            return {"error": "Нет видео для поиска"}
        try:
            return camfind.find_cam(src)
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}

    def mon_cam(self, sid, rect=None):
        st = self._monitor.get(sid)
        if not st:
            return False
        st.cam_auto = False
        st.full_cam = False
        if rect:
            try:
                st.cam = [round(max(0.0, min(1.0, float(v))), 4) for v in rect][:4]
            except (TypeError, ValueError):
                return False
        else:
            st.cam = None
            st.cam_tries = 0
        self._monitor.save()
        return True

    def mon_open(self, sid=None):
        s = self._settings
        if sid:
            st = self._monitor.get(sid)
            if not st:
                return False
            for p in (os.path.join(s.output_dir, "Стримеры", safe_dir(st.name)), st.rec_dir):
                if p and os.path.isdir(p):
                    return open_path(p)
            return False
        p = os.path.join(s.output_dir, "Стримеры")
        os.makedirs(p, exist_ok=True)
        return open_path(p)

    # ------------------------------------------------------------ TikTok
    def tt_accounts(self):
        out = []
        for a in self._store.accounts:
            d = asdict(a)
            for k in ("access_token", "refresh_token"):
                d.pop(k, None)
            d["title"] = a.title
            out.append(d)
        return out

    def tt_account_update(self, open_id, d):
        a = self._store.get(open_id)
        if not a:
            return False
        for k in ("enabled", "mode", "privacy", "extra_tags", "disable_comment", "disable_duet", "disable_stitch"):
            if k in d:
                setattr(a, k, type(getattr(a, k))(d[k]))
        self._store.save()
        return True

    def tt_account_remove(self, open_id):
        self._store.remove(open_id)
        return True

    def tt_account_check(self, open_id):
        a = self._store.get(open_id)
        if not a:
            return {"ok": False, "error": "Аккаунт не найден"}
        if a.platform == "youtube":
            from . import youtube

            try:
                c = self._tt_creds()
                if youtube.refresh_if_needed(a, c["yt_id"], c["yt_secret"]):
                    self._store.save()
                ch = youtube.channel_info(a)
                return {"ok": True, "username": ch.get("handle") or ch.get("title"), "privacy": ["public", "unlisted", "private"],
                        "maxSec": youtube.SHORTS_MAX_SEC}
            except Exception as e:  # noqa: BLE001
                return {"ok": False, "error": str(e)}
        try:
            c = self._tt_creds()
            key, secret = c["key"], c["secret"]
            if tiktok.refresh_if_needed(a, key, secret):
                self._store.save()
            ci = tiktok.creator_info(a)
            return {"ok": True, "username": ci.get("creator_username", ""),
                    "privacy": ci.get("privacy_level_options") or [],
                    "maxSec": ci.get("max_video_post_duration_sec")}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}

    def tt_login_start(self, platform="tiktok"):
        s = self._settings
        if platform == "youtube" and not (s.yt_client_id and s.yt_client_secret):
            return {"ok": False, "error": "Сначала укажите ключи Google (Client ID и Client secret) в «Ключи API»"}
        if platform != "youtube" and not (s.tt_client_key and s.tt_client_secret):
            return {"ok": False, "error": "Сначала укажите ключи API (Client key и Client secret)"}
        if self._login.get("state") == "waiting":
            return {"ok": True}
        self._login_cancel = threading.Event()
        self._login = {"state": "waiting"}
        cancel = self._login_cancel

        def work():
            try:
                if platform == "youtube":
                    from . import youtube

                    acc = youtube.login(s.yt_client_id, s.yt_client_secret, s.yt_port, cancel_event=cancel)
                else:
                    acc = tiktok.login(s.tt_client_key, s.tt_client_secret, s.tt_port, cancel_event=cancel,
                                         stats=bool(s.tt_stats))
                self._store.upsert(acc)
                self._log(f"[{'YouTube' if platform == 'youtube' else 'TikTok'}] Подключён: {acc.title}")
                self._login = {"state": "done", "title": acc.title}
            except Exception as e:  # noqa: BLE001
                self._login = {"state": "cancelled" if cancel.is_set() else "error", "error": str(e)}

        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def tt_login_cancel(self):
        self._login_cancel.set()
        return True

    def up_schedule(self, task_id, ts):
        """Календарь: поставить ролику своё время (ts — unix-время в секундах; 0 — обратно в общую очередь)."""
        t = next((x for x in self._uploads.tasks if x.id == int(task_id)), None)
        return bool(t) and self._uploads.schedule(t, float(ts or 0))

    def up_thumb(self, path):
        """Маленький кадр ролика для календаря (кэшируется)."""
        cache = self.__dict__.setdefault("_thumbs", {})
        if path not in cache:
            cache[path] = self._grab_frame(path, None, 180) if path and os.path.isfile(path) else ""
        return cache[path]

    def up_now(self, task_id):
        t = next((x for x in self._uploads.tasks if x.id == int(task_id)), None)
        return bool(t) and self._uploads.schedule(t, time.time())

    def tt_upload_files(self, start=0, files=None):
        """Выложить ролики: выбранные в диалоге или переданные списком (галерея). start — запланировать с этого времени."""
        accounts = self._store.enabled()
        if not accounts:
            return {"ok": False, "error": "Сначала подключите и включите хотя бы один аккаунт TikTok или канал YouTube"}
        if files:
            files = [f for f in files if os.path.isfile(f)]
        else:
            files = self._dialog("open", "Какие ролики выложить", multiple=True,
                                 types=self._types("Видео", VIDEO_EXT), directory=self._settings.output_dir)
        if not files:
            return {"ok": False, "error": ""}
        s = self._settings
        files = sorted(files, key=title_part_from_file)
        added = self._uploads.enqueue_files(files, accounts, s.tt_distribution, s.tt_caption, s.tt_hashtags,
                                            yt=self._yt_tpl(s), no_mat=s.yt_no_mat)
        if start and float(start) > time.time() - 60:
            from .uploads import parse_slots
            slots = parse_slots(s.tt_slots) if s.tt_schedule == "slots" else []
            smart = ((s.tt_win_from, s.tt_win_to), (int(s.warm_days), int(s.warm_start), int(s.warm_full))) if s.tt_schedule == "smart" else None
            self._uploads.plan(added, max(time.time(), float(start)), s.tt_interval, slots, smart)
            self._log(f"[TikTok] Запланировано публикаций: {len(added)} с {time.strftime('%d.%m %H:%M', time.localtime(float(start)))}")
            return {"ok": True, "added": len(added)}
        self._log(f"[TikTok] В очередь добавлено публикаций: {len(added)}")
        return {"ok": True, "added": len(added)}

    # ------------------------------------------------------------ галерея готовых роликов
    def _published(self):
        """{имя файла: (сколько раз выложен, последний раз)} из журнала публикаций."""
        import csv

        out = {}
        try:
            with open(os.path.join(app_dir(), "publications.csv"), "r", encoding="utf-8-sig") as f:
                for row in csv.reader(f, delimiter=";"):
                    if len(row) >= 5 and row[0] != "Дата" and not row[4].startswith("Ошибка"):
                        n, _last = out.get(row[2], (0, ""))
                        out[row[2]] = (n + 1, row[0])
        except OSError:
            pass
        return out

    def gallery(self, limit=300):
        """Готовые ролики из папки результатов, новые сверху."""
        from .profanity import is_marked

        root = self._settings.output_dir
        skip = {"_исходники", "_записи стримов", "work"}
        files = []
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d not in skip and not d.startswith(".")]
            for fn in fns:
                if fn.lower().endswith((".mp4", ".mov", ".webm")) and not fn.startswith("."):
                    p = os.path.join(dp, fn)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    files.append((st.st_mtime, st.st_size, p))
        files.sort(reverse=True)
        pub = self._published()
        queued = {t.path for t in self._uploads.tasks if not t.finished}
        out = []
        for mt, size, p in files[:int(limit)]:
            rel = os.path.relpath(os.path.dirname(p), root)
            n, last = pub.get(os.path.basename(p), (0, ""))
            out.append({"path": p, "name": os.path.splitext(os.path.basename(p))[0], "folder": "" if rel == "." else rel,
                        "mtime": mt, "mb": round(size / 1048576, 1), "published": n, "last": last,
                        "queued": p in queued, "mat": is_marked(p), "zalip": "_залипалки" in rel})
        return {"root": root, "items": out, "total": len(files)}

    def gallery_delete(self, paths):
        n = 0
        for p in paths or []:
            ap = os.path.abspath(p)
            # удаляем только ролики внутри папки результатов
            if ap.startswith(os.path.abspath(self._settings.output_dir) + os.sep) and os.path.isfile(ap):
                try:
                    os.remove(ap)
                    n += 1
                except OSError:
                    pass
        return n

    def gallery_open(self, path, reveal=False):
        return reveal_path(path) if reveal else open_path(path)

    def work_stats(self, days=14):
        """Сколько роликов сделано и выложено по дням (по папке результатов и журналу публикаций)."""
        import csv
        import datetime as dt

        today = dt.date.today()
        keys = [(today - dt.timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]
        made = dict.fromkeys(keys, 0)
        posted = dict.fromkeys(keys, 0)
        g = self.gallery(5000)
        for it in g["items"]:
            k = dt.date.fromtimestamp(it["mtime"]).isoformat()
            if k in made:
                made[k] += 1
        try:
            with open(os.path.join(app_dir(), "publications.csv"), "r", encoding="utf-8-sig") as f:
                for row in csv.reader(f, delimiter=";"):
                    if len(row) >= 5 and row[0] != "Дата" and not row[4].startswith("Ошибка"):
                        k = row[0][:10]
                        if k in posted:
                            posted[k] += 1
        except OSError:
            pass
        return {"days": keys, "made": [made[k] for k in keys], "posted": [posted[k] for k in keys],
                "total": g["total"], "published": sum(1 for it in g["items"] if it["published"])}

    def upload_action(self, task_id, action):
        t = next((x for x in self._uploads.tasks if x.id == int(task_id)), None)
        if not t:
            return False
        if action == "cancel":
            self._uploads.cancel(t)
        elif action == "retry":
            self._uploads.retry(t)
        elif action == "remove":
            self._uploads.remove(t)
        elif action == "error":
            if getattr(t, "platform", "") == "youtube":
                txt = f"Заголовок: {t.title}\n\nОписание:\n{t.description}"
                if t.url:
                    txt += f"\n\nСсылка: {t.url}"
            else:
                txt = f"Подпись: {t.caption}"
            return txt + (f"\n\nОшибка: {t.error}" if t.error else "")
        return True

    def tt_stats(self, open_id):
        """Последние ролики аккаунта со статистикой."""
        a = self._store.get(open_id)
        if not a:
            return {"ok": False, "error": "Аккаунт не найден"}
        if a.platform == "youtube":
            from . import youtube

            try:
                c = self._tt_creds()
                if youtube.refresh_if_needed(a, c["yt_id"], c["yt_secret"]):
                    self._store.save()
                vids = youtube.list_videos(a, 20)
            except Exception as e:  # noqa: BLE001
                return {"ok": False, "error": str(e)}
            rows = [{"title": v["title"], "date": ".".join(reversed(v["published"][:10].split("-"))),
                     "views": v["views"], "likes": v["likes"], "comments": v["comments"], "shares": "—",
                     "url": v["url"]} for v in vids]
            return {"ok": True, "rows": rows}
        try:
            c = self._tt_creds()
            if tiktok.refresh_if_needed(a, c["key"], c["secret"]):
                self._store.save()
            vids = tiktok.list_videos(a, 20)
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if "scope" in msg.lower() or "permission" in msg.lower() or "unauthorized" in msg.lower():
                msg += ". Для статистики нужен доступ video.list: добавьте его в приложении TikTok и переподключите аккаунт."
            return {"ok": False, "error": msg}
        rows = [{"title": v.get("title", ""), "date": time.strftime("%d.%m.%Y", time.localtime(v.get("create_time", 0))),
                 "views": v.get("view_count", 0), "likes": v.get("like_count", 0),
                 "comments": v.get("comment_count", 0), "shares": v.get("share_count", 0),
                 "url": v.get("share_url", "")} for v in vids]
        return {"ok": True, "rows": rows}

    def tt_stats_export(self, rows, account_title):
        """Сохранить статистику в CSV (открывается в Excel) рядом с роликами."""
        import csv

        d = self._settings.output_dir
        os.makedirs(d, exist_ok=True)
        safe = "".join(ch for ch in str(account_title) if ch.isalnum() or ch in " _-")[:40].strip() or "аккаунт"
        path = os.path.join(d, f"Статистика — {safe} — {time.strftime('%Y-%m-%d')}.csv")
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["Дата", "Название", "Просмотры", "Лайки", "Комментарии", "Репосты", "Ссылка"])
            for r in rows or []:
                w.writerow([r.get("date"), r.get("title"), r.get("views"), r.get("likes"), r.get("comments"),
                            r.get("shares"), r.get("url")])
        open_path(path)
        return path

    def open_publications_log(self):
        from .config import app_dir

        p = os.path.join(app_dir(), "publications.csv")
        if not os.path.exists(p):
            return False
        return open_path(p)

    # ------------------------------------------------------------ генератор залипалок
    def _zalip_folder(self):
        return os.path.join(self._settings.output_dir, "_залипалки")

    def zalip_info(self):
        from .zalip import count_videos

        d = self._zalip_folder()
        return {"folder": d, "count": count_videos(d)}

    def zalip_begin(self, opts):
        from .zalip import Writer

        o = opts or {}
        w = Writer(self._zalip_folder(), o.get("name", "Залипалка"), int(o.get("w", 1080)), int(o.get("h", 1080)),
                   int(o.get("fps", 30)))
        with self._log_lock:
            self._zalip = getattr(self, "_zalip", {})
            self._zalip[w.id] = w
        return w.id

    def _zw(self, wid):
        return getattr(self, "_zalip", {}).get(int(wid))

    def zalip_frames(self, wid, frames):
        w = self._zw(wid)
        if not w:
            return False
        w.write(frames)
        return True

    def zalip_end(self, wid, wav_b64=None):
        w = self._zw(wid)
        if not w:
            return {"ok": False, "error": "запись не найдена"}
        try:
            path = w.finish(wav_b64)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}
        finally:
            self._zalip.pop(int(wid), None)
        self._log(f"[Залипалки] Готово: {os.path.basename(path)}")
        return {"ok": True, "path": path, **self.zalip_info()}

    def zalip_cancel(self, wid):
        w = self._zw(wid)
        if w:
            w.cleanup()
            self._zalip.pop(int(wid), None)
        return True

    def zalip_use_as_filler(self):
        """Папка залипалок становится папкой сдвг-видео."""
        d = self._zalip_folder()
        os.makedirs(d, exist_ok=True)
        s = self._settings
        s.filler_dir = d
        s.filler_enabled = True
        save_settings(s)
        return {"settings": settings_to_dict(s), "fillers": self.filler_count(d)}

    def caption_example(self, template, tags):
        return tiktok.build_caption(template or "", "Название видео", 3, 12, tags or "")

    # ------------------------------------------------------------ выход
    def _busy(self):
        return self._monitor.running or any(j.state in (RUNNING, QUEUED) for j in self._manager.jobs) or \
            any(not t.finished for t in self._uploads.tasks)

    def _shutdown(self):
        self._monitor.stop(process_tail=False)
        self._monitor.close()
        for j in list(self._manager.jobs):
            if not j.finished:
                self._manager.cancel(j)
        for t in list(self._uploads.tasks):
            if not t.finished:
                self._uploads.cancel(t)
        self._login_cancel.set()
        deadline = time.time() + 5
        while time.time() < deadline and any(j.thread and j.thread.is_alive() for j in self._manager.jobs):
            time.sleep(0.1)
