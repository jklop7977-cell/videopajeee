"""Шрифты для субтитров и надписей: встроенные (ui/fonts) + свои .ttf/.otf пользователя.

Все шрифты лежат в одной папке настроек (app_dir/fonts): ffmpeg (libass) берёт их оттуда,
а окно программы показывает их в превью.
"""
from __future__ import annotations

import os
import shutil
import struct
import sys

from .config import app_dir

FONT_EXT = (".ttf", ".otf")
DEFAULT_FONT = "Montserrat ExtraBold"


def _resource(*parts):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, *parts)


def fonts_dir() -> str:
    """Папка со всеми шрифтами; при первом запуске туда копируются встроенные."""
    d = os.path.join(app_dir(), "fonts")
    os.makedirs(d, exist_ok=True)
    src = _resource("ui", "fonts")
    if os.path.isdir(src):
        for n in os.listdir(src):
            if n.lower().endswith(FONT_EXT):
                dst = os.path.join(d, n)
                if not os.path.exists(dst) or os.path.getsize(dst) != os.path.getsize(os.path.join(src, n)):
                    try:
                        shutil.copy2(os.path.join(src, n), dst)
                    except OSError:
                        pass
    return d


def font_family(path: str) -> str:
    """Имя семейства шрифта из таблицы name (nameID 1) — так его ищет libass."""
    try:
        with open(path, "rb") as f:
            data = f.read()
        if data[:4] == b"ttcf":
            data_off = struct.unpack(">I", data[12:16])[0]
        else:
            data_off = 0
        num_tables = struct.unpack(">H", data[data_off + 4:data_off + 6])[0]
        name_off = None
        for i in range(num_tables):
            rec = data_off + 12 + 16 * i
            tag = data[rec:rec + 4]
            if tag == b"name":
                name_off = struct.unpack(">I", data[rec + 8:rec + 12])[0]
                break
        if name_off is None:
            return ""
        _fmt, count, str_off = struct.unpack(">HHH", data[name_off:name_off + 6])
        best = {}
        for i in range(count):
            r = name_off + 6 + 12 * i
            pid, eid, lid, nid, length, off = struct.unpack(">HHHHHH", data[r:r + 12])
            if nid != 1:
                continue
            raw = data[name_off + str_off + off:name_off + str_off + off + length]
            if pid == 3 or pid == 0:
                txt = raw.decode("utf-16-be", "ignore")
            else:
                txt = raw.decode("latin-1", "ignore")
            # предпочитаем Windows / English (US)
            score = (pid == 3) * 2 + (lid == 0x409)
            if txt and score >= best.get("score", -1):
                best = {"score": score, "name": txt}
        return best.get("name", "").strip()
    except Exception:  # noqa: BLE001
        return ""


def list_fonts():
    d = fonts_dir()
    out, seen = [], set()
    for n in sorted(os.listdir(d)):
        if not n.lower().endswith(FONT_EXT):
            continue
        fam = font_family(os.path.join(d, n))
        if fam and fam not in seen:
            seen.add(fam)
            out.append({"family": fam, "file": n})
    out.sort(key=lambda x: (x["family"] != DEFAULT_FONT, x["family"].lower()))
    return out


def add_font(path: str) -> str:
    """Добавить свой шрифт: копия в папку шрифтов. Возвращает имя семейства."""
    fam = font_family(path)
    if not fam:
        raise ValueError("Не получилось прочитать шрифт. Нужен файл .ttf или .otf")
    shutil.copy2(path, os.path.join(fonts_dir(), os.path.basename(path)))
    return fam
