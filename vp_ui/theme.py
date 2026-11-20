"""Оформление: тема Sun Valley (как в Windows 11), тёмная/светлая, общие стили."""
from __future__ import annotations

import os
import sys
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

PALETTE = {
    "dark": {
        "bg": "#1c1c1c", "card": "#2b2b2b", "text": "#f3f3f3", "hint": "#a3a3a3",
        "input": "#1f1f1f", "border": "#3d3d3d", "accent": "#57c8ff", "select": "#2a5d8f",
        "ok": "#6ccb5f", "err": "#ff99a4", "muted": "#8a8a8a", "brand": "#ff4f7e", "run": "#57c8ff",
    },
    "light": {
        "bg": "#fafafa", "card": "#ffffff", "text": "#1a1a1a", "hint": "#5f5f5f",
        "input": "#ffffff", "border": "#d6d6d6", "accent": "#005fb8", "select": "#cce4f7",
        "ok": "#0f7b0f", "err": "#c42b1c", "muted": "#8a8a8a", "brand": "#e0245e", "run": "#005fb8",
    },
}


def resource(*parts) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, *parts)


class Theme:
    def __init__(self, root: tk.Tk, mode: str = "dark"):
        self.root = root
        self.mode = mode if mode in PALETTE else "dark"
        self.texts: list[tk.Text] = []
        self.trees: list[ttk.Treeview] = []
        self.listeners = []
        self.has_sv = False
        try:
            import sv_ttk  # noqa: F401

            self.has_sv = True
        except Exception:  # noqa: BLE001
            pass

    @property
    def c(self):
        return PALETTE[self.mode]

    def apply(self, mode: str | None = None):
        if mode:
            self.mode = mode
        st = ttk.Style(self.root)
        if self.has_sv:
            import sv_ttk

            sv_ttk.set_theme(self.mode, self.root)
        elif "clam" in st.theme_names():
            st.theme_use("clam")
        c = self.c
        base = self._font("SunValleyBodyFont", 10)
        strong = self._font("SunValleyBodyStrongFont", 10, "bold")
        title = self._font("SunValleyTitleFont", 20, "bold")
        subtitle = self._font("SunValleySubtitleFont", 14, "bold")
        st.configure("Hint.TLabel", foreground=c["hint"])
        st.configure("Card.Hint.TLabel", foreground=c["hint"])
        st.configure("Section.TLabel", font=subtitle)
        st.configure("Strong.TLabel", font=strong)
        st.configure("Title.TLabel", font=title)
        st.configure("Brand.TLabel", font=title, foreground=c["brand"])
        st.configure("Status.TLabel", foreground=c["hint"])
        st.configure("Treeview", rowheight=32)
        st.configure("Treeview.Heading", font=strong)
        if not self.has_sv:
            st.configure("Accent.TButton", font=strong)
            st.configure("Card.TFrame", relief="solid", borderwidth=1)
        self.root.configure(background=c["bg"])
        for t in self.texts:
            self.style_text(t)
        for tr in self.trees:
            self.style_tree(tr)
        self._titlebar()
        for fn in self.listeners:
            fn()
        _ = base

    def _font(self, name, size, weight="normal"):
        try:
            return tkfont.nametofont(name)
        except tk.TclError:
            fam = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
            return (fam, size, weight)

    def text(self, parent, **kw) -> tk.Text:
        mono = ("Consolas", 10) if sys.platform == "win32" else ("DejaVu Sans Mono", 10)
        t = tk.Text(parent, font=kw.pop("font", mono), relief="flat", borderwidth=0,
                    highlightthickness=1, padx=10, pady=8, undo=True, **kw)
        self.texts.append(t)
        self.style_text(t)
        return t

    def style_text(self, t: tk.Text):
        c = self.c
        t.configure(background=c["input"], foreground=c["text"], insertbackground=c["text"],
                    selectbackground=c["select"], selectforeground=c["text"],
                    highlightbackground=c["border"], highlightcolor=c["accent"])

    def tree(self, tr: ttk.Treeview):
        self.trees.append(tr)
        self.style_tree(tr)
        return tr

    def style_tree(self, tr: ttk.Treeview):
        c = self.c
        tr.tag_configure("done", foreground=c["ok"])
        tr.tag_configure("fail", foreground=c["err"])
        tr.tag_configure("cancel", foreground=c["muted"])
        tr.tag_configure("run", foreground=c["run"])
        tr.tag_configure("off", foreground=c["muted"])

    def _titlebar(self):
        """Тёмный заголовок окна на Windows 10/11."""
        if sys.platform != "win32":
            return
        try:
            import ctypes

            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            val = ctypes.c_int(1 if self.mode == "dark" else 0)
            for attr in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val),
                                                              ctypes.sizeof(val)) == 0:
                    break
            # перерисовать рамку
            w, h = self.root.winfo_width(), self.root.winfo_height()
            if w > 1:
                self.root.geometry(f"{w + 1}x{h}")
                self.root.geometry(f"{w}x{h}")
        except Exception:  # noqa: BLE001
            pass


def card(parent, title: str | None = None, subtitle: str | None = None, padding=16):
    """Карточка с заголовком; возвращает (frame, body)."""
    f = ttk.Frame(parent, style="Card.TFrame", padding=padding)
    f.columnconfigure(0, weight=1)
    row = 0
    if title:
        ttk.Label(f, text=title, style="Section.TLabel").grid(row=row, column=0, sticky="w")
        row += 1
    if subtitle:
        ttk.Label(f, text=subtitle, style="Hint.TLabel").grid(row=row, column=0, sticky="w", pady=(2, 0))
        row += 1
    body = ttk.Frame(f)
    body.grid(row=row, column=0, sticky="nsew", pady=(10 if (title or subtitle) else 0, 0))
    f.rowconfigure(row, weight=1)
    return f, body


def scrolled_tree(parent, columns, height=6, selectmode="extended"):
    """Treeview со скроллбаром; columns: [(id, заголовок, ширина, растягивать)]."""
    wrap = ttk.Frame(parent)
    wrap.columnconfigure(0, weight=1)
    wrap.rowconfigure(0, weight=1)
    tr = ttk.Treeview(wrap, columns=[c[0] for c in columns], show="headings",
                      selectmode=selectmode, height=height)
    for cid, title, width, stretch in columns:
        tr.heading(cid, text=title, anchor="w" if stretch else "center")
        tr.column(cid, width=width, minwidth=40, stretch=stretch, anchor="w" if stretch else "center")
    tr.grid(row=0, column=0, sticky="nsew")
    sb = ttk.Scrollbar(wrap, orient="vertical", command=tr.yview)
    sb.grid(row=0, column=1, sticky="ns")
    tr.configure(yscrollcommand=sb.set)
    return wrap, tr


def open_path(path):
    import subprocess

    if not path or not os.path.exists(path):
        return
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def bar(frac, width=14):
    n = int(round(max(0.0, min(1.0, frac)) * width))
    return "━" * n + "┄" * (width - n) + f"  {frac * 100:3.0f}%"


def add_text_menu(widget):
    m = tk.Menu(widget, tearoff=0)
    m.add_command(label="Вставить", command=lambda: widget.event_generate("<<Paste>>"))
    m.add_command(label="Копировать", command=lambda: widget.event_generate("<<Copy>>"))
    m.add_command(label="Вырезать", command=lambda: widget.event_generate("<<Cut>>"))
    m.add_separator()
    if isinstance(widget, tk.Text):
        m.add_command(label="Очистить", command=lambda: widget.delete("1.0", "end"))
    widget.bind("<Button-3>", lambda e: m.tk_popup(e.x_root, e.y_root))

    def ctrl(e):
        # Ctrl+V/C/X/A при русской раскладке на Windows
        mapping = {86: "<<Paste>>", 67: "<<Copy>>", 88: "<<Cut>>"}
        if sys.platform == "win32" and e.keycode in mapping and e.keysym.lower() not in ("v", "c", "x"):
            e.widget.event_generate(mapping[e.keycode])
            return "break"
        if sys.platform == "win32" and e.keycode == 65 and isinstance(e.widget, tk.Text):
            e.widget.tag_add("sel", "1.0", "end")
            return "break"
        return None

    widget.bind("<Control-KeyPress>", ctrl)
