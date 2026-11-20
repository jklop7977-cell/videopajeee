"""Страница «Публикация в TikTok»: аккаунты, подпись/хэштеги, очередь публикаций."""
from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from vp_core import tiktok
from vp_core.render import VIDEO_EXT
from vp_core.uploads import CANCELLED, DONE, FAILED, RUNNING, WAITING, title_part_from_file
from vp_ui.theme import add_text_menu, bar, card, scrolled_tree


def _lbl(pairs, key):
    return next((l for k, l in pairs if k == key), pairs[0][1])


def _key(pairs, label):
    return next((k for k, l in pairs if l == label), pairs[0][0])


# =====================================================================
class KeysDialog(tk.Toplevel):
    def __init__(self, page: "TikTokPage"):
        super().__init__(page)
        self.page = page
        self.title("Ключи TikTok API")
        self.resizable(False, False)
        self.transient(page.winfo_toplevel())
        f = ttk.Frame(self, padding=20)
        f.pack(fill="both", expand=True)
        f.columnconfigure(1, weight=1)
        ttk.Label(f, text="Подключение к TikTok API", style="Section.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        steps = (
            "1. Зайдите на developers.tiktok.com → Manage apps → Connect an app.\n"
            "2. Добавьте продукты Login Kit (платформа Desktop) и Content Posting API\n"
            "    (включите Direct Post). Скоупы: user.info.basic, video.upload, video.publish.\n"
            "3. В Login Kit впишите Redirect URI, указанный ниже.\n"
            "4. Скопируйте сюда Client key и Client secret.\n"
            "Пока TikTok не одобрил приложение (audit), посты публикуются только как «Только мне»."
        )
        ttk.Label(f, text=steps, style="Hint.TLabel", justify="left").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(6, 14))

        self.v_key = tk.StringVar(value=page.v_key.get())
        self.v_secret = tk.StringVar(value=page.v_secret.get())
        self.v_port = tk.StringVar(value=page.v_port.get())
        self.v_redirect = tk.StringVar()
        for i, (lbl, var, show) in enumerate((("Client key", self.v_key, ""), ("Client secret", self.v_secret, "•"),
                                             ("Порт для входа", self.v_port, "")), start=2):
            ttk.Label(f, text=lbl).grid(row=i, column=0, sticky="w", pady=5, padx=(0, 12))
            e = ttk.Entry(f, textvariable=var, width=46, show=show)
            e.grid(row=i, column=1, columnspan=2, sticky="we")
            add_text_menu(e)
        ttk.Label(f, text="Redirect URI").grid(row=5, column=0, sticky="w", pady=5)
        e = ttk.Entry(f, textvariable=self.v_redirect, state="readonly", width=36)
        e.grid(row=5, column=1, sticky="we")
        ttk.Button(f, text="Копировать", command=self._copy).grid(row=5, column=2, padx=(8, 0))
        self.v_port.trace_add("write", lambda *_: self._upd())
        self._upd()

        bf = ttk.Frame(f)
        bf.grid(row=6, column=0, columnspan=3, sticky="e", pady=(16, 0))
        ttk.Button(bf, text="Отмена", command=self.destroy).pack(side="right")
        ttk.Button(bf, text="Сохранить", style="Accent.TButton", command=self._ok).pack(side="right", padx=8)
        self.grab_set()

    def _upd(self):
        try:
            self.v_redirect.set(tiktok.redirect_uri(int(self.v_port.get())))
        except ValueError:
            self.v_redirect.set("порт — число, например 8765")

    def _copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.v_redirect.get())

    def _ok(self):
        try:
            port = int(self.v_port.get())
            if not 1024 <= port <= 65535:
                raise ValueError
        except ValueError:
            messagebox.showerror("Ключи", "Порт — число от 1024 до 65535", parent=self)
            return
        self.page.v_key.set(self.v_key.get().strip())
        self.page.v_secret.set(self.v_secret.get().strip())
        self.page.v_port.set(str(port))
        self.page.app._save()
        self.destroy()


# =====================================================================
class AccountDialog(tk.Toplevel):
    def __init__(self, page: "TikTokPage", acc: tiktok.Account):
        super().__init__(page)
        self.page, self.acc = page, acc
        self.title("Аккаунт TikTok")
        self.resizable(False, False)
        self.transient(page.winfo_toplevel())
        f = ttk.Frame(self, padding=20)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=acc.title, style="Section.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        self.lbl_info = ttk.Label(f, text="", style="Hint.TLabel")
        self.lbl_info.grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 12))

        self.v_on = tk.BooleanVar(value=acc.enabled)
        self.v_mode = tk.StringVar(value=_lbl(tiktok.MODES, acc.mode))
        self.v_priv = tk.StringVar(value=_lbl(tiktok.PRIVACY_LEVELS, acc.privacy))
        self.v_tags = tk.StringVar(value=acc.extra_tags)
        self.v_nc = tk.BooleanVar(value=acc.disable_comment)
        self.v_nd = tk.BooleanVar(value=acc.disable_duet)
        self.v_ns = tk.BooleanVar(value=acc.disable_stitch)

        ttk.Checkbutton(f, text="Публиковать в этот аккаунт", variable=self.v_on,
                        style="Switch.TCheckbutton").grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, 8))
        rows = [("Режим", ttk.Combobox(f, textvariable=self.v_mode, values=[l for _, l in tiktok.MODES],
                                       state="readonly", width=36)),
                ("Кто видит", ttk.Combobox(f, textvariable=self.v_priv,
                                           values=[l for _, l in tiktok.PRIVACY_LEVELS], state="readonly", width=36)),
                ("Доп. хэштеги аккаунта", ttk.Entry(f, textvariable=self.v_tags, width=38))]
        for i, (lbl, w) in enumerate(rows, start=3):
            ttk.Label(f, text=lbl).grid(row=i, column=0, sticky="w", pady=5, padx=(0, 12))
            w.grid(row=i, column=1, sticky="w")
        for i, (txt, var) in enumerate((("Запретить комментарии", self.v_nc), ("Запретить дуэты", self.v_nd),
                                        ("Запретить стичи", self.v_ns)), start=6):
            ttk.Checkbutton(f, text=txt, variable=var).grid(row=i, column=1, sticky="w")
        ttk.Label(f, text="«Кто видит» работает только в режиме «Сразу публиковать».\n"
                          "Черновики приходят во «Входящие» TikTok — опубликуйте их в приложении.",
                  style="Hint.TLabel", justify="left").grid(row=9, column=0, columnspan=2, sticky="w", pady=(10, 0))

        bf = ttk.Frame(f)
        bf.grid(row=10, column=0, columnspan=2, sticky="we", pady=(16, 0))
        ttk.Button(bf, text="Проверить аккаунт", command=self._check).pack(side="left")
        ttk.Button(bf, text="Отмена", command=self.destroy).pack(side="right")
        ttk.Button(bf, text="Сохранить", style="Accent.TButton", command=self._ok).pack(side="right", padx=8)
        self.grab_set()

    def _check(self):
        self.lbl_info.configure(text="Спрашиваю TikTok…")
        acc, page = self.acc, self.page

        def work():
            try:
                key, secret = page.v_key.get(), page.v_secret.get()
                if tiktok.refresh_if_needed(acc, key, secret):
                    page.store.save()
                ci = tiktok.creator_info(acc)
                opts = ci.get("privacy_level_options") or []
                names = ", ".join(_lbl(tiktok.PRIVACY_LEVELS, o) for o in opts) or "—"
                txt = (f"@{ci.get('creator_username', '?')} · доступно: {names} · "
                       f"макс. длина ролика {ci.get('max_video_post_duration_sec', '?')} сек")
            except Exception as e:  # noqa: BLE001
                txt = f"Ошибка: {e}"
            self.after(0, lambda: self.winfo_exists() and self.lbl_info.configure(text=txt))

        threading.Thread(target=work, daemon=True).start()

    def _ok(self):
        a = self.acc
        a.enabled = bool(self.v_on.get())
        a.mode = _key(tiktok.MODES, self.v_mode.get())
        a.privacy = _key(tiktok.PRIVACY_LEVELS, self.v_priv.get())
        a.extra_tags = self.v_tags.get().strip()
        a.disable_comment, a.disable_duet, a.disable_stitch = (
            bool(self.v_nc.get()), bool(self.v_nd.get()), bool(self.v_ns.get()))
        self.page.store.save()
        self.page.refresh_accounts()
        self.destroy()


# =====================================================================
class LoginDialog(tk.Toplevel):
    def __init__(self, page: "TikTokPage"):
        super().__init__(page)
        self.page = page
        self.title("Вход в TikTok")
        self.resizable(False, False)
        self.transient(page.winfo_toplevel())
        self.cancel = threading.Event()
        self.result = None
        self.error = None
        f = ttk.Frame(self, padding=24)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Войдите в TikTok в браузере", style="Section.TLabel").pack(anchor="w")
        ttk.Label(f, text="Браузер открылся сам. Войдите в нужный аккаунт и нажмите «Разрешить».\n"
                          "Чтобы подключить другой аккаунт, сначала выйдите из текущего на tiktok.com.",
                  style="Hint.TLabel", justify="left").pack(anchor="w", pady=(6, 14))
        pb = ttk.Progressbar(f, mode="indeterminate", length=380)
        pb.pack(fill="x")
        pb.start(12)
        ttk.Button(f, text="Отмена", command=self._cancel).pack(anchor="e", pady=(16, 0))
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.grab_set()
        threading.Thread(target=self._work, daemon=True).start()
        self.after(300, self._poll)

    def _work(self):
        p = self.page
        try:
            self.result = tiktok.login(p.v_key.get().strip(), p.v_secret.get().strip(), int(p.v_port.get()),
                                       cancel_event=self.cancel)
        except Exception as e:  # noqa: BLE001
            self.error = str(e)

    def _poll(self):
        if self.result is None and self.error is None:
            self.after(300, self._poll)
            return
        self.destroy()
        if self.result:
            self.page.store.upsert(self.result)
            self.page.refresh_accounts()
            self.page.app.log_q.put(f"[TikTok] Подключён аккаунт: {self.result.title}")
        elif not self.cancel.is_set():
            messagebox.showerror("TikTok", self.error, parent=self.page)

    def _cancel(self):
        self.cancel.set()


# =====================================================================
class TikTokPage(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.store: tiktok.AccountStore = app.tt_store
        self.uploads = app.uploads
        s = app.settings

        self.v_key = tk.StringVar(value=s.tt_client_key)
        self.v_secret = tk.StringVar(value=s.tt_client_secret)
        self.v_port = tk.StringVar(value=str(s.tt_port))
        self.v_auto = tk.BooleanVar(value=s.tt_auto)
        self.v_dist = tk.StringVar(value=s.tt_distribution)
        self.v_caption = tk.StringVar(value=s.tt_caption)
        self.v_tags = tk.StringVar(value=s.tt_hashtags)
        self.v_interval = tk.StringVar(value=f"{s.tt_interval:g}")
        for v in (self.v_key, self.v_secret, self.v_auto, self.v_dist, self.v_caption, self.v_tags, self.v_interval):
            v.trace_add("write", lambda *_: self._sync())

        self.columnconfigure(0, weight=3)
        self.columnconfigure(1, weight=2)
        self.rowconfigure(1, weight=1)
        self._build_accounts()
        self._build_publish()
        self._build_queue()
        self.refresh_accounts()
        self._sync()

    # ------------------------------------------------------------ блоки
    def _build_accounts(self):
        c, body = card(self, "Аккаунты TikTok", "Вход через официальный TikTok API. Можно подключить несколько.")
        c.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        wrap, self.atree = scrolled_tree(body, [
            ("on", "", 34, False), ("name", "Аккаунт", 170, True), ("mode", "Режим", 104, False),
            ("priv", "Кто видит", 96, False), ("tags", "Доп. хэштеги", 90, True)], height=5, selectmode="browse")
        self.app.theme.tree(self.atree)
        wrap.grid(row=0, column=0, sticky="nsew")
        self.atree.bind("<Double-1>", lambda _e: self._edit_account())
        bf = ttk.Frame(body)
        bf.grid(row=0, column=1, sticky="n", padx=(12, 0))
        ttk.Button(bf, text="＋  Подключить", style="Accent.TButton", command=self._connect).pack(fill="x")
        for text, cmd in (("Настроить", self._edit_account), ("Вкл / выкл", self._toggle_account),
                          ("Удалить", self._remove_account), ("Ключи API…", self._keys)):
            ttk.Button(bf, text=text, command=cmd).pack(fill="x", pady=(6, 0))
        self.lbl_keys = ttk.Label(body, text="", style="Hint.TLabel")
        self.lbl_keys.grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))

    def _build_publish(self):
        c, body = card(self, "Публикация")
        c.grid(row=0, column=1, sticky="nsew")
        body.columnconfigure(1, weight=1)
        ttk.Checkbutton(body, text="Выкладывать нарезанные ролики автоматически", variable=self.v_auto,
                        style="Switch.TCheckbutton").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(body, text="Раздача").grid(row=1, column=0, sticky="nw", pady=(10, 0))
        df = ttk.Frame(body)
        df.grid(row=1, column=1, sticky="w", pady=(10, 0), padx=(12, 0))
        ttk.Radiobutton(df, text="По очереди: 1-й ролик → 1-й акк., 2-й → 2-й…",
                        value="round", variable=self.v_dist).pack(anchor="w")
        ttk.Radiobutton(df, text="Каждый ролик во все аккаунты",
                        value="all", variable=self.v_dist).pack(anchor="w", pady=(2, 0))
        for i, (lbl, var) in ((2, ("Подпись", self.v_caption)), (4, ("Хэштеги", self.v_tags))):
            ttk.Label(body, text=lbl).grid(row=i, column=0, sticky="w", pady=(8, 0))
            e = ttk.Entry(body, textvariable=var)
            e.grid(row=i, column=1, sticky="we", pady=(8, 0), padx=(12, 0))
            add_text_menu(e)
        ttk.Label(body, text="{title} название · {part} № части · {total} всего",
                  style="Hint.TLabel").grid(row=3, column=1, sticky="w", padx=(12, 0))
        ttk.Label(body, text="Пауза, мин").grid(row=5, column=0, sticky="w", pady=(8, 0))
        pf = ttk.Frame(body)
        pf.grid(row=5, column=1, sticky="w", pady=(8, 0), padx=(12, 0))
        ttk.Spinbox(pf, from_=0, to=1440, width=6, textvariable=self.v_interval).pack(side="left")
        ttk.Label(pf, text="между постами в аккаунте", style="Hint.TLabel").pack(side="left", padx=8)
        self.lbl_example = ttk.Label(body, text="", style="Hint.TLabel", wraplength=380, justify="left")
        self.lbl_example.grid(row=6, column=0, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Button(body, text="⇪   Выложить готовые ролики…", style="Accent.TButton",
                   command=self._upload_files).grid(row=7, column=0, columnspan=2, sticky="we", pady=(12, 0))

    def _build_queue(self):
        c, body = card(self, "Очередь публикаций")
        c.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(12, 0))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        wrap, self.utree = scrolled_tree(body, [
            ("file", "Ролик", 260, True), ("acc", "Аккаунт", 180, True), ("state", "Статус", 110, False),
            ("progress", "Прогресс", 190, False), ("detail", "Подробности", 260, True)], height=6)
        self.app.theme.tree(self.utree)
        wrap.grid(row=0, column=0, sticky="nsew")
        bf = ttk.Frame(body)
        bf.grid(row=1, column=0, sticky="we", pady=(8, 0))
        for text, cmd in (("Показать ошибку / подпись", self._show_task), ("Повторить", self._retry),
                          ("Отменить", self._cancel), ("Убрать завершённые", self._clear)):
            ttk.Button(bf, text=text, command=cmd).pack(side="left", padx=(0, 6))
        self.lbl_usum = ttk.Label(bf, text="", style="Hint.TLabel")
        self.lbl_usum.pack(side="right")

    # ------------------------------------------------------------ состояние
    def _sync(self):
        st = self.app.tt_state
        st["key"], st["secret"] = self.v_key.get().strip(), self.v_secret.get().strip()
        try:
            st["interval"] = max(0.0, float(self.v_interval.get().replace(",", ".")))
        except ValueError:
            pass
        st["auto"] = bool(self.v_auto.get())
        st["distribution"] = self.v_dist.get()
        st["caption"], st["tags"] = self.v_caption.get(), self.v_tags.get()
        ex = tiktok.build_caption(st["caption"], "Название видео", 3, 12, st["tags"])
        self.lbl_example.configure(text=f"Пример подписи:  {ex}")
        has_keys = bool(st["key"] and st["secret"])
        self.lbl_keys.configure(text="Ключи API указаны" if has_keys
                                else "⚠ Сначала укажите ключи своего приложения TikTok — кнопка «Ключи API…»")

    def apply_to(self, s):
        st = self.app.tt_state
        s.tt_client_key, s.tt_client_secret = st["key"], st["secret"]
        try:
            s.tt_port = int(self.v_port.get())
        except ValueError:
            s.tt_port = 8765
        s.tt_auto, s.tt_distribution = st["auto"], st["distribution"]
        s.tt_caption, s.tt_hashtags, s.tt_interval = st["caption"], st["tags"], st["interval"]

    # ------------------------------------------------------------ аккаунты
    def refresh_accounts(self):
        self.atree.delete(*self.atree.get_children())
        for a in self.store.accounts:
            mode = "Публикация" if a.mode == "direct" else "Черновики"
            priv = _lbl(tiktok.PRIVACY_LEVELS, a.privacy) if a.mode == "direct" else "—"
            self.atree.insert("", "end", iid=a.open_id,
                              values=("●" if a.enabled else "○", a.title, mode, priv, a.extra_tags),
                              tags=(() if a.enabled else ("off",)))

    def _sel_account(self):
        sel = self.atree.selection()
        return self.store.get(sel[0]) if sel else None

    def _connect(self):
        if not (self.v_key.get().strip() and self.v_secret.get().strip()):
            self._keys()
            return
        LoginDialog(self)

    def _keys(self):
        KeysDialog(self)

    def _edit_account(self):
        a = self._sel_account()
        if a:
            AccountDialog(self, a)

    def _toggle_account(self):
        a = self._sel_account()
        if a:
            a.enabled = not a.enabled
            self.store.save()
            self.refresh_accounts()

    def _remove_account(self):
        a = self._sel_account()
        if a and messagebox.askyesno("TikTok", f"Удалить аккаунт {a.title} из программы?"):
            self.store.remove(a.open_id)
            self.refresh_accounts()

    # ------------------------------------------------------------ публикации
    def _upload_files(self):
        accounts = self.store.enabled()
        if not accounts:
            messagebox.showinfo("TikTok", "Сначала подключите и включите хотя бы один аккаунт.")
            return
        files = filedialog.askopenfilenames(
            title="Какие ролики выложить", initialdir=self.app.v_out.get() or None,
            filetypes=[("Видео", " ".join("*" + e for e in sorted(VIDEO_EXT))), ("Все файлы", "*.*")])
        if not files:
            return
        files = sorted(files, key=lambda f: title_part_from_file(f))
        st = self.app.tt_state
        added = self.uploads.enqueue_files(files, accounts, st["distribution"], st["caption"], st["tags"])
        self.app.log_q.put(f"[TikTok] В очередь добавлено публикаций: {len(added)}")
        self.app._save()

    def _sel_tasks(self):
        ids = set(self.utree.selection())
        return [t for t in self.uploads.tasks if str(t.id) in ids]

    def _show_task(self):
        ts = self._sel_tasks()[:3]
        if not ts:
            return
        txt = "\n\n".join(f"{os.path.basename(t.path)} → {t.account_title}\nПодпись: {t.caption}"
                          + (f"\nОшибка: {t.error}" if t.error else "") for t in ts)
        messagebox.showinfo("Публикация", txt)

    def _retry(self):
        for t in self._sel_tasks():
            self.uploads.retry(t)

    def _cancel(self):
        for t in self._sel_tasks():
            self.uploads.cancel(t)

    def _clear(self):
        self.uploads.clear_finished()

    def refresh(self):
        tr = self.utree
        existing = set(tr.get_children())
        wanted = set()
        for t in list(self.uploads.tasks):
            iid = str(t.id)
            wanted.add(iid)
            prog = bar(t.progress) if t.state in (RUNNING, DONE) else ""
            vals = (os.path.basename(t.path), t.account_title, t.state, prog, t.detail)
            tag = {DONE: "done", FAILED: "fail", CANCELLED: "cancel", RUNNING: "run", WAITING: "off"}.get(t.state, "")
            if iid in existing:
                tr.item(iid, values=vals, tags=(tag,))
            else:
                tr.insert("", "end", iid=iid, values=vals, tags=(tag,))
        for iid in existing - wanted:
            tr.delete(iid)
        ts = self.uploads.tasks
        self.lbl_usum.configure(text=f"загружается {sum(t.state == RUNNING for t in ts)}   ·   "
                                     f"ждёт {sum(not t.finished and t.state != RUNNING for t in ts)}   ·   "
                                     f"готово {sum(t.state == DONE for t in ts)}")
