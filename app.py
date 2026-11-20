"""VideoPajeee — нарезка YouTube-видео на ролики для TikTok.

Запуск:  python app.py
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from vp_core.config import Banner, Settings, fmt_time, load_settings, parse_time, save_settings
from vp_core.jobs import CANCELLED, DONE, FAILED, QUEUED, RUNNING, JobManager
from vp_core.render import BANNER_EXT, VIDEO_EXT, FillerPicker, clip_count_preview, parse_ranges

APP_TITLE = "VideoPajeee — нарезка видео для TikTok"

SPLIT_MODES = [
    ("length", "Резать по длительности (каждый отрывок по X сек)"),
    ("parts", "Разделить на N равных частей"),
    ("both", "Сделать N отрывков по X сек"),
    ("ranges", "Вырезать свои моменты (с таймкода по таймкод)"),
]
FIT_MODES = [
    ("crop", "Обрезать края, заполнить всю область"),
    ("blur", "Видео целиком + размытый фон"),
    ("fit", "Видео целиком + чёрные полосы"),
]
POSITIONS = [
    ("seam", "На стыке видео (по центру кадра)"),
    ("top", "Сверху основного видео"),
    ("center", "По центру основного видео"),
    ("bottom", "Снизу основного видео"),
]
QUALITY = [(18, "Максимальное"), (20, "Высокое"), (23, "Среднее"), (26, "Экономное")]
PRESETS = [
    ("ultrafast", "Очень быстро (файлы больше)"),
    ("veryfast", "Быстро"),
    ("fast", "Средне"),
    ("medium", "Медленно (файлы меньше)"),
]
RESOLUTIONS = [((1080, 1920), "1080 × 1920 (TikTok, рекомендуется)"), ((720, 1280), "720 × 1280")]
HEIGHTS = [(720, "720p"), (1080, "1080p"), (1440, "1440p"), (2160, "4K")]


def open_path(path):
    if not path or not os.path.exists(path):
        return
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def label_of(pairs, key):
    return next((lbl for k, lbl in pairs if k == key), pairs[0][1])


def key_of(pairs, label):
    return next((k for k, lbl in pairs if lbl == label), pairs[0][0])


def bar(frac, width=12):
    n = int(round(frac * width))
    return "█" * n + "░" * (width - n) + f" {frac * 100:3.0f}%"


# =====================================================================
class BannerDialog(tk.Toplevel):
    def __init__(self, master, banner: Banner | None = None):
        super().__init__(master)
        self.title("Баннер")
        self.resizable(False, False)
        self.transient(master)
        self.result = None
        b = banner or Banner(path="")

        self.v_path = tk.StringVar(value=b.path)
        self.v_start = tk.StringVar(value=fmt_time(b.start))
        self.v_dur = tk.StringVar(value=f"{b.duration:g}")
        self.v_pos = tk.StringVar(value=label_of(POSITIONS, b.position))
        self.v_width = tk.IntVar(value=int(b.width_pct))

        f = ttk.Frame(self, padding=14)
        f.grid(sticky="nsew")
        ttk.Label(f, text="Файл (картинка PNG/JPG, GIF или видео):").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Entry(f, textvariable=self.v_path, width=52).grid(row=1, column=0, columnspan=2, sticky="we", pady=(2, 8))
        ttk.Button(f, text="Обзор…", command=self._browse).grid(row=1, column=2, padx=(6, 0), pady=(2, 8))

        ttk.Label(f, text="Показать с (мм:сс или секунды):").grid(row=2, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.v_start, width=12).grid(row=2, column=1, sticky="w", pady=3)
        ttk.Label(f, text="Сколько секунд показывать:").grid(row=3, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.v_dur, width=12).grid(row=3, column=1, sticky="w", pady=3)
        ttk.Label(f, text="Где показывать:").grid(row=4, column=0, sticky="w")
        ttk.Combobox(f, textvariable=self.v_pos, values=[l for _, l in POSITIONS], state="readonly",
                     width=36).grid(row=4, column=1, columnspan=2, sticky="w", pady=3)
        ttk.Label(f, text="Ширина баннера, % от кадра:").grid(row=5, column=0, sticky="w")
        wf = ttk.Frame(f)
        wf.grid(row=5, column=1, columnspan=2, sticky="w", pady=3)
        ttk.Scale(wf, from_=10, to=100, variable=self.v_width, length=200,
                  command=lambda _v: self.v_width.set(int(float(_v)))).pack(side="left")
        ttk.Label(wf, textvariable=self.v_width, width=4).pack(side="left", padx=6)

        bf = ttk.Frame(f)
        bf.grid(row=6, column=0, columnspan=3, sticky="e", pady=(12, 0))
        ttk.Button(bf, text="Отмена", command=self.destroy).pack(side="right")
        ttk.Button(bf, text="Сохранить", command=self._ok).pack(side="right", padx=6)

        self.bind("<Return>", lambda _e: self._ok())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.grab_set()
        if not b.path:
            self.after(50, self._browse)

    def _browse(self):
        p = filedialog.askopenfilename(
            parent=self, title="Выберите баннер",
            filetypes=[("Картинки и видео", " ".join("*" + e for e in sorted(BANNER_EXT))), ("Все файлы", "*.*")],
        )
        if p:
            self.v_path.set(p)

    def _ok(self):
        try:
            path = self.v_path.get().strip()
            if not path or not os.path.isfile(path):
                raise ValueError("Выберите файл баннера")
            start = parse_time(self.v_start.get())
            dur = parse_time(self.v_dur.get())
            if dur <= 0:
                raise ValueError("Длительность показа должна быть больше 0")
        except ValueError as e:
            messagebox.showerror("Баннер", str(e), parent=self)
            return
        self.result = Banner(path=path, start=start, duration=dur,
                             position=key_of(POSITIONS, self.v_pos.get()), width_pct=int(self.v_width.get()))
        self.destroy()


# =====================================================================
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.minsize(900, 760)
        self.geometry("1060x900")
        self._setup_style()

        self.settings = load_settings()
        self.log_q = queue.Queue()
        self.manager = JobManager(log=self.log_q.put, parallel=self.settings.parallel)
        self.banners = list(self.settings.banner_objs())

        self._make_vars()
        self._build()
        self._refresh_banners()
        self._update_preview()
        self._update_filler_count()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(400, self._tick)

    # ------------------------------------------------------------ стиль
    def _setup_style(self):
        st = ttk.Style(self)
        if sys.platform == "win32" and "vista" in st.theme_names():
            st.theme_use("vista")
        elif "clam" in st.theme_names():
            st.theme_use("clam")
        st.configure("Big.TButton", font=("Segoe UI", 11, "bold"), padding=(14, 8))
        st.configure("Hint.TLabel", foreground="#666")
        st.configure("Treeview", rowheight=26)

    # ------------------------------------------------------------ переменные
    def _make_vars(self):
        s = self.settings
        self.v_mode = tk.StringVar(value=s.split_mode)
        self.v_parts = tk.StringVar(value=str(s.parts))
        self.v_secs = tk.StringVar(value=fmt_time(s.seg_seconds) if s.seg_seconds >= 60 else f"{s.seg_seconds:g}")
        self.v_spread = tk.BooleanVar(value=s.both_spread)
        self.v_ranges_split = tk.BooleanVar(value=s.ranges_split)
        self.v_skip_start = tk.StringVar(value=fmt_time(s.skip_start))
        self.v_skip_end = tk.StringVar(value=fmt_time(s.skip_end))
        self.v_min_tail = tk.StringVar(value=f"{s.min_tail:g}")
        self.v_height = tk.StringVar(value=label_of(HEIGHTS, s.max_height))

        self.v_filler_on = tk.BooleanVar(value=s.filler_enabled)
        self.v_filler_dir = tk.StringVar(value=s.filler_dir)
        self.v_main_pos = tk.StringVar(value=s.main_position)
        self.v_ratio = tk.IntVar(value=s.main_ratio)
        self.v_fit = tk.StringVar(value=label_of(FIT_MODES, s.main_fit))
        self.v_res = tk.StringVar(value=label_of(RESOLUTIONS, (s.out_width, s.out_height)))
        self.v_fps = tk.StringVar(value=str(s.fps))
        self.v_quality = tk.StringVar(value=label_of(QUALITY, s.crf))
        self.v_preset = tk.StringVar(value=label_of(PRESETS, s.preset))

        self.v_banner_mode = tk.StringVar(value=s.banner_mode)

        self.v_out = tk.StringVar(value=s.output_dir)
        self.v_keep = tk.BooleanVar(value=s.keep_source)
        self.v_parallel = tk.StringVar(value=str(s.parallel))

        for v in (self.v_mode, self.v_parts, self.v_secs, self.v_spread, self.v_skip_start,
                  self.v_skip_end, self.v_min_tail, self.v_ranges_split):
            v.trace_add("write", lambda *_: self._update_preview())
        self.v_filler_dir.trace_add("write", lambda *_: self._update_filler_count())
        self.v_parallel.trace_add("write", lambda *_: self._apply_parallel())

    # ------------------------------------------------------------ интерфейс
    def _build(self):
        root = ttk.Frame(self, padding=10)
        root.pack(fill="both", expand=True)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)

        # --- ссылки
        lf = ttk.LabelFrame(root, text=" 1. Ссылки на YouTube (по одной на строку) ", padding=8)
        lf.grid(row=0, column=0, sticky="we")
        lf.columnconfigure(0, weight=1)
        self.txt_urls = tk.Text(lf, height=4, wrap="none", font=("Consolas", 10), undo=True)
        self.txt_urls.grid(row=0, column=0, rowspan=3, sticky="nsew")
        self._add_context_menu(self.txt_urls)
        ttk.Button(lf, text="▶  Нарезать", style="Big.TButton", command=self._add_jobs).grid(
            row=0, column=1, sticky="we", padx=(8, 0))
        ttk.Button(lf, text="Вставить из буфера", command=self._paste).grid(row=1, column=1, sticky="we", padx=(8, 0), pady=3)
        ttk.Button(lf, text="Файлы с компьютера…", command=self._add_files).grid(row=2, column=1, sticky="we", padx=(8, 0))

        # --- настройки
        nb = ttk.Notebook(root)
        nb.grid(row=1, column=0, sticky="we", pady=8)
        nb.add(self._tab_split(nb), text="  2. Нарезка  ")
        nb.add(self._tab_layout(nb), text="  3. Сдвг-видео и кадр  ")
        nb.add(self._tab_banners(nb), text="  4. Рекламные баннеры  ")
        nb.add(self._tab_output(nb), text="  5. Сохранение  ")

        # --- очередь
        qf = ttk.LabelFrame(root, text=" Очередь ", padding=8)
        qf.grid(row=2, column=0, sticky="nsew")
        qf.columnconfigure(0, weight=1)
        qf.rowconfigure(1, weight=1)

        top = ttk.Frame(qf)
        top.grid(row=0, column=0, sticky="we", pady=(0, 6))
        ttk.Label(top, text="Обрабатывать одновременно:").pack(side="left")
        ttk.Spinbox(top, from_=1, to=16, width=4, textvariable=self.v_parallel).pack(side="left", padx=4)
        ttk.Label(top, text="видео", style="Hint.TLabel").pack(side="left")
        self.lbl_summary = ttk.Label(top, text="", style="Hint.TLabel")
        self.lbl_summary.pack(side="right")

        cols = ("title", "state", "progress", "clips", "detail")
        self.tree = ttk.Treeview(qf, columns=cols, show="headings", selectmode="extended", height=7)
        for c, t, w, st in [("title", "Видео", 300, True), ("state", "Статус", 90, False),
                            ("progress", "Прогресс", 150, False), ("clips", "Отрывки", 70, False),
                            ("detail", "Подробности", 260, True)]:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, stretch=st, anchor="w" if st else "center")
        self.tree.grid(row=1, column=0, sticky="nsew")
        sb = ttk.Scrollbar(qf, orient="vertical", command=self.tree.yview)
        sb.grid(row=1, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.tag_configure("done", foreground="#1a7f37")
        self.tree.tag_configure("fail", foreground="#c62828")
        self.tree.tag_configure("cancel", foreground="#888")
        self.tree.bind("<Double-1>", lambda _e: self._open_selected())

        bf = ttk.Frame(qf)
        bf.grid(row=2, column=0, columnspan=2, sticky="we", pady=(6, 0))
        ttk.Button(bf, text="Открыть папку", command=self._open_selected).pack(side="left")
        ttk.Button(bf, text="Показать ошибку", command=self._show_error).pack(side="left", padx=4)
        ttk.Button(bf, text="Повторить", command=self._retry_selected).pack(side="left")
        ttk.Button(bf, text="Отменить", command=self._cancel_selected).pack(side="left", padx=4)
        ttk.Button(bf, text="Убрать завершённые", command=self._clear_finished).pack(side="left")

        # --- журнал
        self.txt_log = tk.Text(root, height=4, state="disabled", font=("Consolas", 9), wrap="word",
                               background="#f6f6f6")
        self.txt_log.grid(row=3, column=0, sticky="we", pady=(8, 0))

    def _tab_split(self, nb):
        f = ttk.Frame(nb, padding=12)
        f.columnconfigure(3, weight=1)
        for r, (key, text) in enumerate(SPLIT_MODES):
            ttk.Radiobutton(f, text=text, value=key, variable=self.v_mode).grid(row=r, column=0, columnspan=2, sticky="w")
        ttk.Label(f, text="Длительность отрывка X (сек или мм:сс):").grid(row=0, column=2, sticky="e", padx=(30, 4))
        ttk.Entry(f, textvariable=self.v_secs, width=10).grid(row=0, column=3, sticky="w")
        ttk.Label(f, text="Количество частей N:").grid(row=1, column=2, sticky="e", padx=(30, 4))
        ttk.Spinbox(f, from_=1, to=500, textvariable=self.v_parts, width=8).grid(row=1, column=3, sticky="w")
        ttk.Checkbutton(f, text="N×X: раскидать отрывки по всему видео (а не подряд с начала)",
                        variable=self.v_spread).grid(row=2, column=2, columnspan=2, sticky="w", padx=(30, 0))

        # свои таймкоды
        rf = ttk.Frame(f)
        rf.grid(row=4, column=0, columnspan=4, sticky="we", pady=(4, 0))
        rf.columnconfigure(1, weight=1)
        ttk.Label(rf, text="Таймкоды — каждая строка\nотдельный ролик:\n\n1:20 - 2:05\n10:00 - 11:30\n1:02:15 - 1:03:00",
                  style="Hint.TLabel", justify="left").grid(row=0, column=0, rowspan=2, sticky="nw", padx=(20, 8))
        self.txt_ranges = tk.Text(rf, height=4, width=30, wrap="none", font=("Consolas", 10), undo=True)
        self.txt_ranges.grid(row=0, column=1, sticky="we")
        self.txt_ranges.insert("1.0", self.settings.ranges)
        self.txt_ranges.edit_modified(False)
        self.txt_ranges.bind("<<Modified>>", self._on_ranges_changed)
        self._add_context_menu(self.txt_ranges)
        ttk.Checkbutton(rf, text="Длинные куски дополнительно резать на отрывки по X сек",
                        variable=self.v_ranges_split).grid(row=1, column=1, sticky="w", pady=(2, 0))

        ttk.Separator(f).grid(row=5, column=0, columnspan=4, sticky="we", pady=8)
        ttk.Label(f, text="Пропустить в начале:").grid(row=6, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.v_skip_start, width=10).grid(row=6, column=1, sticky="w")
        ttk.Label(f, text="Пропустить в конце:").grid(row=7, column=0, sticky="w", pady=3)
        ttk.Entry(f, textvariable=self.v_skip_end, width=10).grid(row=7, column=1, sticky="w")
        ttk.Label(f, text="Хвост короче (сек) приклеить к прошлому отрывку:").grid(row=6, column=2, sticky="e", padx=(30, 4))
        ttk.Entry(f, textvariable=self.v_min_tail, width=10).grid(row=6, column=3, sticky="w")
        ttk.Label(f, text="Качество скачивания с YouTube:").grid(row=7, column=2, sticky="e", padx=(30, 4))
        ttk.Combobox(f, textvariable=self.v_height, values=[l for _, l in HEIGHTS], state="readonly",
                     width=8).grid(row=7, column=3, sticky="w")
        self.lbl_preview = ttk.Label(f, text="", style="Hint.TLabel")
        self.lbl_preview.grid(row=8, column=0, columnspan=4, sticky="w", pady=(8, 0))
        return f

    def _on_ranges_changed(self, _e=None):
        if self.txt_ranges.edit_modified():
            self.txt_ranges.edit_modified(False)
            if self.v_mode.get() != "ranges" and self.txt_ranges.get("1.0", "end").strip():
                self.v_mode.set("ranges")
            self._update_preview()

    def _tab_layout(self, nb):
        f = ttk.Frame(nb, padding=12)
        f.columnconfigure(1, weight=1)
        ttk.Checkbutton(f, text="Добавлять снизу залипательное сдвг-видео (резка мыла и т.п.)",
                        variable=self.v_filler_on).grid(row=0, column=0, columnspan=4, sticky="w")
        ttk.Label(f, text="Папка со сдвг-видео:").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(f, textvariable=self.v_filler_dir).grid(row=1, column=1, sticky="we", padx=4)
        ttk.Button(f, text="Обзор…", command=self._pick_filler_dir).grid(row=1, column=2)
        ttk.Button(f, text="Открыть", command=lambda: open_path(self.v_filler_dir.get())).grid(row=1, column=3, padx=(4, 0))
        self.lbl_fillers = ttk.Label(f, text="", style="Hint.TLabel")
        self.lbl_fillers.grid(row=2, column=1, columnspan=3, sticky="w", padx=4)

        g = ttk.Frame(f)
        g.grid(row=3, column=0, columnspan=4, sticky="we", pady=(8, 0))
        ttk.Label(g, text="Основное видео:").grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(g, text="сверху", value="top", variable=self.v_main_pos).grid(row=0, column=1, sticky="w")
        ttk.Radiobutton(g, text="снизу", value="bottom", variable=self.v_main_pos).grid(row=0, column=2, sticky="w", padx=8)

        ttk.Label(g, text="Доля экрана под основное:").grid(row=1, column=0, sticky="w", pady=4)
        self.lbl_ratio = ttk.Label(g, text="")
        ttk.Scale(g, from_=30, to=70, variable=self.v_ratio, length=220,
                  command=lambda v: self._on_ratio(v)).grid(row=1, column=1, columnspan=2, sticky="w")
        self.lbl_ratio.grid(row=1, column=3, sticky="w", padx=6)
        self._on_ratio(self.v_ratio.get())
        ttk.Button(g, text="50/50", width=6, command=lambda: self._on_ratio(50)).grid(row=1, column=4)

        ttk.Label(g, text="Как вписать основное видео:").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Combobox(g, textvariable=self.v_fit, values=[l for _, l in FIT_MODES], state="readonly",
                     width=36).grid(row=2, column=1, columnspan=4, sticky="w")
        ttk.Label(g, text="Разрешение:").grid(row=3, column=0, sticky="w", pady=4)
        ttk.Combobox(g, textvariable=self.v_res, values=[l for _, l in RESOLUTIONS], state="readonly",
                     width=36).grid(row=3, column=1, columnspan=4, sticky="w")
        ttk.Label(g, text="Кадров в секунду:").grid(row=4, column=0, sticky="w", pady=4)
        ttk.Combobox(g, textvariable=self.v_fps, values=["30", "60"], state="readonly", width=6).grid(
            row=4, column=1, sticky="w")
        ttk.Label(g, text="Качество:").grid(row=2, column=5, sticky="e", padx=(30, 4))
        ttk.Combobox(g, textvariable=self.v_quality, values=[l for _, l in QUALITY], state="readonly",
                     width=16).grid(row=2, column=6, sticky="w")
        ttk.Label(g, text="Скорость обработки:").grid(row=3, column=5, sticky="e", padx=(30, 4))
        ttk.Combobox(g, textvariable=self.v_preset, values=[l for _, l in PRESETS], state="readonly",
                     width=26).grid(row=3, column=6, sticky="w")
        ttk.Label(f, text="Сдвг-ролики берутся из папки случайно, без повторов подряд, с случайного места, "
                          "без звука; короткие зацикливаются.", style="Hint.TLabel").grid(
            row=4, column=0, columnspan=4, sticky="w", pady=(8, 0))
        return f

    def _tab_banners(self, nb):
        f = ttk.Frame(nb, padding=12)
        f.columnconfigure(0, weight=1)
        ttk.Radiobutton(f, value="clip", variable=self.v_banner_mode,
                        text="Таймкод внутри КАЖДОГО отрывка (например 0:05 — баннер на 5-й секунде каждого ролика)"
                        ).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Radiobutton(f, value="source", variable=self.v_banner_mode,
                        text="Таймкод ИСХОДНОГО видео (баннер появится только в том отрывке, куда попал этот момент)"
                        ).grid(row=1, column=0, columnspan=2, sticky="w")
        cols = ("file", "start", "dur", "pos", "width")
        self.btree = ttk.Treeview(f, columns=cols, show="headings", height=4, selectmode="browse")
        for c, t, w in [("file", "Файл", 280), ("start", "С", 70), ("dur", "Сек", 60),
                        ("pos", "Где", 230), ("width", "Ширина", 70)]:
            self.btree.heading(c, text=t)
            self.btree.column(c, width=w, stretch=(c == "file"), anchor="w" if c in ("file", "pos") else "center")
        self.btree.grid(row=2, column=0, sticky="nsew", pady=(8, 0))
        self.btree.bind("<Double-1>", lambda _e: self._edit_banner())
        bf = ttk.Frame(f)
        bf.grid(row=2, column=1, sticky="n", padx=(8, 0), pady=(8, 0))
        ttk.Button(bf, text="Добавить…", command=self._add_banner).pack(fill="x")
        ttk.Button(bf, text="Изменить…", command=self._edit_banner).pack(fill="x", pady=3)
        ttk.Button(bf, text="Копия", command=self._dup_banner).pack(fill="x")
        ttk.Button(bf, text="Удалить", command=self._del_banner).pack(fill="x", pady=3)
        return f

    def _tab_output(self, nb):
        f = ttk.Frame(nb, padding=12)
        f.columnconfigure(1, weight=1)
        ttk.Label(f, text="Куда сохранять ролики:").grid(row=0, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.v_out).grid(row=0, column=1, sticky="we", padx=4)
        ttk.Button(f, text="Обзор…", command=self._pick_out_dir).grid(row=0, column=2)
        ttk.Button(f, text="Открыть", command=lambda: (os.makedirs(self.v_out.get(), exist_ok=True),
                                                       open_path(self.v_out.get()))).grid(row=0, column=3, padx=(4, 0))
        ttk.Checkbutton(f, text="Хранить скачанные с YouTube оригиналы (папка «_исходники»)",
                        variable=self.v_keep).grid(row=1, column=0, columnspan=4, sticky="w", pady=(8, 0))
        ttk.Label(f, text="Для каждого видео создаётся своя папка: «Название видео / Название - часть 01.mp4».",
                  style="Hint.TLabel").grid(row=2, column=0, columnspan=4, sticky="w", pady=(8, 0))
        return f

    # ------------------------------------------------------------ мелочи UI
    def _add_context_menu(self, widget):
        m = tk.Menu(widget, tearoff=0)
        m.add_command(label="Вставить", command=lambda: widget.event_generate("<<Paste>>"))
        m.add_command(label="Копировать", command=lambda: widget.event_generate("<<Copy>>"))
        m.add_command(label="Вырезать", command=lambda: widget.event_generate("<<Cut>>"))
        m.add_separator()
        m.add_command(label="Очистить", command=lambda: widget.delete("1.0", "end"))
        widget.bind("<Button-3>", lambda e: m.tk_popup(e.x_root, e.y_root))
        # Ctrl+V при русской раскладке
        widget.bind("<Control-KeyPress>", self._ctrl_keys)

    def _ctrl_keys(self, e):
        mapping = {86: "<<Paste>>", 67: "<<Copy>>", 88: "<<Cut>>"}  # Windows keycodes V, C, X
        if sys.platform == "win32" and e.keycode in mapping and e.keysym.lower() not in ("v", "c", "x"):
            e.widget.event_generate(mapping[e.keycode])
            return "break"
        if e.keycode == 65 and sys.platform == "win32":  # Ctrl+A
            e.widget.tag_add("sel", "1.0", "end")
            return "break"
        return None

    def _on_ratio(self, v):
        v = int(round(float(v)))
        self.v_ratio.set(v)
        self.lbl_ratio.configure(text=f"{v}% основное / {100 - v}% сдвг")

    def _paste(self):
        try:
            text = self.clipboard_get()
        except tk.TclError:
            return
        cur = self.txt_urls.get("1.0", "end").strip()
        self.txt_urls.insert("end", ("\n" if cur else "") + text.strip())

    def _pick_filler_dir(self):
        d = filedialog.askdirectory(title="Папка со сдвг-видео", initialdir=self.v_filler_dir.get() or None)
        if d:
            self.v_filler_dir.set(d)
            self.v_filler_on.set(True)

    def _pick_out_dir(self):
        d = filedialog.askdirectory(title="Куда сохранять ролики", initialdir=self.v_out.get() or None)
        if d:
            self.v_out.set(d)

    def _update_filler_count(self):
        if not hasattr(self, "lbl_fillers"):
            return
        d = self.v_filler_dir.get().strip()
        if not d:
            self.lbl_fillers.configure(text="Папка не выбрана")
            return
        if not os.path.isdir(d):
            self.lbl_fillers.configure(text="Такой папки нет")
            return
        n = len(FillerPicker(d))
        self.lbl_fillers.configure(text=f"Найдено видео: {n}" + ("  — добавьте туда ролики!" if n == 0 else ""))

    def _update_preview(self):
        if not hasattr(self, "lbl_preview"):
            return
        try:
            s = self._read_split(Settings())
            if s.split_mode == "ranges":
                rngs = parse_ranges(s.ranges)
                if not rngs:
                    self.lbl_preview.configure(text="Впишите таймкоды: по одной строке на ролик, например 1:20 - 2:05")
                    return
                txt = ", ".join(f"{fmt_time(a)}–{fmt_time(b)} ({b - a:.0f} с)" for a, b in rngs[:6])
                more = f" и ещё {len(rngs) - 6}" if len(rngs) > 6 else ""
                extra = ""
                if s.ranges_split:
                    extra = f"   → после дорезки: {clip_count_preview(10 ** 7, s)}"
                self.lbl_preview.configure(text=f"Кусков: {len(rngs)}:  {txt}{more}{extra}")
                return
            parts = []
            for mins in (1, 10, 30):
                parts.append(f"{mins} мин → {clip_count_preview(mins * 60, s)}")
            self.lbl_preview.configure(text="Пример:   " + "   |   ".join(parts))
        except ValueError as e:
            self.lbl_preview.configure(text=f"⚠ {e}" if str(e) else "Проверьте значения")

    def _apply_parallel(self):
        try:
            n = int(self.v_parallel.get())
        except ValueError:
            return
        if 1 <= n <= 16:
            self.manager.set_parallel(n)

    # ------------------------------------------------------------ баннеры
    def _refresh_banners(self):
        self.btree.delete(*self.btree.get_children())
        for i, b in enumerate(self.banners):
            name = os.path.basename(b.path) + ("" if os.path.exists(b.path) else "  (файл не найден!)")
            self.btree.insert("", "end", iid=str(i), values=(
                name, fmt_time(b.start), f"{b.duration:g}", label_of(POSITIONS, b.position), f"{b.width_pct}%"))

    def _sel_banner(self):
        sel = self.btree.selection()
        return int(sel[0]) if sel else None

    def _add_banner(self):
        d = BannerDialog(self)
        self.wait_window(d)
        if d.result:
            self.banners.append(d.result)
            self._refresh_banners()

    def _edit_banner(self):
        i = self._sel_banner()
        if i is None:
            return
        d = BannerDialog(self, self.banners[i])
        self.wait_window(d)
        if d.result:
            self.banners[i] = d.result
            self._refresh_banners()

    def _dup_banner(self):
        i = self._sel_banner()
        if i is None:
            return
        b = self.banners[i]
        self.banners.insert(i + 1, Banner(b.path, b.start + b.duration, b.duration, b.position, b.width_pct))
        self._refresh_banners()

    def _del_banner(self):
        i = self._sel_banner()
        if i is not None:
            del self.banners[i]
            self._refresh_banners()

    # ------------------------------------------------------------ настройки
    def _read_split(self, s: Settings) -> Settings:
        s.split_mode = self.v_mode.get()
        try:
            s.parts = int(self.v_parts.get())
        except ValueError:
            raise ValueError("Количество частей — целое число")
        s.seg_seconds = parse_time(self.v_secs.get())
        s.both_spread = bool(self.v_spread.get())
        s.ranges = self.txt_ranges.get("1.0", "end").strip() if hasattr(self, "txt_ranges") else ""
        s.ranges_split = bool(self.v_ranges_split.get())
        s.skip_start = parse_time(self.v_skip_start.get())
        s.skip_end = parse_time(self.v_skip_end.get())
        s.min_tail = parse_time(self.v_min_tail.get())
        if s.split_mode in ("parts", "both") and s.parts < 1:
            raise ValueError("Количество частей должно быть от 1")
        if s.split_mode == "ranges" and not parse_ranges(s.ranges):
            raise ValueError("Впишите таймкоды кусков, например: 1:20 - 2:05 (каждый с новой строки)")
        if s.split_mode in ("length", "both", "ranges") and s.seg_seconds < 1:
            raise ValueError("Длительность отрывка должна быть хотя бы 1 секунда")
        return s

    def read_settings(self) -> Settings:
        s = self._read_split(Settings())
        s.max_height = key_of(HEIGHTS, self.v_height.get())
        s.filler_enabled = bool(self.v_filler_on.get())
        s.filler_dir = self.v_filler_dir.get().strip()
        s.main_position = self.v_main_pos.get()
        s.main_ratio = int(self.v_ratio.get())
        s.main_fit = key_of(FIT_MODES, self.v_fit.get())
        s.out_width, s.out_height = key_of(RESOLUTIONS, self.v_res.get())
        s.fps = int(self.v_fps.get())
        s.crf = key_of(QUALITY, self.v_quality.get())
        s.preset = key_of(PRESETS, self.v_preset.get())
        s.banners = [Banner(**vars(b)) for b in self.banners]
        s.banner_mode = self.v_banner_mode.get()
        s.output_dir = self.v_out.get().strip()
        s.keep_source = bool(self.v_keep.get())
        try:
            s.parallel = max(1, min(16, int(self.v_parallel.get())))
        except ValueError:
            s.parallel = 2
        return s

    def _save(self):
        try:
            save_settings(self.read_settings())
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------ задачи
    def _validate(self, s: Settings) -> bool:
        if not s.output_dir:
            messagebox.showerror("Ошибка", "Укажите папку для сохранения (вкладка «Сохранение»)")
            return False
        if s.filler_enabled:
            if not s.filler_dir or not os.path.isdir(s.filler_dir):
                messagebox.showerror("Сдвг-видео", "Выберите папку со сдвг-видео (вкладка «Сдвг-видео и кадр») "
                                                   "или выключите эту опцию.")
                return False
            if not len(FillerPicker(s.filler_dir)):
                messagebox.showerror("Сдвг-видео", "В папке со сдвг-видео нет видеофайлов.")
                return False
        missing = [b.path for b in s.banner_objs() if not os.path.exists(b.path)]
        if missing:
            if not messagebox.askyesno("Баннеры", "Не найдены файлы баннеров:\n" + "\n".join(missing) +
                                       "\n\nПродолжить без них?"):
                return False
        return True

    def _add_sources(self, sources):
        try:
            s = self.read_settings()
        except ValueError as e:
            messagebox.showerror("Настройки", str(e))
            return False
        if not self._validate(s):
            return False
        save_settings(s)
        for src in sources:
            self.manager.add(src, s)
        self._refresh_jobs()
        return True

    def _add_jobs(self):
        lines = [ln.strip() for ln in self.txt_urls.get("1.0", "end").splitlines()]
        sources = []
        for ln in lines:
            if not ln:
                continue
            for part in ln.split():
                if part.lower().startswith(("http", "www.", "youtu")) or os.path.isfile(part):
                    sources.append(part)
            if os.path.isfile(ln) and ln not in sources:
                sources.append(ln)
        if not sources:
            messagebox.showinfo("Нет ссылок", "Вставьте ссылки на YouTube (по одной на строку) "
                                              "или выберите файлы с компьютера.")
            return
        if self._add_sources(sources):
            self.txt_urls.delete("1.0", "end")

    def _add_files(self):
        files = filedialog.askopenfilenames(
            title="Выберите видео",
            filetypes=[("Видео", " ".join("*" + e for e in sorted(VIDEO_EXT))), ("Все файлы", "*.*")])
        if files:
            self._add_sources(list(files))

    def _selected_jobs(self):
        ids = set(self.tree.selection())
        return [j for j in self.manager.jobs if str(j.id) in ids]

    def _open_selected(self):
        jobs = self._selected_jobs()
        if not jobs:
            open_path(self.v_out.get())
            return
        for j in jobs[:3]:
            if j.state == FAILED and not j.out_dir:
                self._show_error()
            else:
                open_path(j.out_dir or self.v_out.get())

    def _show_error(self):
        errs = [f"#{j.id} {j.title}\n{j.error}" for j in self._selected_jobs() if j.error]
        if not errs:
            errs = [f"#{j.id} {j.title}\n{j.error}" for j in self.manager.jobs if j.error][-3:]
        if errs:
            messagebox.showerror("Ошибка", "\n\n".join(errs))
        else:
            messagebox.showinfo("Ошибки", "Ошибок нет")

    def _cancel_selected(self):
        for j in self._selected_jobs():
            self.manager.cancel(j)

    def _retry_selected(self):
        for j in self._selected_jobs():
            self.manager.retry(j)
        self._refresh_jobs()

    def _clear_finished(self):
        self.manager.clear_finished()
        self._refresh_jobs()

    def _refresh_jobs(self):
        existing = set(self.tree.get_children())
        wanted = set()
        for j in list(self.manager.jobs):
            iid = str(j.id)
            wanted.add(iid)
            clips = f"{j.clips_done}/{j.clips_total}" if j.clips_total else ""
            prog = bar(j.progress) if j.state in (RUNNING, DONE) else ""
            vals = (j.title, j.state, prog, clips, j.detail)
            tag = {DONE: "done", FAILED: "fail", CANCELLED: "cancel"}.get(j.state, "")
            if iid in existing:
                self.tree.item(iid, values=vals, tags=(tag,))
            else:
                self.tree.insert("", "end", iid=iid, values=vals, tags=(tag,))
        for iid in existing - wanted:
            self.tree.delete(iid)
        jobs = self.manager.jobs
        n_run = sum(j.state == RUNNING for j in jobs)
        n_q = sum(j.state == QUEUED for j in jobs)
        n_done = sum(j.state == DONE for j in jobs)
        self.lbl_summary.configure(text=f"в работе: {n_run}   в очереди: {n_q}   готово: {n_done}")

    def _tick(self):
        try:
            while True:
                msg = self.log_q.get_nowait()
                self.txt_log.configure(state="normal")
                self.txt_log.insert("end", msg + "\n")
                self.txt_log.see("end")
                self.txt_log.configure(state="disabled")
        except queue.Empty:
            pass
        self._refresh_jobs()
        self.after(400, self._tick)

    def _on_close(self):
        busy = [j for j in self.manager.jobs if j.state in (RUNNING, QUEUED)]
        if busy and not messagebox.askyesno("Выход", f"Ещё обрабатывается видео: {len(busy)}. Остановить и выйти?"):
            return
        self._save()
        for j in busy:
            self.manager.cancel(j)

        def wait_and_quit():
            if any(j.thread and j.thread.is_alive() for j in busy):
                self.after(200, wait_and_quit)
            else:
                self.destroy()

        wait_and_quit()


def main():
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            pass
    # заранее подготовить ffmpeg в фоне, чтобы первая задача стартовала быстрее
    from vp_core.ffmpeg_utils import ffmpeg_path

    threading.Thread(target=lambda: _safe(ffmpeg_path), daemon=True).start()
    App().mainloop()


def _safe(fn):
    try:
        fn()
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    main()
