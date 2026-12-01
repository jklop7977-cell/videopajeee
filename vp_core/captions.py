"""Субтитры по словам и надписи поверх видео в формате ASS (рисует ffmpeg/libass)."""
from __future__ import annotations

import re

from .config import Settings, parse_time

_END_PUNCT = re.compile(r"[.!?…]$")


def ass_color(hex_color: str, opacity: int = 100) -> str:
    """#RRGGBB + непрозрачность % → &HAABBGGRR."""
    h = (hex_color or "#FFFFFF").lstrip("#")
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", h):
        h = "FFFFFF"
    r, g, b = h[0:2], h[2:4], h[4:6]
    a = 255 - round(255 * max(0, min(100, opacity)) / 100)
    return f"&H{a:02X}{b}{g}{r}".upper()


def _t(sec: float) -> str:
    sec = max(0.0, sec)
    cs = int(round(sec * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _esc(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def _clean_word(w: str, upper: bool) -> str:
    w = w.strip().strip(",;:")
    w = re.sub(r"(?<![.?!])\.$", "", w)  # одиночную точку в конце убираем, ?! оставляем
    return w.upper() if upper else w


def _subtract(s: float, e: float, windows):
    """Отрезок [s,e] минус окна рекламы → список отрезков."""
    parts = [(s, e)]
    for a, b in windows:
        nxt = []
        for x, y in parts:
            if b <= x or a >= y:
                nxt.append((x, y))
                continue
            if a > x:
                nxt.append((x, a))
            if b < y:
                nxt.append((b, y))
        parts = nxt
    return [(x, y) for x, y in parts if y - x > 0.08]


class Layout:
    """Геометрия кадра: где основное видео, где стык с сдвг-видео."""

    def __init__(self, W, H, main_top, main_h, seam):
        self.W, self.H, self.main_top, self.main_h, self.seam = W, H, main_top, main_h, seam

    def y(self, position: str, offset_pct: int = 0) -> int:
        H = self.H
        if position == "top":
            y = self.main_top + self.main_h * 0.16
        elif position == "bottom":
            y = self.main_top + self.main_h * 0.84
        elif position == "center":
            y = self.main_top + self.main_h / 2
        elif position == "seam":
            y = self.seam
        else:  # frame
            y = H / 2
        y += H * offset_pct / 100.0
        return int(max(H * 0.05, min(H * 0.95, y)))


def _fill(template: str, title: str, part: int, total: int) -> str:
    return (template or "").replace("{title}", title).replace("{part}", str(part)).replace("{total}", str(total))


def build_ass(s: Settings, layout: Layout, words, clip_len: float, banner_windows,
              title: str, part: int, total: int) -> str | None:
    """Готовый .ass для одного отрывка или None, если рисовать нечего."""
    W, H = layout.W, layout.H
    k = W / 1080.0
    events = []
    styles = []

    # ------------------------------------------------ субтитры
    if s.sub_enabled and words:
        size = int(s.sub_size * k)
        if s.sub_box:
            border, outline, shadow = 3, max(4, int(size * 0.18)), 0
            out_col = ass_color(s.sub_box_color, s.sub_box_opacity)
        else:
            border, outline, shadow = 1, int(s.sub_outline * k), int(s.sub_shadow * k)
            out_col = ass_color(s.sub_outline_color)
        styles.append(
            f"Style: Sub,{s.sub_font},{size},{ass_color(s.sub_color)},&H000000FF,{out_col},&H96000000,"
            f"0,0,0,0,100,100,0,0,{border},{outline},{shadow},5,60,60,0,1")
        x, y = W // 2, layout.y(s.sub_position, s.sub_offset)
        hl = ass_color(s.sub_hl_color)
        n = max(1, min(8, int(s.sub_words)))

        # слова → строки по n слов (новая строка и на паузе/конце фразы)
        chunks, cur = [], []
        for i, (w, ws, we) in enumerate(words):
            text = _clean_word(w, s.sub_upper)
            if not text:
                continue
            if cur and (len(cur) >= n or ws - cur[-1][2] > 0.7 or _END_PUNCT.search(cur[-1][0])):
                chunks.append(cur)
                cur = []
            cur.append([text, ws, we])
        if cur:
            chunks.append(cur)
        for ci, ch in enumerate(chunks):
            c_start = ch[0][1]
            c_end = ch[-1][2]
            nxt = chunks[ci + 1][0][1] if ci + 1 < len(chunks) else clip_len
            if nxt - c_end < 0.45:
                c_end = nxt
            c_end = max(c_end, c_start + 0.3)
            # по событию на каждое слово, чтобы подсветить текущее
            steps = []
            for wi, (_t0, ws, _we) in enumerate(ch):
                a = c_start if wi == 0 else ws
                b = ch[wi + 1][1] if wi + 1 < len(ch) else c_end
                if b > a:
                    steps.append((wi, a, b))
            if not s.sub_hl:
                steps = [(-1, c_start, c_end)]
            for si, (wi, a, b) in enumerate(steps):
                parts = []
                for j, (t, _ws, _we) in enumerate(ch):
                    t = _esc(t)
                    parts.append(f"{{\\c{hl}}}{t}{{\\r}}" if j == wi else t)
                anim = ""
                if si == 0 and s.sub_anim == "pop":
                    anim = "\\fscx70\\fscy70\\t(0,90,\\fscx108\\fscy108)\\t(90,150,\\fscx100\\fscy100)"
                elif si == 0 and s.sub_anim == "fade":
                    anim = "\\fad(120,0)"
                text = f"{{\\pos({x},{y}){anim}}}" + " ".join(parts)
                for pa, pb in (_subtract(a, b, banner_windows) if s.sub_hide_on_banner else [(a, b)]):
                    events.append((pa, pb, "Sub", text))

    # ------------------------------------------------ заголовок в начале
    if s.hook_enabled and s.hook_text.strip():
        size = int(s.hook_size * k)
        styles.append(
            f"Style: Hook,{s.sub_font},{size},{ass_color(s.hook_color)},&H000000FF,{ass_color(s.hook_bg_color)},"
            f"&H00000000,0,0,0,0,100,100,0,0,3,{max(6, int(size * 0.28))},0,5,90,90,0,1")
        x, y = W // 2, layout.y(s.hook_position)
        txt = _esc(_fill(s.hook_text, title, part, total))
        dur = min(clip_len, max(0.5, float(s.hook_duration)))
        events.append((0.0, dur, "Hook", f"{{\\pos({x},{y})\\fad(0,200)\\fscx85\\fscy85\\t(0,120,\\fscx100\\fscy100)}}{txt}"))

    # ------------------------------------------------ свои надписи
    for i, t in enumerate(s.texts or []):
        text = str(t.get("text", "")).strip()
        if not text:
            continue
        st = str(t.get("start", 0)).strip()
        try:
            start = float(st[:-1]) / 100 * clip_len if st.endswith("%") else parse_time(st)
            dur = parse_time(t.get("duration", 3))
        except ValueError:
            continue
        if start >= clip_len - 0.1:
            continue
        size = int(int(t.get("size", 60)) * k)
        box = bool(t.get("box", True))
        name = f"T{i}"
        if box:
            styles.append(f"Style: {name},{t.get('font') or s.sub_font},{size},{ass_color(t.get('color', '#FFFFFF'))},"
                          f"&H000000FF,{ass_color(t.get('box_color', '#000000'), 75)},&H00000000,0,0,0,0,100,100,0,0,3,"
                          f"{max(5, int(size * 0.25))},0,5,80,80,0,1")
        else:
            styles.append(f"Style: {name},{t.get('font') or s.sub_font},{size},{ass_color(t.get('color', '#FFFFFF'))},"
                          f"&H000000FF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,{max(2, int(5 * k))},{int(2 * k)},5,80,80,0,1")
        x, y = W // 2, layout.y(t.get("position", "top"))
        events.append((start, min(clip_len, start + max(0.3, dur)), name,
                       f"{{\\pos({x},{y})\\fad(120,120)}}{_esc(_fill(text, title, part, total))}"))

    if not events:
        return None
    head = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {W}\nPlayResY: {H}\nWrapStyle: 0\nScaledBorderAndShadow: yes\nYCbCr Matrix: TV.709\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n" + "\n".join(styles) + "\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    body = "\n".join(
        f"Dialogue: {1 if st != 'Sub' else 0},{_t(a)},{_t(b)},{st},,0,0,0,,{txt}"
        for a, b, st, txt in sorted(events, key=lambda e: e[0]))
    return head + body + "\n"
