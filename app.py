"""VideoPajeee — нарезка YouTube-видео на ролики для TikTok.

Запуск:  python app.py
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from vp_core.config import Banner, Settings, fmt_time, load_settings, parse_time, save_settings
from vp_core.jobs import CANCELLED, DONE, FAILED, QUEUED, RUNNING, JobManager
from vp_core.render import BANNER_EXT, VIDEO_EXT, FillerPicker, clip_count_preview, parse_ranges
from vp_core.tiktok import AccountStore
from vp_core.uploads import UploadManager
from vp_ui.theme import Theme, add_text_menu, bar, card, open_path, resource, scrolled_tree

APP_NAME = "VideoPajeee"

SPLIT_MODES = [
    ("length", "По длительности — каждый отрывок по X сек"),
    ("parts", "На N равных частей"),
    ("both", "N отрывков по X сек"),
    ("ranges", "Свои моменты — с таймкода по таймкод"),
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


def label_of(pairs, key):
    return next((lbl for k, lbl in pairs if k == key), pairs[0][1])


def key_of(pairs, label):
    return next((k for k, lbl in pairs if lbl == label), pairs[0][0])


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

        f = ttk.Frame(self, padding=20)
        f.grid(sticky="nsew")
        f.columnconfigure(1, weight=1)
        ttk.Label(f, text="Рекламный баннер", style="Section.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(f, text="Картинка PNG/JPG (прозрачность сохраняется), GIF или видео",
                  style="Hint.TLabel").grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 12))
        e = ttk.Entry(f, textvariable=self.v_path, width=50)
        e.grid(row=2, column=0, columnspan=2, sticky="we")
        add_text_menu(e)
        ttk.Button(f, text="Обзор…", command=self._browse).grid(row=2, column=2, padx=(8, 0))

        rows = [("Показать с (мм:сс или сек)", ttk.Entry(f, textvariable=self.v_start, width=12)),
                ("Сколько секунд показывать", ttk.Entry(f, textvariable=self.v_dur, width=12)),
                ("Где показывать", ttk.Combobox(f, textvariable=self.v_pos, values=[l for _, l in POSITIONS],
                                                state="readonly", width=34))]
        for i, (lbl, w) in enumerate(rows, start=3):
            ttk.Label(f, text=lbl).grid(row=i, column=0, sticky="w", pady=6, padx=(0, 12))
            w.grid(row=i, column=1, columnspan=2, sticky="w")
        ttk.Label(f, text="Ширина, % от кадра").grid(row=6, column=0, sticky="w", pady=6)
        wf = ttk.Frame(f)
        wf.grid(row=6, column=1, columnspan=2, sticky="w")
        ttk.Scale(wf, from_=10, to=100, variable=self.v_width, length=220,
                  command=lambda v: self.v_width.set(int(float(v)))).pack(side="left")
        ttk.Label(wf, textvariable=self.v_width, width=4).pack(side="left", padx=8)

        bf = ttk.Frame(f)
        bf.grid(row=7, column=0, columnspan=3, sticky="e", pady=(16, 0))
        ttk.Button(bf, text="Отмена", command=self.destroy).pack(side="right")
        ttk.Button(bf, text="Сохранить", style="Accent.TButton", command=self._ok).pack(side="right", padx=8)

        self.bind("<Return>", lambda _e: self._ok())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.grab_set()
        if not b.path:
            self.after(80, self._browse)

    def _browse(self):
        p = filedialog.askopenfilename(
            parent=self, title="Выберите баннер",
            filetypes=[("Картинки и видео", " ".join("*" + e for e in sorted(BANNER_EXT))), ("Все файлы", "*.*")])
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
        self.title(APP_NAME)
        self.settings = load_settings()
        self.theme = Theme(self, self.settings.theme)
        self.theme.apply()
        self._set_icon()
        self._fit_window()

        self.log_lines: list[str] = []
        self.log_q = queue.Queue()
        self.manager = JobManager(log=self.log_q.put, parallel=self.settings.parallel, on_done=self._on_job_done)
        self.banners = list(self.settings.banner_objs())

        # TikTok
        self.tt_store = AccountStore()
        self.tt_state = {"key": self.settings.tt_client_key, "secret": self.settings.tt_client_secret,
                         "interval": self.settings.tt_interval, "auto": self.settings.tt_auto,
                         "distribution": self.settings.tt_distribution, "caption": self.settings.tt_caption,
                         "tags": self.settings.tt_hashtags}
        self.uploads = UploadManager(
            self.tt_store, lambda: (self.tt_state["key"], self.tt_state["secret"], self.tt_state["interval"]),
            log=self.log_q.put)

        self._make_vars()
        self._build()
        self._refresh_banners()
        self._update_preview()
        self._update_filler_count()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(400, self._tick)

    # ------------------------------------------------------------ окно
    def _set_icon(self):
        try:
            self._icon = tk.PhotoImage(file=resource("assets", "icon.png"))
            self.iconphoto(True, self._icon)
        except tk.TclError:
            pass

    def _fit_window(self):
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = min(1240, int(sw * 0.94)), min(980, int(sh * 0.90))
        self.geometry(f"{w}x{h}+{(sw - w) // 2}+{max(0, (sh - h) // 3)}")
        self.minsize(min(980, w), min(700, h))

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
        self.v_dark = tk.BooleanVar(value=self.theme.mode == "dark")
        self.v_page = tk.StringVar(value="cut")

        for v in (self.v_mode, self.v_parts, self.v_secs, self.v_spread, self.v_skip_start,
                  self.v_skip_end, self.v_min_tail, self.v_ranges_split):
            v.trace_add("write", lambda *_: self._update_preview())
        self.v_filler_dir.trace_add("write", lambda *_: self._update_filler_count())
        self.v_parallel.trace_add("write", lambda *_: self._apply_parallel())

    # ------------------------------------------------------------ каркас
    def _build(self):
        outer = ttk.Frame(self, padding=(20, 14, 20, 10))
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)

        # шапка
        head = ttk.Frame(outer)
        head.grid(row=0, column=0, sticky="we", pady=(0, 12))
        head.columnconfigure(1, weight=1)
        brand = ttk.Frame(head)
        brand.grid(row=0, column=0, sticky="w")
        try:
            self._logo = tk.PhotoImage(file=resource("assets", "icon.png")).subsample(6, 6)
            ttk.Label(brand, image=self._logo).pack(side="left", padx=(0, 10))
        except tk.TclError:
            pass
        ttk.Label(brand, text="Video", style="Title.TLabel").pack(side="left")
        ttk.Label(brand, text="Pajeee", style="Brand.TLabel").pack(side="left")

        nav = ttk.Frame(head)
        nav.grid(row=0, column=1)
        for key, text in (("cut", "✂   Нарезка"), ("tiktok", "⇪   Публикация в TikTok")):
            ttk.Radiobutton(nav, text=text, value=key, variable=self.v_page, style="Toggle.TButton",
                            command=self._show_page, width=24).pack(side="left", padx=4)

        ttk.Checkbutton(head, text="Тёмная тема", variable=self.v_dark, style="Switch.TCheckbutton",
                        command=self._toggle_theme).grid(row=0, column=2, sticky="e")

        # страницы
        pages = ttk.Frame(outer)
        pages.grid(row=1, column=0, sticky="nsew")
        pages.columnconfigure(0, weight=1)
        pages.rowconfigure(0, weight=1)
        self.pages = {"cut": self._page_cut(pages)}
        from vp_ui.tiktok_page import TikTokPage

        self.tt_page = TikTokPage(pages, self)
        self.pages["tiktok"] = self.tt_page
        for p in self.pages.values():
            p.grid(row=0, column=0, sticky="nsew")
        self._show_page()

        # строка состояния
        sb = ttk.Frame(outer)
        sb.grid(row=2, column=0, sticky="we", pady=(10, 0))
        sb.columnconfigure(0, weight=1)
        self.lbl_status = ttk.Label(sb, text="Готов к работе", style="Status.TLabel")
        self.lbl_status.grid(row=0, column=0, sticky="w")
        ttk.Button(sb, text="Журнал", command=self._show_log).grid(row=0, column=1, sticky="e")

    def _show_page(self):
        self.pages[self.v_page.get()].tkraise()

    def _toggle_theme(self):
        self.theme.apply("dark" if self.v_dark.get() else "light")

    # ------------------------------------------------------------ страница «Нарезка»
    def _page_cut(self, parent):
        page = ttk.Frame(parent)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(2, weight=1)

        c = ttk.Frame(page, style="Card.TFrame", padding=14)
        c.grid(row=0, column=0, sticky="we")
        c.columnconfigure(0, weight=1)
        hl = ttk.Frame(c)
        hl.grid(row=0, column=0, sticky="we")
        ttk.Label(hl, text="Ссылки на YouTube", style="Section.TLabel").pack(side="left")
        ttk.Label(hl, text="по одной на строку · можно добавлять, пока идут старые",
                  style="Hint.TLabel").pack(side="left", padx=12, pady=(4, 0))
        self.txt_urls = self.theme.text(c, height=2, wrap="none")
        self.txt_urls.grid(row=1, column=0, rowspan=2, sticky="nsew", pady=(8, 0))
        add_text_menu(self.txt_urls)
        ttk.Button(c, text="✂   Нарезать", style="Accent.TButton", width=24,
                   command=self._add_jobs).grid(row=1, column=1, columnspan=2, sticky="nswe", padx=(12, 0), pady=(8, 0))
        ttk.Button(c, text="Из буфера", command=self._paste).grid(
            row=2, column=1, sticky="we", padx=(12, 0), pady=(6, 0))
        ttk.Button(c, text="Файлы…", command=self._add_files).grid(
            row=2, column=2, sticky="we", padx=(6, 0), pady=(6, 0))

        nb = ttk.Notebook(page)
        nb.grid(row=1, column=0, sticky="we", pady=10)
        nb.add(self._tab_split(nb), text="Нарезка")
        nb.add(self._tab_layout(nb), text="Сдвг-видео и кадр")
        nb.add(self._tab_banners(nb), text="Рекламные баннеры")
        nb.add(self._tab_output(nb), text="Сохранение")

        c, body = card(page, None, padding=14)
        c.grid(row=2, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)
        top = ttk.Frame(body)
        top.grid(row=0, column=0, sticky="we", pady=(0, 8))
        ttk.Label(top, text="Очередь", style="Section.TLabel").pack(side="left", padx=(0, 20))
        ttk.Label(top, text="Одновременно").pack(side="left")
        ttk.Spinbox(top, from_=1, to=16, width=4, textvariable=self.v_parallel).pack(side="left", padx=8)
        ttk.Label(top, text="видео", style="Hint.TLabel").pack(side="left")
        self.lbl_summary = ttk.Label(top, text="", style="Hint.TLabel")
        self.lbl_summary.pack(side="right")

        wrap, self.tree = scrolled_tree(body, [
            ("title", "Видео", 320, True), ("state", "Статус", 110, False),
            ("progress", "Прогресс", 190, False), ("clips", "Отрывки", 80, False),
            ("detail", "Подробности", 280, True)], height=4)
        self.theme.tree(self.tree)
        wrap.grid(row=1, column=0, sticky="nsew")
        self.tree.bind("<Double-1>", lambda _e: self._open_selected())

        bf = ttk.Frame(body)
        bf.grid(row=2, column=0, sticky="we", pady=(8, 0))
        for text, cmd in (("Открыть папку", self._open_selected), ("Показать ошибку", self._show_error),
                          ("Повторить", self._retry_selected), ("Отменить", self._cancel_selected),
                          ("Убрать завершённые", self._clear_finished)):
            ttk.Button(bf, text=text, command=cmd).pack(side="left", padx=(0, 6))
        return page

    def _tab_split(self, nb):
        f = ttk.Frame(nb, padding=(16, 12))
        f.columnconfigure(1, weight=1)
        left = ttk.Frame(f)
        left.grid(row=0, column=0, sticky="nw")
        for key, text in SPLIT_MODES:
            ttk.Radiobutton(left, text=text, value=key, variable=self.v_mode).pack(anchor="w", pady=2)

        right = ttk.Frame(f)
        right.grid(row=0, column=1, sticky="nwe", padx=(32, 0))
        right.columnconfigure(1, weight=1)
        r = 0
        for lbl, widget in (
            ("Длительность отрывка X", ttk.Entry(right, textvariable=self.v_secs, width=10)),
            ("Количество частей N", ttk.Spinbox(right, from_=1, to=500, textvariable=self.v_parts, width=8)),
        ):
            ttk.Label(right, text=lbl).grid(row=r, column=0, sticky="w", pady=3)
            widget.grid(row=r, column=1, sticky="w", padx=(12, 0))
            r += 1
        ttk.Label(right, text="сек или мм:сс", style="Hint.TLabel").grid(row=0, column=1, sticky="w", padx=(110, 0))
        ttk.Checkbutton(right, text="N×X: раскидать по всему видео, а не подряд с начала",
                        variable=self.v_spread).grid(row=r, column=0, columnspan=2, sticky="w", pady=(4, 0))
        r += 1

        rng = ttk.Frame(right)
        rng.grid(row=r, column=0, columnspan=2, sticky="we", pady=(6, 0))
        rng.columnconfigure(0, weight=1)
        ttk.Label(rng, text="Свои моменты — каждая строка отдельный ролик:   1:20 - 2:05   или   с 10:00 до 11:30",
                  style="Hint.TLabel").grid(row=0, column=0, sticky="w")
        self.txt_ranges = self.theme.text(rng, height=2, width=36, wrap="none")
        self.txt_ranges.grid(row=1, column=0, sticky="we", pady=(4, 0))
        self.txt_ranges.insert("1.0", self.settings.ranges)
        self.txt_ranges.edit_modified(False)
        self.txt_ranges.bind("<<Modified>>", self._on_ranges_changed)
        add_text_menu(self.txt_ranges)
        ttk.Checkbutton(rng, text="Длинные куски дополнительно резать по X сек",
                        variable=self.v_ranges_split).grid(row=2, column=0, sticky="w", pady=(4, 0))

        ttk.Separator(f).grid(row=1, column=0, columnspan=2, sticky="we", pady=10)
        bottom = ttk.Frame(f)
        bottom.grid(row=2, column=0, columnspan=2, sticky="we")
        items = [("Пропустить в начале", self.v_skip_start), ("Пропустить в конце", self.v_skip_end),
                 ("Хвост короче, сек — приклеить", self.v_min_tail)]
        for i, (lbl, var) in enumerate(items):
            ttk.Label(bottom, text=lbl).grid(row=0, column=i * 2, sticky="w", padx=(0 if i == 0 else 24, 8))
            ttk.Entry(bottom, textvariable=var, width=8).grid(row=0, column=i * 2 + 1, sticky="w")
        ttk.Label(bottom, text="Качество с YouTube").grid(row=0, column=6, sticky="w", padx=(24, 8))
        ttk.Combobox(bottom, textvariable=self.v_height, values=[l for _, l in HEIGHTS], state="readonly",
                     width=7).grid(row=0, column=7, sticky="w")
        self.lbl_preview = ttk.Label(f, text="", style="Hint.TLabel")
        self.lbl_preview.grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))
        return f

    def _tab_layout(self, nb):
        f = ttk.Frame(nb, padding=16)
        f.columnconfigure(1, weight=1)
        ttk.Checkbutton(f, text="Добавлять снизу залипательное сдвг-видео (резка мыла и т.п.)",
                        variable=self.v_filler_on, style="Switch.TCheckbutton").grid(
            row=0, column=0, columnspan=4, sticky="w")
        ttk.Label(f, text="Папка со сдвг-видео").grid(row=1, column=0, sticky="w", pady=(10, 0))
        e = ttk.Entry(f, textvariable=self.v_filler_dir)
        e.grid(row=1, column=1, sticky="we", padx=8, pady=(10, 0))
        add_text_menu(e)
        ttk.Button(f, text="Обзор…", command=self._pick_filler_dir).grid(row=1, column=2, pady=(10, 0))
        ttk.Button(f, text="Открыть", command=lambda: open_path(self.v_filler_dir.get())).grid(
            row=1, column=3, padx=(6, 0), pady=(10, 0))
        self.lbl_fillers = ttk.Label(f, text="", style="Hint.TLabel")
        self.lbl_fillers.grid(row=2, column=1, columnspan=3, sticky="w", padx=8, pady=(2, 0))

        g = ttk.Frame(f)
        g.grid(row=3, column=0, columnspan=4, sticky="we", pady=(12, 0))
        ttk.Label(g, text="Основное видео").grid(row=0, column=0, sticky="w")
        pos = ttk.Frame(g)
        pos.grid(row=0, column=1, sticky="w", padx=12)
        ttk.Radiobutton(pos, text="Сверху", value="top", variable=self.v_main_pos).pack(side="left")
        ttk.Radiobutton(pos, text="Снизу", value="bottom", variable=self.v_main_pos).pack(side="left", padx=12)

        ttk.Label(g, text="Доля экрана").grid(row=1, column=0, sticky="w", pady=8)
        rf = ttk.Frame(g)
        rf.grid(row=1, column=1, sticky="w", padx=12)
        ttk.Scale(rf, from_=30, to=70, variable=self.v_ratio, length=200,
                  command=self._on_ratio).pack(side="left")
        self.lbl_ratio = ttk.Label(rf, text="", width=24)
        self.lbl_ratio.pack(side="left", padx=10)
        ttk.Button(rf, text="50 / 50", command=lambda: self._on_ratio(50)).pack(side="left")
        self._on_ratio(self.v_ratio.get())

        combos = [("Как вписать видео", self.v_fit, FIT_MODES, 34), ("Разрешение", self.v_res, RESOLUTIONS, 34)]
        for i, (lbl, var, pairs, w) in enumerate(combos, start=2):
            ttk.Label(g, text=lbl).grid(row=i, column=0, sticky="w", pady=4)
            ttk.Combobox(g, textvariable=var, values=[l for _, l in pairs], state="readonly", width=w).grid(
                row=i, column=1, sticky="w", padx=12)
        combos2 = [("Качество", self.v_quality, [l for _, l in QUALITY], 16),
                   ("Скорость", self.v_preset, [l for _, l in PRESETS], 26),
                   ("Кадров в секунду", self.v_fps, ["30", "60"], 6)]
        for i, (lbl, var, vals, w) in enumerate(combos2, start=1):
            ttk.Label(g, text=lbl).grid(row=i, column=2, sticky="w", padx=(24, 8), pady=4)
            ttk.Combobox(g, textvariable=var, values=vals, state="readonly", width=w).grid(row=i, column=3, sticky="w")
        ttk.Label(f, text="Ролики берутся из папки случайно, подряд не повторяются, со случайного места, без звука; "
                          "короткие зацикливаются.", style="Hint.TLabel").grid(
            row=4, column=0, columnspan=4, sticky="w", pady=(12, 0))
        return f

    def _tab_banners(self, nb):
        f = ttk.Frame(nb, padding=16)
        f.columnconfigure(0, weight=1)
        ttk.Radiobutton(f, value="clip", variable=self.v_banner_mode,
                        text="Таймкод внутри КАЖДОГО отрывка — 0:05 значит 5-я секунда каждого ролика"
                        ).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Radiobutton(f, value="source", variable=self.v_banner_mode,
                        text="Таймкод ИСХОДНОГО видео — баннер только в том отрывке, куда попал этот момент"
                        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        wrap, self.btree = scrolled_tree(f, [
            ("file", "Файл", 300, True), ("start", "С", 80, False), ("dur", "Сек", 70, False),
            ("pos", "Где", 260, True), ("width", "Ширина", 80, False)], height=4, selectmode="browse")
        wrap.grid(row=2, column=0, sticky="nsew", pady=(12, 0))
        self.btree.bind("<Double-1>", lambda _e: self._edit_banner())
        bf = ttk.Frame(f)
        bf.grid(row=2, column=1, sticky="n", padx=(12, 0), pady=(12, 0))
        ttk.Button(bf, text="＋  Добавить", style="Accent.TButton", command=self._add_banner).pack(fill="x")
        for text, cmd in (("Изменить", self._edit_banner), ("Копия", self._dup_banner),
                          ("Удалить", self._del_banner)):
            ttk.Button(bf, text=text, command=cmd).pack(fill="x", pady=(6, 0))
        return f

    def _tab_output(self, nb):
        f = ttk.Frame(nb, padding=16)
        f.columnconfigure(1, weight=1)
        ttk.Label(f, text="Куда сохранять ролики").grid(row=0, column=0, sticky="w")
        e = ttk.Entry(f, textvariable=self.v_out)
        e.grid(row=0, column=1, sticky="we", padx=8)
        add_text_menu(e)
        ttk.Button(f, text="Обзор…", command=self._pick_out_dir).grid(row=0, column=2)
        ttk.Button(f, text="Открыть", command=lambda: (os.makedirs(self.v_out.get(), exist_ok=True),
                                                       open_path(self.v_out.get()))).grid(row=0, column=3, padx=(6, 0))
        ttk.Checkbutton(f, text="Хранить скачанные с YouTube оригиналы (папка «_исходники»)",
                        variable=self.v_keep, style="Switch.TCheckbutton").grid(
            row=1, column=0, columnspan=4, sticky="w", pady=(14, 0))
        ttk.Label(f, text="Для каждого видео создаётся своя папка: «Название видео / Название - часть 01.mp4».",
                  style="Hint.TLabel").grid(row=2, column=0, columnspan=4, sticky="w", pady=(12, 0))
        return f

    # ------------------------------------------------------------ мелочи
    def _on_ranges_changed(self, _e=None):
        if self.txt_ranges.edit_modified():
            self.txt_ranges.edit_modified(False)
            if self.v_mode.get() != "ranges" and self.txt_ranges.get("1.0", "end").strip():
                self.v_mode.set("ranges")
            self._update_preview()

    def _on_ratio(self, v):
        v = int(round(float(v)))
        self.v_ratio.set(v)
        self.lbl_ratio.configure(text=f"{v}% основное  ·  {100 - v}% сдвг")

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
            txt = "Папка не выбрана"
        elif not os.path.isdir(d):
            txt = "Такой папки нет"
        else:
            n = len(FillerPicker(d))
            txt = f"Найдено видео: {n}" + ("  — добавьте туда ролики" if n == 0 else "")
        self.lbl_fillers.configure(text=txt)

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
                txt = ", ".join(f"{fmt_time(a)}–{fmt_time(b)}" for a, b in rngs[:6])
                more = f" и ещё {len(rngs) - 6}" if len(rngs) > 6 else ""
                extra = f"  →  после дорезки: {clip_count_preview(10 ** 7, s)}" if s.ranges_split else ""
                self.lbl_preview.configure(text=f"Получится кусков: {len(rngs)}  ·  {txt}{more}{extra}")
                return
            parts = [f"{m} мин → {clip_count_preview(m * 60, s)}" for m in (1, 10, 30)]
            self.lbl_preview.configure(text="Пример:   " + "    ·    ".join(parts))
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
            raise ValueError("Количество частей — целое число") from None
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
        s.theme = self.theme.mode
        self.tt_page.apply_to(s)
        return s

    def _save(self):
        try:
            save_settings(self.read_settings())
        except Exception:  # noqa: BLE001
            # даже если в полях нарезки ошибка — сохраним хотя бы TikTok и тему
            s = load_settings()
            s.theme = self.theme.mode
            self.tt_page.apply_to(s)
            save_settings(s)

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
        if missing and not messagebox.askyesno(
                "Баннеры", "Не найдены файлы баннеров:\n" + "\n".join(missing) + "\n\nПродолжить без них?"):
            return False
        if s.tt_auto and not self.tt_store.enabled():
            if not messagebox.askyesno("TikTok", "Включена автопубликация, но нет включённых аккаунтов TikTok.\n"
                                                 "Нарезать без публикации?"):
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
        self._status(f"Добавлено в очередь: {len(sources)}")
        return True

    def _add_jobs(self):
        sources = []
        for ln in (x.strip() for x in self.txt_urls.get("1.0", "end").splitlines()):
            if not ln:
                continue
            if os.path.isfile(ln):
                sources.append(ln)
                continue
            for part in ln.split():
                if part.lower().startswith(("http", "www.", "youtu")) or os.path.isfile(part):
                    sources.append(part)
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

    def _on_job_done(self, job):
        """Вызывается из рабочего потока, когда видео нарезано."""
        s = job.settings
        if not s.tt_auto or not job.files:
            return
        accounts = self.tt_store.enabled()
        if not accounts:
            self.log_q.put(f"[{job.id}] Автопубликация пропущена: нет включённых аккаунтов TikTok")
            return
        added = self.uploads.enqueue_files(job.files, accounts, s.tt_distribution, s.tt_caption,
                                           s.tt_hashtags, total=len(job.files), title=job.title)
        self.log_q.put(f"[{job.id}] В очередь TikTok добавлено публикаций: {len(added)}")

    def _selected_jobs(self):
        ids = set(self.tree.selection())
        return [j for j in self.manager.jobs if str(j.id) in ids]

    def _open_selected(self):
        jobs = self._selected_jobs()
        if not jobs:
            os.makedirs(self.v_out.get(), exist_ok=True)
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
            tag = {DONE: "done", FAILED: "fail", CANCELLED: "cancel", RUNNING: "run"}.get(j.state, "")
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
        self.lbl_summary.configure(text=f"в работе {n_run}   ·   в очереди {n_q}   ·   готово {n_done}")

    # ------------------------------------------------------------ журнал
    def _status(self, msg):
        self.lbl_status.configure(text=msg)

    def _show_log(self):
        w = tk.Toplevel(self)
        w.title("Журнал")
        w.geometry("820x420")
        t = self.theme.text(w, wrap="word")
        t.pack(fill="both", expand=True, padx=12, pady=12)
        t.insert("1.0", "\n".join(self.log_lines) or "Пока пусто")
        t.configure(state="disabled")
        t.see("end")

    def _tick(self):
        try:
            while True:
                msg = self.log_q.get_nowait()
                line = time.strftime("%H:%M:%S  ") + msg
                self.log_lines.append(line)
                self._status(line.splitlines()[0][:180])
        except queue.Empty:
            pass
        self._refresh_jobs()
        self.tt_page.refresh()
        self.after(500, self._tick)

    def _on_close(self):
        busy = [j for j in self.manager.jobs if j.state in (RUNNING, QUEUED)]
        up = [t for t in self.uploads.tasks if not t.finished]
        if (busy or up) and not messagebox.askyesno(
                "Выход", f"Ещё не закончено: нарезка — {len(busy)}, публикации — {len(up)}.\nОстановить и выйти?"):
            return
        self._save()
        for j in busy:
            self.manager.cancel(j)
        for t in up:
            self.uploads.cancel(t)

        def wait_and_quit(n=0):
            if n < 50 and any(j.thread and j.thread.is_alive() for j in busy):
                self.after(200, wait_and_quit, n + 1)
            else:
                self.destroy()

        wait_and_quit()


def main():
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VideoPajeee.App")
        except Exception:  # noqa: BLE001
            pass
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
